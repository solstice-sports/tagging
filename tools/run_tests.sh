#!/bin/sh
# PY selects the Python interpreter for the offline suite. The size check uses uv.
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd) || exit 2
cd "$ROOT" || exit 2
PY=${PY:-$([ -x .venv/bin/python ] && echo .venv/bin/python || echo python3)}
gate() {
  if ! command -v uv >/dev/null 2>&1; then
    echo "Install uv to check sizes. Use --no-gate for the offline tests alone." >&2
    return 1
  fi
  uv run --script tools/gate_repo.py
}
tests() {
  for tool in ffmpeg ffprobe; do
    if ! command -v "$tool" >/dev/null 2>&1; then
      echo "Install FFmpeg with ffprobe for the suite. For a Python-only demo use python3 -m tagging demo." >&2
      return 1
    fi
  done
  "$PY" -I -B -c 'import sys, unittest
sys.path[:0] = [".", "tests"]
unittest.main(module=None, argv=["unittest", "discover", "-s", "tests"])'
}
case ${1:-} in
  gate) gate ;;
  --no-gate) tests ;;
  "") tests; result=$?; gate || result=1; exit "$result" ;;
  *) echo "usage: tools/run_tests.sh [--no-gate|gate]" >&2; exit 2 ;;
esac
