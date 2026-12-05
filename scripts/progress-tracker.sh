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

# python 探测：逐候选真跑一次 `-c 'import sys'` 验证可执行性——PATH 命中不代表
# 能用（Windows 上 python3 常见是 Store 存根：command -v 命中但一执行就失败）。
# 候选顺序 python3 → python → py -3，全部失败才报错（rc=3）。
# 每个候选用 Bash 数组承载（"py -3" 是两个 argv 元素，整串加引号执行必败）：
# 先 command -v 验首个元素可执行，再 "${cmd[@]}" -c 'import sys' 真跑探测；
# 选中的候选数组存入 PY，最后 exec "${PY[@]}"（整体引号，不被二次分词）。
PY=()
for _cand in "python3" "python" "py -3"; do
  read -r -a _cmd <<< "$_cand"
  if command -v "${_cmd[0]}" >/dev/null 2>&1 && "${_cmd[@]}" -c 'import sys' >/dev/null 2>&1; then
    PY=("${_cmd[@]}")
    break
  fi
done
unset _cand _cmd
if [[ ${#PY[@]} -eq 0 ]]; then
  echo "progress-tracker: no working Python interpreter found (tried: python3, python, py -3)" >&2
  exit 3
fi

exec "${PY[@]}" "${SCRIPT_DIR}/kanban-watchdog.py" --board "${BOARD}"
