# Reproduce the CPU analyses

Use the same commands from a full repository checkout or the portable bundle's `source/` directory. Run the blocks in one Bash session, starting in the directory containing `src/` and `research/`. No scheduler, external model service, accelerator or connection to the original computer is required. The tests need no research files. Scientific runs require independently obtained inputs.

## 1 · Prepare the environment

The tested system used CPython 3.12.16 on Apple silicon and PyTorch 2.8.0 on the CPU. The historical reference used Linux x86-64. Install curl for the HTTPS redirects used by the RxRx3-core provider. Use a native filesystem that supports hard links, with several GB available for the environment and private outputs. Choose a checkout outside the data root.

```bash
set -euo pipefail
umask 077
R=research/perturblm_replay
BASE="$HOME/perturblm-private"
mkdir -p "$BASE"
export PERTURBLM_WORKSPACE=home
DATA="$BASE/data"
PRIVATE=$(mktemp -d "$BASE/run.XXXXXXXX")
printf 'Keep this private run directory for comparison → %s\n' "$PRIVATE"
python3.12 -m venv "$PRIVATE/env"
source "$PRIVATE/env/bin/activate"
export PYTHONPATH="$PWD/src" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1 PYTHONHASHSEED=0 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
python -m pip install -r "$R/requirements.txt" -r "$R/torch-deps.txt"
case "$(uname -s)-$(uname -m)" in
  Darwin-arm64) python -m pip install --no-deps torch==2.8.0 ;;
  Linux-x86_64) python -m pip install --no-deps --index-url https://download.pytorch.org/whl/cpu torch==2.8.0+cpu ;;
  *) echo 'Use a supported CPU platform for the grouped validation.' >&2; exit 1 ;;
esac
python -m pip check
python -m pytest -p no:cacheprovider -q "$R" research/strict_support_audit tests/test_numeric_contracts.py tests/test_paired_treatment_bootstrap.py
```

The CLI confines research inputs and run directories to a dedicated owner-only directory (mode 0700). The default is `$HOME/perturblm-private`. Keep `PERTURBLM_WORKSPACE=home` for the commands here. For a different storage location, use a dedicated private directory as the working directory, select `PERTURBLM_WORKSPACE=cwd` and use absolute paths for the scripts and source tree. No environment variable can specify an arbitrary workspace path. Only descendants with simple names are accepted. Do not use symlinks, parent traversal or shared writable directories. Keep this workspace stable while tools run. Public JSON references can remain in the handoff. The shared path helper is imported from `src/`, so keep `PYTHONPATH` set as shown.

For the pilot, precision and sensitivity checks alone, omit the PyTorch block and run tests only under `"$R/rx"`, `"$R/sensitivity"` and `"$R/test_inputs.py"`. Keep the same core pins. Tests use synthetic data and fixed manifest metadata. A clean test run does not validate biological findings.

## 2 · Get the exact inputs

Review the [source and use notes](SOURCES.md). The following requests retrieve the twelve CPJUMP1 profiles, the human UniProtKB snapshot and the HGNC complete set. For a CP-only run select just `--parts cp`.

```bash
python "$R/inputs.py" --data-root "$DATA" --parts cp --fetch
python "$R/inputs.py" --data-root "$DATA" --parts uniprot --fetch
python "$R/inputs.py" --data-root "$DATA" --parts hgnc --fetch
```

**Only when authorized to download and use RxRx3-core on this device**, acquire the three pinned files and run the offline check on all 17 inputs.

```bash
python "$R/inputs.py" --data-root "$DATA" --parts rx --fetch --rx-authorized
python "$R/inputs.py" --data-root "$DATA" --parts cp uniprot hgnc rx
```

Run each acquisition separately if a source is unavailable. With shell error checking enabled, a failure stops a script. In a new session, restore the previous environment and paths before continuing with an unaffected block.

The complete set is 2,063,098,841 bytes. The checker validates manifest digests, sizes and SHA-256 hashes. It refuses an existing mismatched file. Network fetching is explicit and does not read account credentials. If a provider requires authentication, use its approved client outside the checkout and place the exact files in the paths below. Never paste signed URLs or credentials into source or logs.

| Relative to `$DATA` | Source of expected paths and digests |
| --- | --- |
| `cp/profiles/…` | Prepend `cp/` to the paths in [cp.json](manifests/cp.json) |
| `rx/…` | Prepend `rx/` to each local name in [rx.tsv](manifests/rx.tsv). Rename the metadata file to `rx.csv` |
| `human.tsv` and `hgnc_complete_set.txt` | Exact uncompressed snapshots specified in [inputs.py](inputs.py) |

