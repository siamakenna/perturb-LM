# Reviewer guide • CPU reproduction

Start at the repository root with Bash, Python 3.12, curl, an internet connection and a writable home directory. Inspect the [data terms](../perturblm_replay/SOURCES.md) and each collection before use. Each command creates a new isolated environment under a private directory in HOME and prints its location. Run only the modules relevant to the claim. The default path is public. Do not commit output directories. The analysis emits local row-level files.

| Command | Inputs and output | Check |
|---|---|---|
| `bash research/replay_public.sh support` | 12 CPJUMP1 plates, support/summary.json and assignments.csv | All 220 three-plate assignments. Fixed split 180/1,079 with an admissible positive, including 52 treatment queries. Check the removed column separately from M0. |
| `bash research/replay_public.sh grouped` | Same inputs, CPU PyTorch, grouped/summary.json and splits.json | 84 inner splits on nine development plates. 50 have treatment support. This is a separate label-weighted validation. |
| `bash research/replay_public.sh fields` | BBBC001 and BBBC002, fieldout/fields.json | Image counting and same-sample matching only. |
| `bash research/replay_public.sh images` | Includes fields, BBBC039 masks and BBBC021 sparse image ranges, images/out | Object error, controlled phrases, both mechanism panels and position controls. Requires working HTTPS range requests. |
| `bash research/replay_public.sh profiles` | Authorized RxRx3-core files, pinned annotations and CPJUMP1, private outputs | Five cross-guide folds, paired function pilot, precision checks and matching. No raw licensed profiles are supplied or downloaded. |

For profiles, first set RX_AUTHORIZED_DIR to an absolute directory containing the three unchanged files named in [inputs.tsv](inputs.tsv), including metadata named rx.csv. Confirm rights separately. A changed UniProt export must fail the hash check. Follow the [manual staging instructions](../perturblm_replay/README.md) for archived inputs. Do not replace reference hashes. Use the existing [comparison guide](../perturblm_replay/rx/README.md) with the validation directory for precision files. The environment and source data may require several GB of free space. Use Linux x86-64 for closest numerical comparison.

## Interpretation limits

The support audit is a lexical comparison. The original gene-aware query can retain identity. The assay does not establish that raw images can be retrieved from unrestricted language. The fixed benchmark stays unchanged. Excluded queries remain visible. The 220 assignments reuse observations.

The pixel scorer uses image measurements. Metadata defines relevance and exclusions outside scoring. BBBC002 uses repeated samples. BBBC039 spacing is selected on the validation partition before test evaluation. The eight visual prompts select explicit traits. Keep the four-pixel general default. The second BBBC021 panel uses other plates from the same study, with overlapping compounds and weeks. The matched pool contains the 12 nearest nuisance candidates. Geometry includes count and area. Interpret paired intervals as exploratory. Do not pool these endpoints into one ranking.

[BBBC001](https://bbbc.broadinstitute.org/BBBC001) · [BBBC002](https://bbbc.broadinstitute.org/BBBC002) · [BBBC021](https://bbbc.broadinstitute.org/BBBC021) · [BBBC039](https://bbbc.broadinstitute.org/BBBC039)

## Failure handling

The launcher stops on errors. Save the output directory and exact error. Never bypass a failed checksum. Use the current pinned archive for comparison. A proxy can block the Python client, so the launcher selects the HTTPS-only system curl path with size and SHA-256 verification. The offline default of inputs.py remains unchanged. An HTTP range failure requires a working range-capable connection. Use a new directory for retries. Aggregate verification checks selected targets only. It cannot certify every raw floating-point value or external replication.

For local regression tests use the matching pinned environment and PYTHONPATH set to the checkout's src directory. Core tests are under research/perturblm_replay and research/strict_support_audit. Image tests are tests/test_pixel_analyzer.py and tests/test_pixel_validation.py.
