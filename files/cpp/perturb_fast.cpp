// perturb_fast.cpp — optional native kernels for Perturb-LM.
//
// Three kernels, each with a NumPy twin in src/perturb_lm/fastpath/reference.py:
//
//   1. pl_score_queries: the per-query retrieval scoring loop of
//      perturb_lm.modeling.phase3c.score_profile_queries (candidate filter,
//      max-aggregation to treatments, average precision, stable rank).
//   2. pl_graded_scores: graded relevance (same treatment = 1, same gene =
//      gene_gain) with nDCG and first-relevant position.
//   3. pl_bootstrap_means / pl_cluster_bootstrap_means: bootstrap resampled
//      means, i.i.d. over queries or over whole treatment clusters.
//
// Plain C ABI so Python can load it with the standard-library ctypes module;
// no pybind11 or other build-time Python dependency.
//
// Build:  python scripts/build_fast_kernels.py
//    or:  g++ -O3 -std=c++17 -fPIC -shared -pthread cpp/perturb_fast.cpp
//             -o src/perturb_lm/fastpath/_native/libperturb_fast.so   (one line)
//
// Determinism: draw b of a bootstrap uses its own generator seeded from
// (seed, b), so results do not depend on the number of threads.

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <functional>
#include <limits>
#include <thread>
#include <vector>

namespace {

// ---------------------------------------------------------------- RNG ----
// splitmix64 expands one 64-bit seed into a well-mixed state;
// xoshiro256** is the generator (Blackman and Vigna, 2018).
inline std::uint64_t splitmix64(std::uint64_t& x) {
    std::uint64_t z = (x += 0x9E3779B97F4A7C15ULL);
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}

inline std::uint64_t rotl(std::uint64_t x, int k) { return (x << k) | (x >> (64 - k)); }

struct Xoshiro256 {
    std::uint64_t s[4];
    Xoshiro256(std::uint64_t seed, std::uint64_t stream) {
        std::uint64_t x = seed ^ (0xD1B54A32D192ED03ULL * (stream + 1));
        for (auto& word : s) word = splitmix64(x);
    }
    std::uint64_t next() {
        const std::uint64_t result = rotl(s[1] * 5, 7) * 9;
        const std::uint64_t t = s[1] << 17;
        s[2] ^= s[0];
        s[3] ^= s[1];
        s[1] ^= s[2];
        s[0] ^= s[3];
        s[2] ^= t;
        s[3] = rotl(s[3], 45);
        return result;
    }
    // Unbiased integer in [0, n) by Lemire's multiply-and-reject method.
    std::uint32_t below(std::uint32_t n) {
        std::uint64_t m = static_cast<std::uint64_t>(static_cast<std::uint32_t>(next() >> 32)) * n;
        std::uint32_t low = static_cast<std::uint32_t>(m);
        if (low < n) {
            const std::uint32_t threshold = (0u - n) % n;
            while (low < threshold) {
                m = static_cast<std::uint64_t>(static_cast<std::uint32_t>(next() >> 32)) * n;
                low = static_cast<std::uint32_t>(m);
            }
        }
        return static_cast<std::uint32_t>(m >> 32);
    }
};

template <typename Work>
void parallel_for(std::int64_t n_items, int n_threads, Work work) {
    if (n_threads <= 1 || n_items < 2) {
        work(0, n_items);
        return;
    }
    const int threads = static_cast<int>(std::min<std::int64_t>(n_threads, n_items));
    std::vector<std::thread> pool;
    pool.reserve(threads);
    for (int t = 0; t < threads; ++t) {
        const std::int64_t start = n_items * t / threads;
        const std::int64_t stop = n_items * (t + 1) / threads;
        pool.emplace_back([=, &work] { work(start, stop); });
    }
    for (auto& thread : pool) thread.join();
}

}  // namespace

