#!/usr/bin/env bash
# Runs Luna's unit tests for a self-fix worktree, offline, inside the luna-local image.
#   run-tests.sh                      the whole tests/tools suite
#   run-tests.sh test_x [test_y.Cls]  named unittest modules / classes / methods (from tests/tools)
# The worktree is mounted read-only; Luna's data dir is a throwaway tmpfs.
set -euo pipefail
WT="$(git rev-parse --show-toplevel 2>/dev/null || pwd -P)"
case "$WT" in
  /srv/luna/selffix/work/*) ;;
  *) echo "run-tests.sh: run it from a self-fix worktree (got $WT)" >&2; exit 2 ;;
esac
for a in "$@"; do
  [[ "$a" =~ ^[A-Za-z0-9_.]+$ ]] || { echo "run-tests.sh: not a test name: $a" >&2; exit 2; }
done
if [ $# -eq 0 ]; then set -- discover -s tests/tools -p 'test_*.py'; fi
exec timeout 1100 docker run --rm --network none --memory 3g --cpus 3 --pids-limit 512 \
  -v "$WT":/app:ro -w /app \
  --tmpfs /tmp:rw,size=1g,mode=1777 \
  -e PYTHONPATH=/app:/app/tests/tools -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  -e LUNA_DATA_DIR=/tmp/luna-data -e self_health_enabled=false \
  --entrypoint python luna-local:latest -W ignore -m unittest "$@"
