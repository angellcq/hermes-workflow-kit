#!/usr/bin/env bash
# dispatch-lane.sh — 派单器：守卫硬实现 + 三态产出校验（T-KIT-P2）
#
# 用法:
#   bash dispatch-lane.sh <task_id> <agent_or_role> "<prompt>" [project_dir] [board]
#
# 单车道（v5.0-P20，assignee 前缀即路由键）:
#   cc-<角色>  → claude 车道（唯一车道，承担全部代码域），可 --agent 真加载角色
#   cx-*       → 已废止（v5.0-P20）：不再是合法路由，直接派单在参数检查后被拒
#                （exit 2，卡状态不动，发生在 unblock/claim 之前）
#   裸角色名自动补 cc- 前缀。为什么用前缀而不是新增看板字段：哨兵靠 assignee 前缀
#   过滤，前缀是唯一的防抢单机制（真 profile 名会被网关 dispatcher 认领），加字段
#   还要改 list --json 解析与既有卡。
#
# 环境变量（缺省取 wf.env 同名键）:
#   FORCE_DISPATCH=1      跳过守卫②③
#   SKIP_PRODUCE_CHECK=1  收尾直接 complete（透传给 card_check.py）
#   AUDIT_CARD=1          审计/只读卡：允许零改动完成（透传给 card_check.py；卡标题带 [audit] 等效）
#
# 退出码: 0 成功完成 / 1 产出校验未通过(已 block) / 2 参数或环境错误
#         / 3 守卫拒绝派单 / 其他=底层 claude 退出码
#
# T-KIT-OBS-DEV-1 新增两个机制：
#   · lane 结构化结果落盘：claude -p --output-format json 的 stdout 接进临时
#     文件后落盘 <project_dir>/.hermes/logs/lane-<task_id>-<时间戳>.json，并解析
#     is_error/num_turns/stop_reason/total_cost_usd；is_error=true /
#     unrecognized_model / 非零退出时 best-effort 写卡 comment 留痕（旧实现
#     stdout 直接继承进 cron 日志，模型报错只能靠退出码，无结构化留痕）。
#   · 中断回收：claim 后记录 worker PID 到 <project_dir>/.hermes/logs/lane-<task_id>.pid，
#     INT/TERM/EXIT trap 在中断时自动 block(--kind transient)+reclaim 回收卡
#     （旧实现无 trap，进程被杀后卡停在 running 满 claim TTL 7200s 只能人工
#     reclaim）；kanban-watchdog.py 以该 pid 文件探活输出 LANE_PID_DEAD 只读信号。
#
# 为什么有这个脚本：kit 过去的派单是"会话里手工敲 claude -p"，三个实测问题——
#   1) 派单不收尾（零产出被当完成，改动躺在工作区被下一个 worker 覆盖）
#   2) claim 静默失败无人知（工人空转，卡被再派一次，双写同一份文件）
#   3) 角色没真加载（只写进 TASK.md 文本）
# 本脚本把 1)、2) 从文字规则变成代码。3) 由 P4+P6 闭环：P4 装角色到
# ~/.claude/agents/cc-*.md，P6 本脚本按判定顺序真传 --agent（存在才传）+ 权限模式。
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ════════════════════════════════════════════════════════════════
# 配置加载（wf.env 缺省键位 → 环境变量覆盖）
# ════════════════════════════════════════════════════════════════

WF_ENV_FILE="${WF_ENV_FILE:-$SCRIPT_DIR/../config/wf.env}"
# shellcheck disable=SC1090
[[ -f "$WF_ENV_FILE" ]] && . "$WF_ENV_FILE"

WF_BOARD="${WF_BOARD:-}"
# 路由前缀（逗号分隔，缺省 cc-）。cx- 已废止（v5.0-P20）：本脚本在参数检查后
# 直接拒收 cx-*（exit 2），哨兵也只派带合法前缀的卡。
WF_AGENT_PREFIX="${WF_AGENT_PREFIX:-cc-}"
# 【实测 2026-12-03】Windows 上 claude-code 的 shell 工具叫 PowerShell（不是
# Bash），只列 Bash 等于一个 shell 都没授权：`git add/commit` 全落"requires
# approval" 审批墙，而 -p 非交互模式没人能批 → worker 空转/委派子 agent 后挂死。
# 两个名字都列上（Bash 给 git-bash/Linux 侧的机器），PowerShell 给本机。
WF_CLAUDE_ARGS="${WF_CLAUDE_ARGS:---allowedTools Bash,PowerShell,Read,Write,Edit,MultiEdit,Grep,Glob}"
WF_MAX_OUTPUT_TOKENS="${WF_MAX_OUTPUT_TOKENS:-32000}"
WF_PYTHON="${WF_PYTHON:-}"
WF_HERMES="${WF_HERMES:-hermes}"
# claude 可执行可注入（tests/test_dispatch_guards.sh 用假执行器替身）
CLAUDE_BIN="${CLAUDE_BIN:-claude}"
# P6：角色真加载与权限模式。ENABLE=0 强制关闭 --agent；agents 目录可覆盖
# （该路径只被 bash [[ -f ]] 判断用，不传给原生程序，MSYS 形式即可）；
# 权限模式缺省 acceptEdits，值 off 不传（历史实测缺它时 worker 在权限墙上等/被拒，
# 表现为 exit=0 但零产出的假成功）。
WF_CLAUDE_AGENT_ENABLE="${WF_CLAUDE_AGENT_ENABLE:-1}"
WF_CLAUDE_AGENTS_DIR="${WF_CLAUDE_AGENTS_DIR:-$HOME/.claude/agents}"
WF_CLAUDE_PERMISSION_MODE="${WF_CLAUDE_PERMISSION_MODE:-acceptEdits}"
# 【D6=B】审计卡：只读/核对/调研型卡天然零改动，而守卫⑥唯一的产出信号是
# 「HEAD/工作区有没有变」⇒ 必然判 EMPTY → block → 两次即熔断（实测
# t_cb5116ee 就是这样死的，它的三条验收其实早已在 origin/master 满足）。
# 放行条件只有两档，都是显式声明：AUDIT_CARD=1 或卡标题含 [audit]。
# 判定放在 card_check.py（唯一实现），本脚本只透传 + 在 TASK.md/日志留痕，
# 绝不把"零改动"整体放宽——那会放过真正的假 done。
AUDIT_CARD="${AUDIT_CARD:-${WF_AUDIT_CARD:-0}}"

