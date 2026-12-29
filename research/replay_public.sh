#!/usr/bin/env bash
# Run from checkout. Write only to a fresh, private directory outside Git.
set -euo pipefail
umask 077
root=$(cd "$(dirname "$0")/.." && pwd -P)
cd "$root"
mode=${1:-support}
case "$mode" in support|grouped|fields|images|profiles) ;; *) echo "Choose support, grouped, fields, images or profiles"; exit 2;; esac
work=$(mktemp -d "${HOME}/PerturbReplay.XXXXXXXX")
echo "Private output directory: $work"
r="$root/research/perturblm_replay"
s="$root/research/pixel_validation"
export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=0 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 PERTURBLM_WORKSPACE=cwd
unset PYTHONOPTIMIZE PYTHONHOME PYTHONPATH
python3.12 -m venv "$work/env"
p="$work/env/bin/python"
lock="$r/requirements.txt"
if [[ "$mode" == images || "$mode" == fields ]];then lock="$s/requirements.txt";fi
"$p" -m pip install --only-binary=:all: -r "$lock"
if [[ "$mode" == grouped ]]; then
  "$p" -m pip install -r "$r/torch-deps.txt"
  case "$(uname -s)-$(uname -m)" in
    Linux-x86_64) "$p" -m pip install --no-deps --index-url https://download.pytorch.org/whl/cpu torch==2.8.0+cpu ;;
    Darwin-arm64) "$p" -m pip install --no-deps torch==2.8.0 ;;
    *) echo "Grouped mode requires Linux x86-64 or macOS arm64"; exit 2;;
  esac
fi
"$p" -m pip check
"$p" -m pip freeze >"$work/packages.txt"
export PYTHONPATH="$root/src:$root/tools/pixel_pilot"
cd "$work"
mkdir data
fetch() { curl -q --proto '=https' --proto-redir '=https' -fsSL --retry 3 "$1" -o "$2"; }
hashes() { if command -v sha256sum >/dev/null; then sha256sum -c "$1"; else shasum -a 256 -c "$1"; fi; }
case "$mode" in
  support|grouped|profiles)
    "$p" "$r/inputs.py" --data-root "$work/data" --parts cp --fetch --curl
    if [[ "$mode" == support ]];then
      "$p" "$root/research/strict_support_audit/census.py" "$work/data/cp" "$work/support"
    elif [[ "$mode" == grouped ]];then
      "$p" "$r/cp/grouped.py" --data-root "$work/data" --output "$work/grouped" --workers 2
    else
      # No automatic download of restricted profiles.
      : "${RX_AUTHORIZED_DIR:?Set only after independently confirming provider terms}"
      mkdir data/rx rx out
      for f in rx.csv CellProfiler_features_rxrx3_core.parquet OpenPhenom_rxrx3_core_embeddings.parquet; do
        cp "$RX_AUTHORIZED_DIR/$f" "data/rx/$f"
      done
      "$p" "$r/inputs.py" --data-root "$work/data" --parts cp rx
      "$p" "$s/cross.py" data/rx rx
      "$p" "$r/inputs.py" --data-root "$work/data" --parts hgnc uniprot --fetch --curl
      "$p" "$r/rx/pilot.py" --data-root "$work/data" --out "$work/language"
      "$p" "$s/words.py"
      for spec in 't1 float32 1' 't2 float32 2' 'double float64 2';do
        read -r tag precision threads <<< "$spec"
        "$p" "$r/rx/precision.py" --data-root "$work/data" --out "$work/$tag" --dtype "$precision" --threads "$threads"
      done
      # The comparer requires both arguments to be descendants of its private workspace.
      mkdir validation
      mv language t1 t2 double validation/
      "$p" "$r/rx/compare.py" --root "$work/validation" --out "$work/summary"
      "$p" "$r/rx/fingerprint.py" --root "$work/validation" > fingerprints.json

      "$p" "$r/sensitivity/run.py" --data-root "$work/data" --language "$work/validation/language" --hgnc "$work/data/hgnc_complete_set.txt" --out "$work/sensitivity"
      "$p" "$r/sensitivity/robustness.py" --data-root "$work/data" --language "$work/validation/language" --hgnc "$work/data/hgnc_complete_set.txt" --root "$work/sensitivity" --out "$work/robustness"
    fi ;;
  fields|images)
    mkdir fields fieldout
    for f in BBBC001_v1_images_tif.zip BBBC001_v1_counts.txt BBBC002_v1_images.zip BBBC002_v1_counts.txt;do
      fetch "https://data.broadinstitute.org/bbbc/${f%%_*}/$f" "fields/$f"
    done
    "$p" "$root/tools/pixel_pilot/fields.py" fields fieldout
    if [[ "$mode" == images ]];then
      mkdir -p images/out images/tiles
      cd images
      for f in images masks metadata;do fetch "https://data.broadinstitute.org/bbbc/BBBC039/$f.zip" "$f.zip";done
      for f in image moa;do fetch "https://data.broadinstitute.org/bbbc/BBBC021/BBBC021_v1_$f.csv" "$f.csv";done
      hashes "$s/inputs.sha256"
      "$p" "$s/seg.py"
      test "$(cat out/locked.txt)" = 8
      for step in bridge obtain controls repeat;do "$p" "$s/$step.py";done
      (cd out && hashes "$s/panels.sha256")
      "$p" "$s/unified.py"
      for panel in controls repeat;do "$p" "$s/second.py" "$panel";done
      "$p" "$s/report.py"
      cd "$work"
    fi ;;
esac
"$p" "$s/verify.py" "$mode"
