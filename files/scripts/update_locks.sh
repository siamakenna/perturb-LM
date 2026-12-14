#!/usr/bin/env bash
# Regenerate the hashed lock files after changing dependencies in pyproject.toml.
# Commit the updated files; CI fails if they are stale (see .github/workflows/extensions.yml).
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${LOCK_PYTHON:-3.11}"
compile() {  # name extras...
  local name=$1; shift
  uv pip compile pyproject.toml "$@" --universal --python-version "$PY" \
    --generate-hashes --quiet --no-header -o "requirements/lock/$name.txt"
}
mkdir -p requirements/lock
compile core
compile dev --extra dev
compile pipeline-cpu --extra dev --extra viz --extra tracking
compile pipeline-gpu --extra dev --extra viz --extra tracking --extra phase3c
compile serve --extra serve --extra viz --extra prototype
echo "Lock files updated in requirements/lock/"