log()  { echo "[$(date +%H:%M:%S)] $*" >&2; }
warn() { echo "[$(date +%H:%M:%S)] ⚠ $*" >&2; }
err()  { echo "[$(date +%H:%M:%S)] ✗ $*" >&2; }

usage() {
  cat >&2 <<'EOF'
用法: bash dispatch-lane.sh <task_id> <agent_or_role> "<prompt>" [project_dir] [board]

  <task_id>       看板卡号（hermes kanban 卡 id，如 t_xxxx）
  <agent_or_role> 工人角色名：cc-* 走 claude 车道（唯一车道，承担全部代码域）；
                  cx-* 已废止（exit 2 拒收）；不带前缀自动补 cc-
  "<prompt>"      派单提示词（写入 TASK.md）
  [project_dir]   目标 git 仓库绝对路径（缺省取 WF_REPO）
  [board]         看板板名（缺省取 WF_BOARD；两处都空 → 参数错误 exit 2）

环境变量:
  FORCE_DISPATCH=1      跳过守卫②③（双重派单/claim 复核）
  SKIP_PRODUCE_CHECK=1  收尾直接 complete（透传给 card_check.py）
  AUDIT_CARD=1          审计/只读卡：允许零改动完成（卡标题带 [audit] 等效）

退出码: 0 成功完成 / 1 产出校验未通过(已 block) / 2 参数或环境错误
        / 3 守卫拒绝派单 / 其他=底层 claude 退出码
EOF
}

# ════════════════════════════════════════════════════════════════
# python 探测（wf.env 的 WF_PYTHON 可能是 Store 存根，要真跑一次验证）
# ════════════════════════════════════════════════════════════════

find_py() {
  local cand
  # 显式配置优先，但必须真跑一次：Windows 的 python3 可能是 Microsoft Store
  # 存根——存在于 PATH、执行却只弹商店/静默退出，用它跑 card_check.py 会
  # 拿到空快照，产出校验整条静默失效。
  for cand in "$WF_PYTHON" python python3; do
    [[ -z "$cand" ]] && continue
    if "$cand" -c "import sys" >/dev/null 2>&1; then
      echo "$cand"; return 0
    fi
    # 只在显式配置坏掉时警告一次
    if [[ "$cand" == "$WF_PYTHON" ]]; then
      warn "WF_PYTHON=$WF_PYTHON 无法执行（可能是 Store 存根），回退自动探测"
    fi
  done
  return 1
}

# 把 MSYS 形式路径转成原生 python 认的形态（C:/...）。
# 这是实测事故：git-bash 里 $SCRIPT_DIR 是 /c/Users/... 形式，$PY_BIN 是原生
# Windows python——原生解释器打不开 /c/... 的**脚本**路径（输出为空、退出码
# 还可能是 0），守卫④快照静默变空 → 降级"不做产出校验" → 三态校验整条失效。
# 有 cygpath 用 cygpath -m（正斜杠混合盘符，python/os 都认）；没有就用
# python 侧 wf_common.native_path（与被测代码同一实现）兜底。
py_native_path() {
  local p="$1"
  if command -v cygpath &>/dev/null; then
    cygpath -m "$p"
  elif [[ -n "$PY_BIN" ]]; then
    "$PY_BIN" -c "import sys; sys.path.insert(0, r'''$SCRIPT_DIR'''); import wf_common; print(wf_common.native_path(sys.argv[1]))" "$p" 2>/dev/null || echo "$p"
  else
    echo "$p"
  fi
}

# 卡状态查询：stdout = 状态名（todo/ready/running/blocked/done/...），失败返回 1
card_status() {
  local id="$1" board="$2"
  local out
  out="$("$WF_HERMES" kanban --board "$board" show "$id" 2>/dev/null | sed -n 's/^  status:[[:space:]]*//p' | head -1 | tr -d '[:space:]')" || return 1
  [[ -z "$out" ]] && return 1
  echo "$out"
}

# 卡标题查询：stdout = 标题（供 EMPTY 评论用），失败返回空串
card_title() {
  "$WF_HERMES" kanban --board "$1" show "$2" 2>/dev/null | sed -n 's/^Task [^:]*:[[:space:]]*//p' | head -1
}

# ── T-KIT-OBS-DEV-1：lane 结构化结果落盘与解析 ──────────────────
# 为什么在 bash 侧做而不是塞给 python 一把梭：本脚本其余判定（快照对比、
# verdict 透传）都在 bash 流程里，JSON 摘要要在 worker 退出后立刻进日志
# （cron stderr），拆出去反而多一层进程间传文件的路径形态坑。

# logs 目录：确保存在 + 自忽略。为什么自忽略 .gitignore（内容 "*"）：
# card_check.py 的指纹来自 git status --porcelain + ls-files -o --exclude-standard，
# lane JSON 落在 <project_dir>/.hermes/logs/ 会被当成 worker 产出 → 真零产出的
# 卡被判 produced（守卫⑥失效）。kit 仓的 .gitignore 有 .hermes/，但本脚本派往
# 任意项目仓，不能假设目标仓也忽略了 .hermes；在 logs 目录里放内容为 "*" 的
# .gitignore 连自身一起忽略，对任何 git 仓都零指纹副作用。
ensure_lane_logs_dir() {
  local logs_dir="$1"
  mkdir -p "$logs_dir" || return 1
  if [[ ! -f "$logs_dir/.gitignore" ]]; then
    printf '*\n' > "$logs_dir/.gitignore" 2>/dev/null || true
  fi
}

