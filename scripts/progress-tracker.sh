#!/usr/bin/env bash
# progress-tracker.sh — tiny monitor wrapper around kanban-watchdog.py.
# Read-only monitor: it only collects fingerprints and NEVER writes board state.
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

BOARD="${WF_BOARD:-${1:-}}"
if [[ -z "${BOARD}" ]]; then
  echo "progress-tracker: no board given — set WF_BOARD env or pass board as first arg" >&2
  exit 2
fi

PY=""
if command -v python3 >/dev/null 2>&1; then
  PY="python3"
elif command -v python >/dev/null 2>&1; then
  PY="python"
elif command -v py >/dev/null 2>&1; then
  PY="py"
else
  echo "progress-tracker: no Python interpreter found" >&2
  exit 3
fi

exec "${PY}" "${SCRIPT_DIR}/kanban-watchdog.py" --board "${BOARD}"