The UniProt service can change its live response. The HGNC object generation may expire. Preserve the original digest if either source changes. Record the missing snapshot and run the unaffected analyses. A newer snapshot requires a separately versioned experiment.

## 3 · Execute independent analyses

Each command needs a fresh output name. Do not run with Python optimizations. The support census and grouped runs need only CPJUMP1. The three precision runs need only RxRx3-core. The language pilot depends on CPJUMP1, RxRx3-core and UniProt. Sensitivity requires the completed pilot and HGNC. Multiple numerical jobs may put pressure on memory, so these commands run sequentially.

### CPJUMP1 only

```bash
python research/strict_support_audit/census.py "$DATA/cp" "$PRIVATE/support"
python "$R/cp/grouped.py" --data-root "$DATA" --output "$PRIVATE/cp-smoke" --smoke
python "$R/cp/grouped.py" --data-root "$DATA" --output "$PRIVATE/cp-full" --workers 2
```

### RxRx3-core only

```bash
python "$R/rx/precision.py" --data-root "$DATA" --out "$PRIVATE/t1" --dtype float32 --threads 1
python "$R/rx/precision.py" --data-root "$DATA" --out "$PRIVATE/t2" --dtype float32 --threads 2
python "$R/rx/precision.py" --data-root "$DATA" --out "$PRIVATE/double" --dtype float64 --threads 2
```

### Description pilot and blinded review

These commands require CPJUMP1, RxRx3-core and the exact UniProt snapshot. Keep the separate key closed until the blind pass has been recorded. See the [review protocol](rx/REVIEW.md).

```bash
python "$R/rx/pilot.py" --data-root "$DATA" --out "$PRIVATE/language"
python "$R/rx/review.py" --language "$PRIVATE/language" --out "$PRIVATE/review"
```

### Joint verification

Both the comparison and fingerprint commands require the language pilot and all three precision directories under the same private run root.

```bash
python "$R/rx/compare.py" --root "$PRIVATE" --out "$PRIVATE/summary"
```

### Sensitivity and fold influence

These commands need the completed language pilot and the HGNC snapshot. They can run without the precision results.

```bash
python "$R/sensitivity/run.py" --data-root "$DATA" --language "$PRIVATE/language" \
  --hgnc "$DATA/hgnc_complete_set.txt" --out "$PRIVATE/sensitivity"
python "$R/sensitivity/report.py" --root "$PRIVATE/sensitivity" --out "$PRIVATE/diagnostics"
python "$R/sensitivity/robustness.py" --data-root "$DATA" --language "$PRIVATE/language" \
  --hgnc "$DATA/hgnc_complete_set.txt" --root "$PRIVATE/sensitivity" --out "$PRIVATE/robustness"
```

## 4 · Interpret the checks

| Analysis | What to inspect | Interpretation |
| --- | --- | --- |
| [Support census](../strict_support_audit/README.md) | `support/summary.json` | Metadata-only scores. The fixed split should recover 180 of 1,079 queries with mean AP 0.1574074074074074. |
| [Grouped validation](cp/README.md) | `cp-full/summary.json` | Inspect support before comparing treatment macro means. Validation splits overlap. |
| [Pilot and precision](rx/README.md) | `summary/verification.json` | Independent AP reconstruction and differences between local precision settings. Preserve any disagreement with historical references. |
| [Sensitivity](sensitivity/README.md) | `sensitivity/completed.json` | Verify full refits completed before reading the [aggregate figure](sensitivity/REPORT.md). |
| [Fold influence](sensitivity/README.md) | `robustness/summary.json` and `robustness/robustness.svg` | Compare the same targets with and without outside source rows. The ranges omit one evaluation fold at a time while keeping fits fixed. |

If you have an aggregate fingerprint reference, run `python "$R/rx/fingerprint.py" --root "$PRIVATE" --reference "$REFERENCE"`. A mismatch reports affected arrays and exits nonzero. This checks exact agreement. An array digest cannot count changes within an array or certify a numeric tolerance when unequal.

Use the [score-blind review worklist](rx/REVIEW.md) generated after the pilot. The provisional annotation screen still requires independent human review. These analyses leave benchmark definitions unchanged. Keep raw inputs, review queues, caches, trained outputs, private receipts and all record-level results outside the repository and transfer package.