# 解析 lane JSON 并打印一行摘要到 stderr（log）。缺失字段/解析失败安全降级
# 为 "-"，绝不改变派单结果判定（解析是旁路留痕，主流程只认退出码+快照）。
# 结果存全局变量 LANE_IS_ERROR / LANE_STOP_REASON / LANE_NUM_TURNS /
# LANE_COST_USD / LANE_RESULT_TEXT，供失败分支的 best-effort comment 拼正文。
LANE_IS_ERROR="-"; LANE_STOP_REASON="-"; LANE_NUM_TURNS="-"; LANE_COST_USD="-"; LANE_RESULT_TEXT="-"
parse_lane_json() {
  local json_file="$1" parsed kv rest
  # 原生 python 不认 MSYS 形式路径（py_native_path 注释里的实测事故），先归一
  json_file="$(py_native_path "$json_file")"
  parsed="$("$PY_BIN" -c "
import json, sys
try:
    with open(sys.argv[1], encoding='utf-8') as fh:
        d = json.load(fh)
except Exception:
    sys.exit(3)
if not isinstance(d, dict):
    sys.exit(3)
def g(k):
    v = d.get(k)
    return '' if v is None else str(v)
print('IERR=' + g('is_error'))
print('STOP=' + g('stop_reason'))
print('TURNS=' + g('num_turns'))
print('COST=' + g('total_cost_usd'))
print('RSLT=' + g('result')[:400])
" "$json_file" 2>/dev/null)" || parsed=""
  while IFS= read -r kv; do
    rest="${kv#*=}"
    case "$kv" in
      IERR=*) LANE_IS_ERROR="${rest:--}" ;;
      STOP=*) LANE_STOP_REASON="${rest:--}" ;;
      TURNS=*) LANE_NUM_TURNS="${rest:--}" ;;
      COST=*) LANE_COST_USD="${rest:--}" ;;
      RSLT=*) LANE_RESULT_TEXT="${rest:--}" ;;
    esac
  done <<EOF2
$parsed
EOF2
  log "lane 结果：is_error=$LANE_IS_ERROR num_turns=$LANE_NUM_TURNS stop_reason=$LANE_STOP_REASON cost_usd=$LANE_COST_USD file=$json_file"
}

# best-effort 卡上留言：worker 报错（is_error=true / unrecognized_model / 非零
# 退出）时把结构化摘要写进卡 comment，模型级错误不再只能靠退出码猜。
# comment 失败绝不上抛（`|| true` + 显式 warn）：留言是旁路留痕，卡状态流转
# 由主流程负责，留言失败不能反过来把一次成功的派单判成失败。
lane_error_comment() {
  # 卡号/板名读全局副本 LANE_TID/LANE_BOARD：本函数可能在任何退出路径被调
  # （含 trap 链），不依赖 main 的 local 变量（EXIT 后已出栈）。
  local reason="$1" exit_code="$2"
  "$WF_HERMES" kanban --board "$LANE_BOARD" comment "$LANE_TID" \
    "lane 异常留痕：$reason
task_id=$LANE_TID lane=claude exit=$exit_code
is_error=$LANE_IS_ERROR num_turns=$LANE_NUM_TURNS stop_reason=$LANE_STOP_REASON cost_usd=$LANE_COST_USD
result 片段：$LANE_RESULT_TEXT" >/dev/null 2>&1 || warn "卡 $LANE_TID 写异常 comment 失败（best-effort，忽略）"
}

# worker 退出码 + JSON 摘要统一判定是否值得写异常 comment：
# 非零退出 / is_error=true / result 文本含 unrecognized_model 三档命中任一即写。
lane_maybe_error_comment() {
  local exit_code="$1"
  if [[ "$exit_code" -ne 0 ]] \
     || [[ "$LANE_IS_ERROR" == "True" ]] \
     || [[ "$LANE_IS_ERROR" == "true" ]] \
     || [[ "$LANE_RESULT_TEXT" == *unrecognized_model* ]]; then
    lane_error_comment "worker 异常" "$exit_code"
  fi
}

# ════════════════════════════════════════════════════════════════
# 主流程
# ════════════════════════════════════════════════════════════════