extern "C" {

// Retrieval scoring for Q queries against C candidates.
//
// scores       Q x C row-major similarity matrix
// cand_label   C treatment codes in [0, n_labels)
// cand_plate   C plate codes;  cand_well  C well codes
// q_label      Q target treatment codes; q_plate, q_well  Q codes
// filter_mode  bit 1 = exclude same plate, bit 2 = exclude same well
//
// Outputs per query:
// out_n_pos    number of candidate profiles with the target treatment
// out_ap       average precision over treatments (NaN when out_n_pos == 0)
// out_rank     1-based position of the target in a stable descending sort of
//              treatments by aggregated score (0 when absent)
// out_top      global candidate index of the first maximal profile score (-1 if none)
// out_n_cand   number of candidates after filtering
int pl_score_queries(std::int64_t n_queries, std::int64_t n_candidates, const double* scores,
                     const std::int32_t* cand_label, const std::int32_t* cand_plate,
                     const std::int32_t* cand_well, const std::int32_t* q_label,
                     const std::int32_t* q_plate, const std::int32_t* q_well, int filter_mode,
                     std::int32_t n_labels, int n_threads, std::int32_t* out_n_pos,
                     double* out_ap, std::int32_t* out_rank, std::int32_t* out_top,
                     std::int32_t* out_n_cand) {
    if (n_queries < 0 || n_candidates < 0 || n_labels < 0) return 1;
    const bool skip_plate = (filter_mode & 1) != 0;
    const bool skip_well = (filter_mode & 2) != 0;
    const double nan = std::numeric_limits<double>::quiet_NaN();
    const double neg_inf = -std::numeric_limits<double>::infinity();

    parallel_for(n_queries, n_threads, [&](std::int64_t begin, std::int64_t end) {
        // Per-thread buffers: aggregated score and first-appearance order per treatment.
        std::vector<double> best(n_labels, neg_inf);
        std::vector<std::int64_t> first(n_labels, -1);
        std::vector<std::int32_t> touched;
        touched.reserve(n_labels);
        for (std::int64_t q = begin; q < end; ++q) {
            const double* row = scores + q * n_candidates;
            const std::int32_t target = q_label[q];
            std::int32_t n_pos = 0, n_cand = 0;
            std::int64_t order = 0, top = -1;
            double top_score = neg_inf;
            for (std::int64_t c = 0; c < n_candidates; ++c) {
                if (skip_plate && cand_plate[c] == q_plate[q]) continue;
                if (skip_well && cand_well[c] == q_well[q]) continue;
                ++n_cand;
                const std::int32_t label = cand_label[c];
                const double value = row[c];
                if (label == target) ++n_pos;
                if (first[label] < 0) {
                    first[label] = order++;
                    touched.push_back(label);
                }
                if (value > best[label]) best[label] = value;
                if (top < 0 || value > top_score) {
                    top = c;
                    top_score = value;
                }
            }
            out_n_pos[q] = n_pos;
            out_n_cand[q] = n_cand;
            out_top[q] = static_cast<std::int32_t>(top);
            if (n_pos == 0) {
                out_ap[q] = nan;
                out_rank[q] = 0;
            } else {
                // One relevant treatment: AP = 1 / #{treatments scoring >= the target}.
                const double s_target = best[target];
                std::int32_t at_least = 0, greater = 0, ties_before = 0;
                for (const std::int32_t label : touched) {
                    if (best[label] >= s_target) ++at_least;
                    if (best[label] > s_target) ++greater;
                    if (best[label] == s_target && first[label] < first[target]) ++ties_before;
                }
                out_ap[q] = 1.0 / static_cast<double>(at_least);
                out_rank[q] = greater + ties_before + 1;
            }
            for (const std::int32_t label : touched) {
                best[label] = neg_inf;
                first[label] = -1;
            }
            touched.clear();
        }
    });
    return 0;
}

// I.i.d. bootstrap: out_means[b] = mean of n values drawn with replacement.
int pl_bootstrap_means(std::int64_t n, const double* values, std::int64_t n_draws,
                       std::uint64_t seed, int n_threads, double* out_means) {
    if (n <= 0 || n_draws < 0 || n > 0xFFFFFFFFLL) return 1;
    parallel_for(n_draws, n_threads, [&](std::int64_t begin, std::int64_t end) {
        for (std::int64_t b = begin; b < end; ++b) {
            Xoshiro256 rng(seed, static_cast<std::uint64_t>(b));
            double total = 0.0;
            for (std::int64_t i = 0; i < n; ++i) total += values[rng.below(static_cast<std::uint32_t>(n))];
            out_means[b] = total / static_cast<double>(n);
        }
    });
    return 0;
}

// Cluster bootstrap: draw G clusters with replacement; the statistic is the
// query-weighted mean  sum_g S_g / sum_g N_g  over the drawn clusters, where
// S_g and N_g are the sum and count of values in cluster g.
int pl_cluster_bootstrap_means(std::int64_t n, const double* values, const std::int32_t* cluster,
                               std::int32_t n_clusters, std::int64_t n_draws, std::uint64_t seed,
                               int n_threads, double* out_means) {
    if (n <= 0 || n_clusters <= 0 || n_draws < 0) return 1;
    std::vector<double> sums(n_clusters, 0.0), counts(n_clusters, 0.0);
    for (std::int64_t i = 0; i < n; ++i) {
        const std::int32_t g = cluster[i];
        if (g < 0 || g >= n_clusters) return 2;
        sums[g] += values[i];
        counts[g] += 1.0;
    }
    parallel_for(n_draws, n_threads, [&](std::int64_t begin, std::int64_t end) {
        for (std::int64_t b = begin; b < end; ++b) {
            Xoshiro256 rng(seed, static_cast<std::uint64_t>(b));
            double total = 0.0, count = 0.0;
            for (std::int32_t j = 0; j < n_clusters; ++j) {
                const std::uint32_t g = rng.below(static_cast<std::uint32_t>(n_clusters));
                total += sums[g];
                count += counts[g];
            }
            out_means[b] = count > 0 ? total / count : std::numeric_limits<double>::quiet_NaN();
        }
    });
    return 0;
}

// Graded relevance over treatments for Q queries.
//
// Relevance of treatment a for query q:
//   1          if a is the target treatment,
//   gene_gain  if a shares a gene with the target (label_gene[a] == label_gene[target] >= 0),
//   0          otherwise.
// Treatments are ranked by aggregated (max) score, descending, ties broken by first
// appearance among the filtered candidates (the frozen scorer's stable order).
//
// Outputs per query:
// out_n_rel     number of candidate treatments with relevance > 0
// out_ndcg_k    nDCG at cut-off ndcg_k with linear gains (NaN when out_n_rel == 0)
// out_ndcg      nDCG over the full ranking (NaN when out_n_rel == 0)
// out_first_rel 1-based position of the first relevant treatment (0 if none)
int pl_graded_scores(std::int64_t n_queries, std::int64_t n_candidates, const double* scores,
                     const std::int32_t* cand_label, const std::int32_t* cand_plate,
                     const std::int32_t* cand_well, const std::int32_t* q_label,
                     const std::int32_t* q_plate, const std::int32_t* q_well, int filter_mode,
                     std::int32_t n_labels, const std::int32_t* label_gene, double gene_gain,
                     std::int32_t ndcg_k, int n_threads, std::int32_t* out_n_rel,
                     double* out_ndcg_k, double* out_ndcg, std::int32_t* out_first_rel) {
    if (n_queries < 0 || n_candidates < 0 || n_labels < 0 || ndcg_k < 1) return 1;
    const bool skip_plate = (filter_mode & 1) != 0;
    const bool skip_well = (filter_mode & 2) != 0;
    const double nan = std::numeric_limits<double>::quiet_NaN();
    const double neg_inf = -std::numeric_limits<double>::infinity();

    parallel_for(n_queries, n_threads, [&](std::int64_t begin, std::int64_t end) {
        std::vector<double> best(n_labels, neg_inf);
        std::vector<std::int64_t> first(n_labels, -1);
        std::vector<std::int32_t> touched;
        std::vector<double> gains;
        touched.reserve(n_labels);
        gains.reserve(n_labels);
        for (std::int64_t q = begin; q < end; ++q) {
            const double* row = scores + q * n_candidates;
            std::int64_t order = 0;
            for (std::int64_t c = 0; c < n_candidates; ++c) {
                if (skip_plate && cand_plate[c] == q_plate[q]) continue;
                if (skip_well && cand_well[c] == q_well[q]) continue;
                const std::int32_t label = cand_label[c];
                if (first[label] < 0) {
                    first[label] = order++;
                    touched.push_back(label);
                }
                if (row[c] > best[label]) best[label] = row[c];
            }
            const std::int32_t target = q_label[q];
            const std::int32_t target_gene = label_gene[target];
            auto gain_of = [&](std::int32_t label) -> double {
                if (label == target) return 1.0;
                if (target_gene >= 0 && label_gene[label] == target_gene) return gene_gain;
                return 0.0;
            };
            std::stable_sort(touched.begin(), touched.end(), [&](std::int32_t a, std::int32_t b) {
                if (best[a] != best[b]) return best[a] > best[b];
                return first[a] < first[b];
            });
            double dcg_k = 0.0, dcg = 0.0;
            std::int32_t n_rel = 0, first_rel = 0;
            gains.clear();
            for (std::size_t pos = 0; pos < touched.size(); ++pos) {
                const double g = gain_of(touched[pos]);
                if (g <= 0.0) continue;
                ++n_rel;
                gains.push_back(g);
                const double discount = 1.0 / std::log2(static_cast<double>(pos) + 2.0);
                dcg += g * discount;
                if (static_cast<std::int64_t>(pos) < ndcg_k) dcg_k += g * discount;
                if (first_rel == 0) first_rel = static_cast<std::int32_t>(pos + 1);
            }
            out_n_rel[q] = n_rel;
            out_first_rel[q] = first_rel;
            if (n_rel == 0) {
                out_ndcg_k[q] = nan;
                out_ndcg[q] = nan;
            } else {
                std::sort(gains.begin(), gains.end(), std::greater<double>());
                double ideal_k = 0.0, ideal = 0.0;
                for (std::size_t pos = 0; pos < gains.size(); ++pos) {
                    const double discount = 1.0 / std::log2(static_cast<double>(pos) + 2.0);
                    ideal += gains[pos] * discount;
                    if (static_cast<std::int64_t>(pos) < ndcg_k) ideal_k += gains[pos] * discount;
                }
                out_ndcg_k[q] = dcg_k / ideal_k;
                out_ndcg[q] = dcg / ideal;
            }
            for (const std::int32_t label : touched) {
                best[label] = neg_inf;
                first[label] = -1;
            }
            touched.clear();
        }
    });
    return 0;
}

int pl_abi_version() { return 2; }

}  // extern "C"
