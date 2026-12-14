#!/usr/bin/env bash
# Strict-extensions run matrix on Biowulf.
# REQUIRES BIOWULF REVIEW: partition, GPU type, time, memory, and module names.
#SBATCH --job-name=plm_ext_matrix
#SBATCH --partition=gpu
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=16
#SBATCH --mem=64g
#SBATCH --time=24:00:00
set -euo pipefail
: "${PLM_CODE:?Set PLM_CODE to the perturb-LM checkout}"
: "${PLM_RESULTS:?Set PLM_RESULTS to a results directory (path must contain 'results')}"
: "${PLM_DATA:?Set PLM_DATA to the directory holding 2020_11_04_CPJUMP1 profiles}"
: "${PLM_CACHE:?Set PLM_CACHE to the model and embedding cache directory}"
: "${PLM_ENV:?Set PLM_ENV to the virtual environment}"
CONFIG="${PLM_CONFIG:-$PLM_CODE/configs/extensions/strict_extensions_v1.json}"
OUT="${PLM_OUT:-$PLM_RESULTS/extensions_v1}"

# REQUIRES BIOWULF REVIEW: load the site-approved Python and compiler modules.
# module load python/3.11 gcc
source "$PLM_ENV/bin/activate"
cd "$PLM_CODE"

export OMP_NUM_THREADS="${SLURM_CPUS_PER_TASK:-1}"
export OPENBLAS_NUM_THREADS="$OMP_NUM_THREADS"
export MKL_NUM_THREADS="$OMP_NUM_THREADS"
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
export HF_HOME="$PLM_CACHE/huggingface"

python scripts/build_fast_kernels.py
python scripts/run_phase3c_extensions_matrix.py preflight \
  --config "$CONFIG" --data-root "$PLM_DATA/2020_11_04_CPJUMP1" --out "$OUT"
python scripts/run_phase3c_extensions_matrix.py run \
  --config "$CONFIG" --data-root "$PLM_DATA/2020_11_04_CPJUMP1" --out "$OUT" \
  --embedding-cache "$PLM_CACHE/embeddings" --device cuda