main() {
  local task_id="${1:-}" agent_in="${2:-}" prompt="${3:-}" project_dir="${4:-}" board="${5:-}"

  # ---- 参数检查（exit 2 = 参数或环境错误）----
  if [[ $# -lt 3 || -z "$task_id" || -z "$agent_in" ]]; then
    usage
    return 2
  fi
  [[ -z "$board" ]] && board="$WF_BOARD"
  [[ -z "$board" ]] && { err "板名必填：第 5 参数或 WF_BOARD（守卫①：kanban/current 是全局指针，会随别的项目漂移，曾出现 claim 打到别的板）"; return 2; }
  [[ -z "$project_dir" ]] && project_dir="${WF_REPO:-}"
  [[ -z "$project_dir" ]] && { err "project_dir 必填：第 4 参数或 WF_REPO（产出校验依赖 git 快照）"; return 2; }

  if ! PY_BIN="$(find_py)"; then
    err "找不到可用的 python（WF_PYTHON 也无效）"
    return 2
  fi

  # 判定器脚本路径转原生形态（原因见 py_native_path 注释）。$SCRIPT_DIR 在
  # git-bash 里是 /c/Users/... 形式，原生 python 打不开 → 快照静默变空。
  local CARD_CHECK_PY
  CARD_CHECK_PY="$(py_native_path "$SCRIPT_DIR/card_check.py")"

  # ---- cx-* 废止路由拒收（v5.0-P20 Claude 单车道）----
  # 必须发生在 unblock/claim 之前：卡状态一字不动（仍 ready），执行器不被调。
  if [[ "$agent_in" == cx-* ]]; then
    err "cx-* 车道已废止（v5.0-P20 Claude 单车道）：请改用 cc- 前缀派单"
    return 2
  fi

  # ---- 工人名规范化（裸角色名补 cc- 前缀）----
  # 兼容传 backend-developer（D1 裁决：assignee=路由键，前缀是防抢单机制——
  # 真 profile 名会被网关 dispatcher 抢单）。前缀取 WF_AGENT_PREFIX 首项；
  # 配置成 cx- 或空都强制回落 cc-，绝不用废止前缀给裸角色名补前缀。
  local agent_name="$agent_in" default_prefix="${WF_AGENT_PREFIX%%,*}"
  case "$agent_name" in
    cc-*) : ;;
    *)
      case "$default_prefix" in
        ""|cx-) default_prefix="cc-" ;;
      esac
      agent_name="${default_prefix}${agent_name}"
      ;;
  esac

  # ═══ 守卫①：全程显式 --board ═══
  # kanban/current 是全局指针，会随别的项目漂移；不带 --board 的 claim 曾
  # 静默打到别的板。本脚本所有 kanban 子命令一律显式 --board "$BOARD"，
  # 且板名必填（上面已挡）。
  local BOARD="$board"

  # ═══ 守卫②：claim 前查状态 ═══
  # 挡"网关 dispatcher 已派人 + 你手动再派一个"的双写：卡已是 running 说明
  # 有工人在跑，再派就是两个 worker 写同一份文件。
  local st_before
  if ! st_before="$(card_status "$task_id" "$BOARD")"; then
    err "取不到卡 $task_id 的状态（show 失败），拒绝派单"
    return 3
  fi
  if [[ "$st_before" == "running" && "${FORCE_DISPATCH:-0}" != "1" ]]; then
    warn "卡 $task_id 已是 running（可能有 worker 在跑），拒绝重复派单；确认无误可 FORCE_DISPATCH=1 重派"
    return 3
  fi

  # ═══ 守卫③：claim 后复核 ═══
  # claim 会静默失败（输出被丢弃时"命令跑完了，什么都没发生"）→
  # 「worker 在跑、看板显示 todo」→ 卡被再派一次。所以 unblock + claim 后
  # 必须重查状态，非 running 一律视为 claim 失败，把真实原因亮出来。
  if [[ "$st_before" != "running" || "${FORCE_DISPATCH:-0}" != "1" ]]; then
    "$WF_HERMES" kanban --board "$BOARD" unblock "$task_id" \
      --reason "dispatch-lane 重派前解阻" >/dev/null 2>&1 || true
  fi
  local claim_out claim_rc
  # claim 输出必须捕获带回（静默失败的表现就是输出被丢弃后无人看真实原因）
  claim_out="$("$WF_HERMES" kanban --board "$BOARD" claim "$task_id" --ttl 7200 2>&1)" && claim_rc=0 || claim_rc=$?
  log "claim: $claim_out"

  local st_after
  st_after="$(card_status "$task_id" "$BOARD" || true)"
  if [[ "$st_after" != "running" && "${FORCE_DISPATCH:-0}" != "1" ]]; then
    # 多半是父卡未完成（依赖未满足，claim 被状态机顶回），把真实状态亮给操作员
    err "claim 后状态仍为 ${st_after:-未知}（claim ${claim_rc}）：$claim_out"
    err "多半是父卡未完成或依赖未满足；确认依赖已收口后重试，或 FORCE_DISPATCH=1 硬派"
    return 3
  fi

  # ═══ T-KIT-OBS-DEV-1 需求#8：中断/退出时回收卡状态 ═══
  # 机制根因：本脚本无 trap 时，进程被 INT/TERM/kill 后卡停在 running，
  # claim 锁要满 TTL（7200s）才自动过期，期间哨兵守卫②看到 running 直接
  # 拒派 → 卡死 2 小时只能人工 reclaim。trap 在 claim 成功（卡已 running）
  # 之后立即挂上：任何异常退出路径都先把卡救回来。
  # 幂等：handler 先查卡状态，仅 running 才动作；正常完成/失败路径已把卡
  # 流转成 done/blocked，EXIT trap 再触发时状态检查不命中，不会重复处理。
  # block 后不顶回 ready：block --kind transient 落 blocked 态，避免哨兵
  # 立刻重派同一张中断卡（中断原因未明，重派可能再次撞同样的坑）。
  LANE_TRAP_ARMED=1
  # trap handler 用全局副本：EXIT trap 在 main return 之后触发，main 的 local
  # 变量已出栈（bash 动态作用域救不了已返回的栈帧），handler 必须读全局变量。
  LANE_TID="$task_id"
  LANE_BOARD="$BOARD"
  lane_cleanup_on_interrupt() {
    # 未到 claim 成功（trap 已挂但卡还没 running）→ 无卡可救
    [[ "${LANE_TRAP_ARMED:-0}" == "1" ]] || return 0
    [[ "${LANE_FINISHED:-0}" == "1" ]] && return 0   # 正常收尾过，别重复处理
    # 只救 running：done/blocked 等状态说明主流程已收尾（幂等的关键检查）
    local st_now
    st_now="$(card_status "$LANE_TID" "$LANE_BOARD" 2>/dev/null || true)"
    [[ "$st_now" != "running" ]] && return 0
    warn "lane 进程被中断/异常退出（信号=$1），自动回收卡 $LANE_TID"
    # 先 block（--kind transient：临时故障，不进人工池也不顶回 ready）再
    # reclaim（摘 claim_lock）；顺序沿用既有失败路径的实测结论：block 后
    # reclaim 不会把卡顶回 ready，熔断/中断语义都保得住。
    "$WF_HERMES" kanban --board "$LANE_BOARD" block "$LANE_TID" \
      --kind transient --reason "lane 进程被中断/异常退出，worker 已停（自动回收）" >/dev/null 2>&1 || true
    "$WF_HERMES" kanban --board "$LANE_BOARD" reclaim "$LANE_TID" >/dev/null 2>&1 || true
  }
  trap 'lane_cleanup_on_interrupt EXIT' EXIT
  trap 'lane_cleanup_on_interrupt INT'  INT
  trap 'lane_cleanup_on_interrupt TERM' TERM

  # ═══ 守卫③b：以 claim 解析出的工作目录为准 ═══
  # `hermes kanban claim` 会把真实工作目录解析出来打印 `Workspace: <path>`
  # （worktree 卡在这一步才创建工作树，scratch 卡得到板专属 scratch 目录）。
  # caller 传进来的 project_dir 只是仓库根：worktree/scratch 卡按它干活会
  # 改错仓（实测 t_cb5116ee 的 worktree 早已不存在，派单仍会在套件仓根跑，
  # 且快照取的是错的树 → 判定必错）。dir/worktree 卡一律以 claim 解析为准；
  # legacy scratch 卡的 claim 目录是现建的空目录，仍沿用 caller 的仓库根。
  local claim_ws="" ws_kind="${WF_CARD_WORKSPACE_KIND:-}"
  claim_ws="$(printf '%s\n' "$claim_out" | sed -n 's/^Workspace:[[:space:]]*//p' | tail -1 | tr -d '\r')"
  if [[ -n "$claim_ws" && "$claim_ws" != "$project_dir" ]]; then
    # 只认 dir / worktree（或确实带 .git 的树）：legacy 卡 kind 为空 = scratch，
    # claim 会给它现建一个**空**目录，把 worker 扔进去等于零产出。
    if [[ "$ws_kind" == "dir" || "$ws_kind" == "worktree" || -e "$claim_ws/.git" ]]; then
      if [[ -d "$claim_ws" ]]; then
        log "工作目录以 claim 解析为准：$claim_ws（caller 传入：$project_dir）"
        project_dir="$claim_ws"
      else
        warn "claim 报的工作目录不存在：$claim_ws，回退 caller 传入的 $project_dir"
      fi
    else
      log "claim 解析：$claim_ws（kind=${ws_kind:-未声明}/scratch）→ 沿用 caller 的 $project_dir"
    fi
  fi
  if [[ ! -d "$project_dir" ]]; then
    err "工作目录不存在：$project_dir —— 拒绝派单（worker 会改错仓或立刻失败）"
    "$WF_HERMES" kanban --board "$BOARD" block "$task_id" \
      "派单工作目录不存在：$project_dir" >/dev/null 2>&1 || true
    "$WF_HERMES" kanban --board "$BOARD" reclaim "$task_id" >/dev/null 2>&1 || true
    return 2
  fi

  # 【D6=B】审计卡判定与留痕：环境变量 AUDIT_CARD=1，或卡标题含 [audit]
  # （与 card_check.py 的 AUDIT_MARKER 同一语义）。判定器里同样认这两档，
  # 这里提前算出来是为了：① 日志可见 ② TASK.md 里给 worker 明确指令
  # （"不要为了凑产出而改文件"），否则 worker 会硬造一个改动把审计卡变成
  # 修改卡。真正放行仍只由 card_check.py 决定。
  local audit_mode=0 title_probe=""
  if [[ "$AUDIT_CARD" == "1" ]]; then
    audit_mode=1
  else
    title_probe="$(card_title "$BOARD" "$task_id" 2>/dev/null | tr '[:upper:]' '[:lower:]' || true)"
    [[ "$title_probe" == *"[audit]"* ]] && audit_mode=1
  fi
  if [[ "$audit_mode" == "1" ]]; then
    log "审计卡模式：允许零改动完成（仍拍前后快照留痕）"
  fi

  # ═══ 守卫④：派单前快照 ═══
  # 路径先过 native_path 转换（git-bash 的 /d/tmp 传给原生 python 会
  # chdir 失败 NotADirectoryError——转换在 python 侧 wf_common.native_path 做）。
  # 取不到快照时明确警告并标记本次"不做产出校验"（fail-open 但留痕），
  # 因为没基准线就没法比；真正的 fail-closed 在收尾侧兜（判定异常→评论）。
  local snap_before="" no_check=""
  snap_before="$("$PY_BIN" "$CARD_CHECK_PY" snapshot "$project_dir" 2>/dev/null)" || true
  if [[ ! "$snap_before" =~ ^[0-9a-f]+[[:space:]] || "$snap_before" != *$'\t'* ]]; then
    warn "取不到派单前快照（card_check snapshot 失败），本次派单将不做产出校验"
    no_check=1
    snap_before=""
  fi

  # ---- 写 TASK.md（防空任务：worker 的启动指令只有"读 TASK.md 并执行"）----
  # 单车道（v5.0-P20）：TASK.md 只保留"全代码域"边界，允许改动的文件范围由
  # 卡面 files_scope 控制，不按前后端禁改。
  local lane_hint="全代码域（Claude 单车道，承担全部代码改动）。允许修改的文件范围以卡面 files_scope 为准；越界时停下来在卡上说明并 block，不要擅自扩散。"
  local tmpdir task_md
  tmpdir="$(mktemp -d)"
  # TASK.md 路径必须先转原生形态再交给 worker：mktemp 返回 MSYS 形式 /tmp/tmp.xxx，
  # 原生 claude 会把 /tmp 解析成当前盘根（D:\tmp\...）→ 读不到任务卡、零产出被 block。
  task_md="$(py_native_path "$tmpdir")/TASK.md"
  # 【实测缺陷 2026-12-03】原来用未加引号的 heredoc（<<EOF）写 TASK.md：正文与
  # 静态约束里的反引号会被 bash 当命令替换执行——实测每次派单都会去跑一次
  # 「hermes」（无子命令 → 起 TUI → NoConsoleScreenBufferError 整段 traceback）
  # 和「A && B」里的 A（line 286: A: command not found），且卡正文里带反引号
  # 就是任意命令注入。改成 printf 传值 + 引号 heredoc 写静态段，正文一字不展开。
  {
    printf '# 任务\n\n%s\n\n## 角色\n%s\n\n## 车道\nclaude —— %s\n\n## 工作目录\n%s\n\n## 任务卡\n%s（板：%s）\n\n' \
      "$prompt" "$agent_name" "$lane_hint" "$project_dir" "$task_id" "$BOARD"
    cat <<'EOF'
## 执行约束
- 需求正文已在上文，不必（也无法）去查看板：「hermes」CLI 在 -p 非交互模式下会撞审批墙。
- 命令用 shell 工具直接跑（Windows 上是 PowerShell 工具）；不要写「A && B」这种链式命令，
  会被判定"含多个操作需人工批准"而卡死——一条一条执行。
EOF
    if [[ "$audit_mode" == "1" ]]; then
      cat <<'EOF'
## 审计卡模式
- 本卡是只读/审计卡：判定器已放行"零改动完成"，**不要为了凑产出而修改任何文件**。
- 把结论直接打印在最终输出里（会进派单日志），逐条给证据（`文件:行` 或命令与输出）。
- 若确实需要改动才能给出结论，停下来在输出里说明原因，不要擅自改代码。
EOF
    fi
  } > "$task_md"

  # ═══ 守卫⑤：默认注入工具白名单 + 输出上限 ═══
  # WF_CLAUDE_ARGS 默认 --allowedTools 逗号分隔（空格分隔无效！实测空格写法
  # 会导致工人第一步 Bash 被权限墙拒、静默空转、返回 exit=0 假成功）。
  # CLAUDE_CODE_MAX_OUTPUT_TOKENS 默认 2048 会截断长报告并崩，这里抬到 32000。
  export CLAUDE_CODE_MAX_OUTPUT_TOKENS="${WF_MAX_OUTPUT_TOKENS:-32000}"

  # ═══ 角色真加载判定（P6）：存在才传 --agent，不存在/为空/关闭都留痕 ═══
  # claude 对不存在的 --agent 会直接报错退出（比"没加载角色"更糟），所以
  # 文件存在性是硬前置。判定顺序固定：关闭 → assignee 为空 → 存在 → 跳过。
  local agent_flag=()
  if [[ "$WF_CLAUDE_AGENT_ENABLE" == "0" ]]; then
    log "角色加载：关闭（WF_CLAUDE_AGENT_ENABLE=0）"
  elif [[ -z "$agent_name" ]]; then
    log "角色加载：跳过（卡上没有 assignee）"
  elif [[ -f "$WF_CLAUDE_AGENTS_DIR/$agent_name.md" ]]; then
    agent_flag=(--agent "$agent_name")
    log "角色加载：--agent $agent_name"
  else
    log "角色加载：跳过（$WF_CLAUDE_AGENTS_DIR/$agent_name.md 不存在，请先跑 scripts/install-claude-agents.sh）"
  fi

  # 权限模式（P6）：缺省 acceptEdits，off 不传；位置必须在 --output-format json 之前
  local perm_flag=()
  if [[ "$WF_CLAUDE_PERMISSION_MODE" != "off" && -n "$WF_CLAUDE_PERMISSION_MODE" ]]; then
    perm_flag=(--permission-mode "$WF_CLAUDE_PERMISSION_MODE")
  fi

  local worker_rc=0
  # ── Claude 执行分支（唯一车道）──
  # TASK.md 在 mktemp 的 MSYS 路径下（/tmp/tmp.XXX），原生 claude 不认这个
  # 形态：实测它先 Read /tmp/... 报 File does not exist，再 Glob %TEMP% 才
  # 找到，白烧 5+ 轮。喂给 worker 的必须是原生路径。
  local task_md_native
  task_md_native="$(py_native_path "$task_md")"
  # 【实测缺陷 2026-12-03】原实现只把 project_dir 写进 TASK.md，进程 cwd 仍
  # 是调用者（cron/哨兵）的目录——claude 的写入范围 = 会话工作目录，于是
  # 要么被权限墙挡，要么在错的仓库里改文件、快照对比的却是另一个树。
  # 必须真 cd 进工作目录再起 worker。
  log "派单 [task=$task_id lane=claude agent=$agent_name board=$BOARD workdir=$project_dir]"
  # --add-dir 把 TASK.md 所在临时目录加进可访问范围：worker 的 cwd 现在是
  # 项目目录，"只允许访问会话工作目录"的限制会让它读不到 %TEMP% 里的
  # TASK.md（实测会先 Read 失败再 Glob 到处翻，白烧轮次）。
  local add_dir=("--add-dir" "$(py_native_path "$tmpdir")")

  # ═══ T-KIT-OBS-DEV-1 需求#7：lane 结构化结果落盘 ═══
  # 机制根因：claude -p --output-format json 的 stdout 原来直接继承——cron/
  # 哨兵调用时进日志就散了，result/stop_reason/num_turns/total_cost_usd/
  # is_error 全部丢失，模型级报错（如 unrecognized_model）只能靠退出码猜。
  # 现在用一个临时文件接住 stdout，结束后既打印回 stdout（不丢现有行为：
  # card-sentinel.py 以 stdout=None 继承本脚本 stdout），又落盘持久 JSON。
  local lane_logs_dir lane_json_file lane_json_tmp lane_pid_file worker_pid=0
  lane_logs_dir="$(py_native_path "$project_dir")/.hermes/logs"
  # 目录建不起来（只读盘等）不致命：落盘失败只影响留痕，派单主流程照走
  if ensure_lane_logs_dir "$lane_logs_dir"; then
    # 文件名 lane-<task_id>-<YYYYmmdd-HHMMSS>.json：task_id 在前，按 task_id
    # 排序/通配才能把同一张卡的历史派单聚在一起（时间戳只是防同卡覆盖）。
    lane_json_file="$lane_logs_dir/lane-${task_id}-$(date +%Y%m%d-%H%M%S).json"
    lane_json_tmp="$tmpdir/lane-stdout.json"
  else
    lane_json_file=""; lane_json_tmp=""
    warn "lane 日志目录创建失败（$lane_logs_dir），本次 JSON 结果不落盘"
  fi
  # worker PID 文件（需求#8 配套）：watchdog 以此探活输出 LANE_PID_DEAD。
  # 正常收尾删除；进程被杀时文件残留——残留正是 watchdog 判"worker 死"的依据。
  lane_pid_file="$lane_logs_dir/lane-${task_id}.pid"

  # pid 文件必须在 worker 启动前写好：watchdog 探活窗口要覆盖 worker 的
  # 整个生命周期，先写后启才不会有"worker 已跑但 pid 未登记"的盲区。
  # 启动前先写脚本自身 PID 占位（此刻 worker PID 还不存在）；worker 起来后
  # 覆盖成 worker 真 PID——watchdog 只认第一行的 PID，探活对象必须是 worker。
  if [[ -n "$lane_json_file" ]]; then
    printf '%s %s\n' "$$" "$(date +%Y-%m-%dT%H:%M:%S%z)" > "$lane_pid_file" 2>/dev/null || lane_pid_file=""
  fi

  # ── worker 启动（后台 + wait，为的是拿到 worker PID 供中断 kill）──
  # 子壳先 cd 再 exec claude：exec 让子壳被 claude 本体替换，$! 就是 claude
  # 的真 PID（不 exec 则 $! 是子壳 PID，kill 它杀不到 claude）。
  # stdout 去向：临时文件接住（结束后回显 + 落盘）；日志目录建不起来时退回
  # 直接继承 stdout（保持旧行为，落盘整体放弃——留痕可丢，主流程不能歪）。
  if [[ -n "$lane_json_tmp" ]]; then
    ( cd "$project_dir" && exec "$CLAUDE_BIN" -p "读 $task_md_native 并严格执行。完成后输出修改文件清单与 diff 摘要。" \
        "${add_dir[@]}" \
        $WF_CLAUDE_ARGS \
        "${agent_flag[@]}" "${perm_flag[@]}" \
        --output-format json
    ) > "$lane_json_tmp" &
  else
    ( cd "$project_dir" && exec "$CLAUDE_BIN" -p "读 $task_md_native 并严格执行。完成后输出修改文件清单与 diff 摘要。" \
        "${add_dir[@]}" \
        $WF_CLAUDE_ARGS \
        "${agent_flag[@]}" "${perm_flag[@]}" \
        --output-format json
    ) &
  fi
  worker_pid=$!
  # pid 文件覆盖为 worker 真 PID（第一行是 watchdog 探活对象，必须是 worker
  # 而不是脚本自身：脚本死了 worker 可能还活着，反之脚本活着不代表 worker 活）
  if [[ -n "$lane_pid_file" && "$worker_pid" -gt 0 ]]; then
    printf '%s %s\n' "$worker_pid" "$(date +%Y-%m-%dT%H:%M:%S%z)" > "$lane_pid_file" 2>/dev/null || true
  fi
  # 中断时把 worker 一起带走 + 卡状态回收：INT/TERM 的 handler 必须同时做两件
  # 事（前面 claim 后挂的 lane_cleanup_on_interrupt 会被这里覆盖，所以这里
  # 合并两个动作），EXIT 的卡回收 trap 不受影响继续保留。
  # set -u 下 worker_pid 若未定义（INT 在 claim 后、启动前到达），kill 会抛
  # unbound variable 把 handler 打断——先判空再 kill。不能用 kill 0 兜底：
  # POSIX 里 kill 0 是杀整个进程组，会把调用方（哨兵/cron）一起带走。
  trap '[[ -n "${worker_pid:-}" ]] && kill "$worker_pid" 2>/dev/null; lane_cleanup_on_interrupt INT'  INT
  trap '[[ -n "${worker_pid:-}" ]] && kill "$worker_pid" 2>/dev/null; lane_cleanup_on_interrupt TERM' TERM

  # 同步等待 + 实时回显：claude 的 JSON 进临时文件（不刷屏），脚本保持前台
  # wait，SIGINT/TERM 到来时 trap 先杀 worker 再走卡回收。
  wait "$worker_pid" 2>/dev/null
  worker_rc=$?

  trap - INT TERM   # worker 已退出，中断转发 trap 摘除，避免误杀新进程

  # 原始 JSON 回显到 stdout（保持旧行为：调用方 stdout=None 直接继承），
  # 再落盘持久文件。落盘失败不影响主流程。
  if [[ -n "$lane_json_tmp" && -s "$lane_json_tmp" ]]; then
    cat "$lane_json_tmp"
    if [[ -n "$lane_json_file" ]]; then
      cp "$lane_json_tmp" "$lane_json_file" 2>/dev/null \
        || warn "lane JSON 落盘失败：$lane_json_file"
    fi
  elif [[ -n "$lane_json_tmp" ]]; then
    # 零产出（claude 崩溃没吐 JSON）：也留一个空文件占位，证明 lane 跑过
    : > "${lane_json_file:-/dev/null}" 2>/dev/null || true
  fi

  # 解析 JSON 摘要（旁路留痕，失败不影响判定）+ 异常时 best-effort 写卡
  parse_lane_json "${lane_json_tmp:-$lane_json_file}"
  # exit=0 但模型级报错（is_error=true / unrecognized_model）：退出码看不出来，
  # 必须 comment 留痕，否则"假成功"只有 stdout 里有证据而卡上无痕。
  # worker_rc≠0 的异常 comment 由守卫⑥失败分支统一写（这里重复写会双 comment）。
  if [[ "$worker_rc" -eq 0 ]]; then
    lane_maybe_error_comment 0
  fi

  rm -rf "$tmpdir"

  # ═══ 守卫⑥：三态产出校验收尾 ═══
  # worker（claude）底层退出码 ≠ 0：没跑完，不存在"校验产出"，直接 block 并透传。
  # 挡"worker 崩了但脚本当成成功收尾"。
  if [[ "$worker_rc" -ne 0 ]]; then
    lane_maybe_error_comment "$worker_rc"
    "$WF_HERMES" kanban --board "$BOARD" block "$task_id" \
      "lane($agent_name) 失败 exit=$worker_rc，详见 worker 日志" >/dev/null 2>&1 || true
    # claim 释放（best-effort）：block 只改状态不摘 claim_lock，锁挂着的话
    # 下轮哨兵命中"已 claim"静默跳过——盲区（T-KIT-P3A bug2）。实测 block
    # 后 reclaim 不会把卡顶回 ready，熔断语义保得住。
    "$WF_HERMES" kanban --board "$BOARD" reclaim "$task_id" >/dev/null 2>&1 || true
    log "worker 失败（exit=$worker_rc），卡已 block，已尝试释放 claim"
    LANE_FINISHED=1
    [[ -n "$lane_pid_file" ]] && rm -f "$lane_pid_file"
    return "$worker_rc"
  fi

  # SKIP_PRODUCE_CHECK=1：操作员显式跳过校验（透传给 card_check.py 由其守卫①处理，
  # 这里同样直接 complete，与判定器 skip(2) 语义一致）
  if [[ "${SKIP_PRODUCE_CHECK:-0}" == "1" || -n "$no_check" ]]; then
    [[ -n "$no_check" ]] && warn "无快照基准线，按任务卡约定本次不做产出校验，直接收尾"
    "$WF_HERMES" kanban --board "$BOARD" complete "$task_id" \
      --summary "lane($agent_name) 完成（跳过产出校验）" --result "exit=0" >/dev/null 2>&1 || true
    log "收尾：complete（跳过产出校验）"
    LANE_FINISHED=1
    [[ -n "$lane_pid_file" ]] && rm -f "$lane_pid_file"
    return 0
  fi

  # 三态判定：0 produced / 1 EMPTY / 2 skip / 其他=判定器异常
  # 【硬约束】快照由 card_check.py（Python）统一生成，bash 只原样带回
  # snap_before / snap_after 字符串——曾有实现让 bash 自己算指纹
  # （CRLF/LF 不一致）导致判定恒为"有产出"，守卫从未生效。
  local snap_after verdict_out verdict_rc
  snap_after="$("$PY_BIN" "$CARD_CHECK_PY" snapshot "$project_dir" 2>/dev/null)" || true
  # 审计卡标记必须显式带上：wf.env 里设的 AUDIT_CARD 是 source 出来的普通
  # 变量（非 export），不会自动进 python 子进程的环境。
  verdict_out="$(AUDIT_CARD="$audit_mode" "$PY_BIN" "$CARD_CHECK_PY" verdict "$project_dir" "$BOARD" "$task_id" "$snap_before" 2>&1)"
  verdict_rc=$?

  case "$verdict_rc" in
    0)  # produced
      "$WF_HERMES" kanban --board "$BOARD" complete "$task_id" \
        --summary "lane($agent_name) 完成" --result "exit=0 produced" >/dev/null 2>&1 || true
      log "收尾：complete（produced：$verdict_out）"
      LANE_FINISHED=1
      [[ -n "$lane_pid_file" ]] && rm -f "$lane_pid_file"
      return 0
      ;;
    1)  # EMPTY：假 done，block + 评论留证
      # 快照对比写进评论，格式 <HEAD>\t<指纹>，供人工复核 git 历史
      "$WF_HERMES" kanban --board "$BOARD" block "$task_id" \
        "⚠️ 产出校验未通过（疑似假 done）：$verdict_out" >/dev/null 2>&1 || true
      # claim 释放（best-effort）：同上，防 claim_lock 挂着堵住哨兵下轮判定；
      # 实测 block 后 reclaim 不回摆 ready，block 语义保得住（T-KIT-P3A bug2）。
      "$WF_HERMES" kanban --board "$BOARD" reclaim "$task_id" >/dev/null 2>&1 || true
      "$WF_HERMES" kanban --board "$BOARD" comment "$task_id" \
        "产出校验说明：$verdict_out
