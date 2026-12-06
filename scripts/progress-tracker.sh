#!/usr/bin/env bash
# progress-tracker.sh — tiny monitor wrapper around kanban-watchdog.py.
# Read-only monitor: it only collects fingerprints and NEVER writes board state.
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

# Windows 路径铁律（同 bootstrap-machine.sh 的 to_native）：凡拼给原生程序（python.exe）
# 的路径一律 C:/x/y 盘符正斜杠形式，禁止 /c/x/y——Git Bash 下 SCRIPT_DIR 是 MSYS 形式
# （/d/...），原生 python.exe 不认，exec 时直接 Errno 2。
to_native() { if command -v cygpath &>/dev/null; then cygpath -m "$1" 2>/dev/null || echo "$1"; else echo "$1"; fi; }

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

# 进度快照（只读指纹器，hm-progress monitor 依赖件）：同目录存在才跑（缺文件 =
# 旧部署/测试夹具，静默跳过）。路径先 to_native 归一（MSYS /d/... 原生 python 不认，
# Errno 2 同款坑）；失败打 PROG_ERROR 行即返——下方 watchdog exec 必须照常执行。
SNAPSHOT="$(to_native "${SCRIPT_DIR}/progress_snapshot.py")"
if [[ -f "$SNAPSHOT" ]]; then
  if ! "${PY[@]}" "$SNAPSHOT" --board "$BOARD"; then
    echo "PROG_ERROR progress_snapshot_invocation_failed" >&2
  fi
fi

# watchdog 路径必须先归一成原生盘符正斜杠形式再传给 PY（MSYS /d/... 原生 python 不认）
WATCHDOG="$(to_native "${SCRIPT_DIR}/kanban-watchdog.py")"
exec "${PY[@]}" "$WATCHDOG" --board "${BOARD}"