派单前快照：$snap_before
收尾时快照：$snap_after" >/dev/null 2>&1 || true
      err "产出校验未通过（EMPTY），卡已 block，已尝试释放 claim：$verdict_out"
      LANE_FINISHED=1
      [[ -n "$lane_pid_file" ]] && rm -f "$lane_pid_file"
      return 1
      ;;
    2)  # skip：验证型卡 / 非 git / 显式跳过
      "$WF_HERMES" kanban --board "$BOARD" complete "$task_id" \
        --summary "lane($agent_name) 完成（校验不适用：$verdict_out）" --result "exit=0 skip" >/dev/null 2>&1 || true
      log "收尾：complete（skip：$verdict_out）"
      LANE_FINISHED=1
      [[ -n "$lane_pid_file" ]] && rm -f "$lane_pid_file"
      return 0
      ;;
    *)  # 判定器异常退出：显式降级为 skip，但必须留痕，不许静默 fail-open
      warn "判定器异常退出(exit=$verdict_rc)，本次未做校验：$verdict_out"
      "$WF_HERMES" kanban --board "$BOARD" complete "$task_id" \
        --summary "lane($agent_name) 完成" --result "exit=0 判定器异常未校验" >/dev/null 2>&1 || true
      "$WF_HERMES" kanban --board "$BOARD" comment "$task_id" \
        "判定器异常退出(exit=$verdict_rc)，本次未做校验。派单前快照：$snap_before；收尾时快照：$snap_after" >/dev/null 2>&1 || true
      LANE_FINISHED=1
      [[ -n "$lane_pid_file" ]] && rm -f "$lane_pid_file"
      return 0
      ;;
  esac
}

main "$@"
exit $?
