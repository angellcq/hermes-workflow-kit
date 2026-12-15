#!/usr/bin/env bash
# test_dispatch_guards.sh — 派单器六道守卫 + 三态产出校验测试（T-KIT-P2 §2.6）
#
# 用假执行器（claude 替身，记录参数、按场景决定是否 git commit）覆盖 6 个分支，
# 全部断言退出码与看板状态。自建一次性看板（kit-p2-selftest-guards），结束归档清理，
# 不碰 hermes-kit 等正式板的任何卡。
#
# 10 个分支（B1–B6 守卫判定；B7–B10 角色真加载 + 权限模式，T-KIT-P6）：
#   B1 卡已是 running        → 退出码 3，假执行器未被调用（调用记录文件证明）
#   B2 claim 后非 running    → 退出码 3（模拟父卡未完成：用父卡未 done 的子卡）
#   B3 工人产出（假执行器 commit）→ 退出码 0，卡 done，摘要含 produced
#   B4 工人零产出（exit 0 不改文件）→ 退出码 1，卡 blocked，评论含两次快照对比
#   B4b 本来就是 ?? 的脏文件被改内容（状态行不变，T-KIT-D2-CARDCHECK-FP）
#      → 指纹须含 ls-files 内容 blob hash，检出产出：退出码 0，卡 done，含 produced
#   B5 验证型卡零产出（标题含 [只读] 校验关键词；T-KIT-P12 契约：验证型判定
#      只匹配卡标题，正文关键词不参与）→ 退出码 0，卡 done
#   B6 工人 exit=7           → 卡 blocked，脚本退出码 7
#   B7 agents 目录有该角色   → 参数含 --agent 与 --permission-mode acceptEdits
#   B8 agents 目录无该角色   → 参数不含 --agent；日志含「角色加载：跳过」；卡仍 done
#   B9 ENABLE=0（角色文件在）→ 参数不含 --agent
#   B10 PERMISSION_MODE=off  → 参数不含 --permission-mode
#   B11 cx-* 直接派单          → 已废止：unblock/claim 之前 exit 2，卡保持 ready，
#                                claude/codex 均未被调用（v5.0-P20 Claude 单车道）
#   B12 审计卡（标题含 [audit]）零产出 → 退出码 0，卡 done，摘要含 audit（D6=B）
#   B13 AUDIT_CARD=1（标题无标记）零产出 → 退出码 0，卡 done，TASK.md 含审计卡模式段
#   B14 worker 只改不提交      → 守卫⑥仍判 produced（工作区指纹变化），不再代提交
#                                （HEAD 不前进），退出码 0，卡 done
#   B15 静态                   → 无 Codex 车道/沙箱/代提交残留；TASK.md 无前端禁改，
#                                只留全代码域边界
#
# ⚠ 路径形态陷阱（实测踩过）：传给**原生程序**（git、假执行器内的 git、
# dispatch-lane.sh 的 project_dir 参数）的路径必须是 C:/... 形式；
# MSYS 的 /c/... 形式原生 git 报 fatal: cannot change to '...'。
# 所以全部经 native_path（scripts/wf_common.py，与被测代码同一实现）
# 转成 Windows 原生形态后才使用。纯 bash 内部路径（mkdir/rm/hermes CLI 不敏感）
# 不受此限制。
#
# ⚠ 运行耗时：约 6 个分支 × 每分支 2-4 次 hermes CLI 调用（单次约 2-4 秒），
# 全量实测约 1-2 分钟。每个分支内 show 只调一次，状态/评论从同一份输出取。
#
# ⚠ stdin 必须关掉（实测踩过）：hermes CLI 在**非 tty** 下遇到需要确认/读取输入的分支会
# 永久等待，整条 run_tests.sh 就挂在这一步（实测挂 > 8 分钟，无任何输出）。由调用方
# 逐个调用点加 `</dev/null` 太容易漏，改为本脚本开头一次性 `exec </dev/null`。
set -uo pipefail
exec </dev/null

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

TEST_BOARD="kit-p2-selftest-guards-$$"
# 板名必须每次唯一：board rm 是「归档」，归档板同名无法再 create
# （实测：上一轮被杀的 run 归档了 kit-p2-selftest-guards，下一轮
#  claim 直接报 "board ... is archived; refusing to recreate its database"，
#  29 条断言连锁全红——看着像代码回归，其实是板名复用）。
# 临时目录必须每次唯一：固定路径 .test-tmp/guards 会让「上一轮被杀但残留的
# dispatch-lane」继续往同一份 fake-claude.calls 追加，B11 的
# 「claude 未被误调」断言就会读到别的卡（实测：--agent cc-backend-developer）残留行
# 而假红。并发跑两份测试时同理。
mkdir -p "$ROOT/.test-tmp"
TMP="$(mktemp -d "$ROOT/.test-tmp/guards.XXXXXX")"
CALL_LOG="$TMP/fake-claude.calls"

PASS=0; FAIL=0
ok()  { echo "  ✓ $1"; PASS=$((PASS+1)); }
bad() { echo "  ✗ $1"; FAIL=$((FAIL+1)); }

find_py() {
  if command -v python &>/dev/null; then command -v python
  elif command -v python3 &>/dev/null; then command -v python3
  else echo ""; fi
}
PY=$(find_py)
HERMES_BIN="$(command -v hermes || echo hermes)"

# native pathbridge：MSYS 路径 → 原生形态（优先 cygpath -m；无则用
# scripts/wf_common.py 的 native_path——与被测代码同一个实现，保证一致）
native_of() {
  if command -v cygpath &>/dev/null; then
    cygpath -m "$1"
  else
    "$PY" - "$1" <<'PYEOF'
import sys, os
sys.path.insert(0, os.path.join("scripts"))
import wf_common
print(wf_common.native_path(sys.argv[1]))
PYEOF
  fi
}

# ── 假执行器：记录参数；FAKE_CLAUDE_MODE=commit 时在项目里写新文件再 commit ──
FAKE_CLAUDE="$TMP/fake-claude.sh"
cat > "$FAKE_CLAUDE" <<'FAKEEOF'
#!/usr/bin/env bash
# 假 claude：把调用参数追加到 $FAKE_CLAUDE_CALLS，按 $FAKE_CLAUDE_MODE 行为：
#   none    = exit 0 什么都不改（零产出）
#   commit  = 在 $FAKE_CLAUDE_REPO 写一个新文件并 git commit（真产出）。
#     注意必须先写新文件：只跑 add+commit 时若工作区是干净的就
#     "nothing to commit"，HEAD 不变，产出校验正确判 EMPTY——
#     第一次实测 B3 就因此误败（这不是守卫的错，是替身没产出）。
#   fail7   = exit 7（worker 崩溃）
#   dirty   = 只把 $FAKE_CLAUDE_REPO/pre-untracked.txt 的内容改成 v2：
#     不 add、不 commit、不新建文件。用于 B4b——文件本来就是未跟踪 ??，
#     改内容后 status --porcelain 状态行一字不变，专测指纹的内容盲区。
#     （commit 模式会 add -A，把脏文件一起提交成 HEAD 变化，就没法
#     证明「状态行不变」这个盲区了。）
# FAKE_CLAUDE_REPO 必须已是原生 Windows 形态（C:/...），见文件头路径陷阱说明
set -u
echo "ARGS: $*" >> "${FAKE_CLAUDE_CALLS:?FAKE_CLAUDE_CALLS 未设置}"
case "${FAKE_CLAUDE_MODE:-none}" in
  commit)
    echo "fake worker output $(date +%s%N)" > "${FAKE_CLAUDE_REPO:?}/worker-output.txt"
    git -C "${FAKE_CLAUDE_REPO:?}" add -A
    git -C "${FAKE_CLAUDE_REPO:?}" -c user.name=fake -c user.email=fake@t commit -m "fake worker output" >/dev/null 2>&1
    exit 0 ;;
  dirty)
    echo v2 > "${FAKE_CLAUDE_REPO:?}/pre-untracked.txt"
    exit 0 ;;
  dirty_tracked)
    # 只改**已跟踪**文件、不 add 不 commit：模拟 codex 在 worktree 卡里被沙箱挡住
    # 提交、只交回脏工作区的形态（B14 代提交）。必须在已跟踪文件上动手，否则
    # HEAD 不动 + 状态行变化也说不清是"漏提交"还是"新建文件"。
    echo "worker-edit-$(date +%s%N)" >> "${FAKE_CLAUDE_REPO:?}/base.txt"
    exit 0 ;;
  fail7) exit 7 ;;
  *)     exit 0 ;;
esac
FAKEEOF
chmod +x "$FAKE_CLAUDE"

# ── 假 codex（cx- 车道执行器替身）：记录参数 + 把 stdin 落盘；commit 模式写文件并提交 ──
# 断言点：codex 车道必须走 `exec -s <sandbox> -C <dir> -`，且任务卡经 **stdin** 传入
# （不是内联参数）；claude 车道那边不能被误调。
FAKE_CODEX="$TMP/fake-codex.sh"
CODEX_CALL_LOG="$TMP/fake-codex.calls"
CODEX_STDIN_LOG="$TMP/fake-codex.stdin"
cat > "$FAKE_CODEX" <<'FAKEEOF'
#!/usr/bin/env bash
# 假 codex：$* 记到 $FAKE_CODEX_CALLS，stdin 全文记到 $FAKE_CODEX_STDIN
set -u
echo "ARGS: $*" >> "${FAKE_CODEX_CALLS:?FAKE_CODEX_CALLS 未设置}"
cat > "${FAKE_CODEX_STDIN:?FAKE_CODEX_STDIN 未设置}"
case "${FAKE_CODEX_MODE:-none}" in
  commit)
    echo "fake codex output $(date +%s%N)" > "${FAKE_CLAUDE_REPO:?}/codex-output.txt"
    git -C "${FAKE_CLAUDE_REPO:?}" add -A
    git -C "${FAKE_CLAUDE_REPO:?}" -c user.name=fake -c user.email=fake@t commit -m "fake codex output" >/dev/null 2>&1
    exit 0 ;;
  fail7) exit 7 ;;
  *)     exit 0 ;;
esac
FAKEEOF
chmod +x "$FAKE_CODEX"

# ── 前置环境：一次性看板 + 一次性 git 仓库 ──
setup_env() {
  hermes kanban boards create "$TEST_BOARD" >/dev/null 2>&1 || true
  rm -rf "$TMP/repo"; mkdir -p "$TMP/repo"
  # 传给原生 git 的路径先过 native_of（见文件头路径陷阱）
  REPO_NATIVE="$(native_of "$TMP/repo")"
  git -C "$REPO_NATIVE" init -q
  git -C "$REPO_NATIVE" config user.name test
  git -C "$REPO_NATIVE" config user.email test@t
  echo base > "$TMP/repo/base.txt"
  git -C "$REPO_NATIVE" add -A
  git -C "$REPO_NATIVE" commit -qm base
  export FAKE_CLAUDE_CALLS="$CALL_LOG"
  export FAKE_CLAUDE_REPO="$REPO_NATIVE"
  : > "$CALL_LOG"
}

cleanup_env() {
  # 归档并删除测试板（board rm 是归档式删除，不污染任何正式板）
  hermes kanban boards rm "$TEST_BOARD" >/dev/null 2>&1 || true
  # TMP 是 mktemp -d 建的本轮私有目录，整棵删；再顺手清掉旧版固定路径残留
  rm -rf "$TMP"
  rm -rf "$ROOT/.test-tmp/guards"
  rmdir "$ROOT/.test-tmp" 2>/dev/null || true
}
trap cleanup_env EXIT

# 建卡：<标题>；stdout = 卡号
# 卡号抽取必须用正则：hermes 会往 stdout 夹带 "source update ..." 提示行，
# 旧的 awk '{print $2}' 会把噪音首行的第 2 列当成卡号（实测 2026-12-03）。
new_card() {
  hermes kanban --board "$TEST_BOARD" create "$1" 2>/dev/null \
    | grep -oE 't_[0-9a-f]{8}' | head -1
}

# 一次 show 拿全量输出，复用给状态与评论断言（耗时优化：show 单次约 2-4 秒）
card_show() {
  hermes kanban --board "$TEST_BOARD" show "$1" 2>/dev/null
}

echo "══ 派单器守卫测试（板：$TEST_BOARD）══"
setup_env

# ── B0：静态：TASK.md 写入不得用未加引号的 heredoc（反引号会被当命令替换执行）──
# 实测 2026-12-03：<<EOF 把「`hermes`」「`A && B`」里的反引号当命令跑，每次派单都
# 次生 hermes TUI 崩溃 traceback + "A: command not found"，卡正文带反引号即命令注入。
echo "── B0 静态：TASK.md 写法（无未加引号 heredoc / 有 printf 传值）──"
if grep -qE '^[[:space:]]*cat[[:space:]]*>[[:space:]]*"\$task_md"[[:space:]]*<<[[:space:]]*EOF' scripts/dispatch-lane.sh; then
  bad "B0 TASK.md 仍用未加引号 heredoc（<<EOF）"
else
  ok "B0 TASK.md 未再用未加引号 heredoc"
fi
if grep -q "## 执行约束" scripts/dispatch-lane.sh && grep -q "printf '# 任务" scripts/dispatch-lane.sh; then
  ok "B0 TASK.md 由 printf 传值 + 引号 heredoc 拼装"
else
  bad "B0 TASK.md 拼装方式异常（找不到 printf 头或执行约束段）"
fi

# ── B1：卡已是 running → 退出码 3，假执行器未被调用 ──
echo "── B1 卡已是 running：拒绝双写 ──"
B1=$(new_card "B1 双写守卫")
hermes kanban --board "$TEST_BOARD" claim "$B1" --ttl 7200 >/dev/null 2>&1
: > "$CALL_LOG"
OUT=$(FAKE_CLAUDE_MODE=none CLAUDE_BIN="$FAKE_CLAUDE" WF_BOARD="$TEST_BOARD" WF_REPO="$REPO_NATIVE" WF_PYTHON="$PY" WF_HERMES="$HERMES_BIN" \
  bash scripts/dispatch-lane.sh "$B1" backend-developer "B1 任务" "$REPO_NATIVE" "$TEST_BOARD" 2>&1)
RC=$?
B1_SHOW=$(card_show "$B1")
if [[ "$RC" -eq 3 ]]; then ok "B1 退出码 3（实际 $RC）"; else bad "B1 退出码期望 3，实际 $RC；输出：$OUT"; fi
if [[ ! -s "$CALL_LOG" ]]; then ok "B1 假执行器未被调用（调用记录为空）"; else bad "B1 假执行器被调用了！记录：$(cat "$CALL_LOG")"; fi
if echo "$B1_SHOW" | grep -q "^  status:[[:space:]]*running"; then ok "B1 卡保持 running（不被误收尾）"; else bad "B1 卡状态异常：$(echo "$B1_SHOW" | head -3)"; fi

# ── B2：claim 后非 running（父卡未完成的子卡）→ 退出码 3 ──
echo "── B2 父卡未完成子卡 claim 不动：退出 3 ──"
BP=$(new_card "B2 父卡")
B2=$(hermes kanban --board "$TEST_BOARD" create "B2 子卡" --parent "$BP" 2>/dev/null | awk '/^Created /{print $2}')
OUT=$(FAKE_CLAUDE_MODE=none CLAUDE_BIN="$FAKE_CLAUDE" WF_BOARD="$TEST_BOARD" WF_REPO="$REPO_NATIVE" WF_PYTHON="$PY" WF_HERMES="$HERMES_BIN" \
  bash scripts/dispatch-lane.sh "$B2" backend-developer "B2 任务" "$REPO_NATIVE" "$TEST_BOARD" 2>&1)
RC=$?
B2_SHOW=$(card_show "$B2")
if [[ "$RC" -eq 3 ]]; then ok "B2 退出码 3（实际 $RC）"; else bad "B2 退出码期望 3，实际 $RC；输出：$OUT"; fi
if echo "$B2_SHOW" | grep -q "^  status:[[:space:]]*todo"; then ok "B2 子卡保持 todo（claim 未生效不被硬派）"; else bad "B2 子卡状态异常：$(echo "$B2_SHOW" | head -3)"; fi

# ── B3：工人真产出（假执行器 commit）→ 0，卡 done，摘要含 produced ──
echo "── B3 工人产出：complete done ──"
B3=$(new_card "B3 真产出")
OUT=$(FAKE_CLAUDE_MODE=commit CLAUDE_BIN="$FAKE_CLAUDE" WF_BOARD="$TEST_BOARD" WF_REPO="$REPO_NATIVE" WF_PYTHON="$PY" WF_HERMES="$HERMES_BIN" \
  bash scripts/dispatch-lane.sh "$B3" backend-developer "B3 任务" "$REPO_NATIVE" "$TEST_BOARD" 2>&1)
RC=$?
B3_SHOW=$(card_show "$B3")
if [[ "$RC" -eq 0 ]]; then ok "B3 退出码 0"; else bad "B3 退出码期望 0，实际 $RC；输出：$OUT"; fi
if echo "$B3_SHOW" | grep -q "^  status:[[:space:]]*done"; then ok "B3 卡 done"; else bad "B3 卡状态异常：$(echo "$B3_SHOW" | head -3)"; fi
if echo "$B3_SHOW" | grep -q "produced"; then ok "B3 摘要/评论含 produced"; else bad "B3 摘要缺 produced：$(echo "$B3_SHOW" | head -8)"; fi

# ── B4：工人零产出 → 1，卡 blocked，评论含两次快照对比 ──
echo "── B4 零产出假 done：block + 快照对比 ──"
B4=$(new_card "B4 零产出")
OUT=$(FAKE_CLAUDE_MODE=none CLAUDE_BIN="$FAKE_CLAUDE" WF_BOARD="$TEST_BOARD" WF_REPO="$REPO_NATIVE" WF_PYTHON="$PY" WF_HERMES="$HERMES_BIN" \
  bash scripts/dispatch-lane.sh "$B4" backend-developer "B4 任务" "$REPO_NATIVE" "$TEST_BOARD" 2>&1)
RC=$?
B4_SHOW=$(card_show "$B4")
if [[ "$RC" -eq 1 ]]; then ok "B4 退出码 1（实际 $RC）"; else bad "B4 退出码期望 1，实际 $RC；输出：$OUT"; fi
if echo "$B4_SHOW" | grep -q "^  status:[[:space:]]*blocked"; then ok "B4 卡 blocked"; else bad "B4 卡状态异常：$(echo "$B4_SHOW" | head -3)"; fi
# 两次快照对比：评论里应出现"派单前快照"与"收尾时快照"两行（各含 HEAD\t指纹）
if echo "$B4_SHOW" | grep -q "派单前快照" && echo "$B4_SHOW" | grep -q "收尾时快照"; then
  ok "B4 评论含两次快照对比"
else
  bad "B4 评论缺快照对比：$(echo "$B4_SHOW" | grep -A3 Comments || echo '(无评论段)')"
fi
if echo "$B4_SHOW" | grep -q "疑似假 done"; then ok "B4 评论含假 done 警示"; else bad "B4 评论缺假 done 警示"; fi

# ── B4b：未跟踪文件被改内容（状态行不变）→ 指纹须含内容 blob hash ──
# 真机事故（T-GZWHEADER-DEV-1-R2 返修卡）：工人只改了本来就 ?? 的文件的内容，
# status --porcelain 状态行一字不变 ⇒ 旧指纹（纯状态行 md5）不变 ⇒ 判 EMPTY
# ⇒ 真干活的卡被 block。本分支派单前先造脏文件 pre-untracked.txt（不 add），
# 假执行器 dirty 模式只改它的内容 v1→v2；修好的指纹必须检出这次产出。
echo "── B4b 未跟踪文件改内容（状态行不变）：指纹内容盲区 ──"
echo v1 > "$TMP/repo/pre-untracked.txt"
: > "$CALL_LOG"
B4b=$(new_card "B4b 脏文件内容盲区")
OUT=$(FAKE_CLAUDE_MODE=dirty CLAUDE_BIN="$FAKE_CLAUDE" WF_BOARD="$TEST_BOARD" WF_REPO="$REPO_NATIVE" WF_PYTHON="$PY" WF_HERMES="$HERMES_BIN" \
  bash scripts/dispatch-lane.sh "$B4b" backend-developer "B4b 任务" "$REPO_NATIVE" "$TEST_BOARD" 2>&1)
RC=$?
B4b_SHOW=$(card_show "$B4b")
if [[ "$RC" -eq 0 ]]; then ok "B4b 退出码 0（实际 $RC）"; else bad "B4b 退出码期望 0，实际 $RC；输出：$OUT"; fi
if echo "$B4b_SHOW" | grep -q "^  status:[[:space:]]*done"; then ok "B4b 卡 done"; else bad "B4b 卡状态异常：$(echo "$B4b_SHOW" | head -3)"; fi
if echo "$B4b_SHOW" | grep -q "produced"; then ok "B4b 摘要/评论含 produced"; else bad "B4b 摘要缺 produced（指纹未检出内容变化）：$(echo "$B4b_SHOW" | head -8)"; fi
# 清场：脏文件删掉（未跟踪文件直接 rm 不留状态行），不影响后续分支的仓库基线
rm -f "$TMP/repo/pre-untracked.txt"

# ── B5：验证型卡零产出（标题含 [只读]）→ 0，卡 done ──
# T-KIT-P12 书写契约：card_check.py 的验证型判定只匹配卡标题，正文关键词不参与；
# 标题关键词须取自 DEFAULT_VERIFY_KEYWORDS（验收,巡检,复核,盘点,闭环,演练,审计,只读,排查,对照实验）。
echo "── B5 验证型卡（标题 [只读]）零产出：skip 收尾 done ──"
B5=$(new_card "B5 只读巡检卡[只读]（验证型零产出放行）")
OUT=$(FAKE_CLAUDE_MODE=none CLAUDE_BIN="$FAKE_CLAUDE" WF_BOARD="$TEST_BOARD" WF_REPO="$REPO_NATIVE" WF_PYTHON="$PY" WF_HERMES="$HERMES_BIN" \
  bash scripts/dispatch-lane.sh "$B5" backend-developer "B5 任务" "$REPO_NATIVE" "$TEST_BOARD" 2>&1)
RC=$?
B5_SHOW=$(card_show "$B5")
if [[ "$RC" -eq 0 ]]; then ok "B5 退出码 0"; else bad "B5 退出码期望 0，实际 $RC；输出：$OUT"; fi
if echo "$B5_SHOW" | grep -q "^  status:[[:space:]]*done"; then ok "B5 卡 done（验证型 skip 放行）"; else bad "B5 卡状态异常：$(echo "$B5_SHOW" | head -3)"; fi

# ── B6：工人 exit=7 → 卡 blocked，脚本退出码 7 ──
echo "── B6 worker 崩溃：透传退出码 + block ──"
B6=$(new_card "B6 worker 失败")
OUT=$(FAKE_CLAUDE_MODE=fail7 CLAUDE_BIN="$FAKE_CLAUDE" WF_BOARD="$TEST_BOARD" WF_REPO="$REPO_NATIVE" WF_PYTHON="$PY" WF_HERMES="$HERMES_BIN" \
  bash scripts/dispatch-lane.sh "$B6" backend-developer "B6 任务" "$REPO_NATIVE" "$TEST_BOARD" 2>&1)
RC=$?
B6_SHOW=$(card_show "$B6")
if [[ "$RC" -eq 7 ]]; then ok "B6 退出码 7 透传（实际 $RC）"; else bad "B6 退出码期望 7，实际 $RC；输出：$OUT"; fi
if echo "$B6_SHOW" | grep -q "^  status:[[:space:]]*blocked"; then ok "B6 卡 blocked"; else bad "B6 卡状态异常：$(echo "$B6_SHOW" | head -3)"; fi
if echo "$B6_SHOW" | grep -q "失败 exit=7"; then ok "B6 block 原因含 exit=7"; else bad "B6 block 原因缺 exit=7"; fi

# ── T-KIT-P6：角色真加载 + 权限模式（B7–B10）──
# 与宿主机 ~/.claude/agents 状态无关：一律显式 WF_CLAUDE_AGENTS_DIR 指向
# 自建临时目录。假执行器把收到的参数照抄进调用记录，直接断言参数文本。
if [[ -z "$PY" ]]; then
  echo "── B7-B10 跳过：找不到 python（native_of 需要）──"
else
echo "── B7 角色存在：--agent + --permission-mode acceptEdits ──"
AGENTS_DIR="$TMP/agents"; mkdir -p "$AGENTS_DIR"
echo "placeholder" > "$AGENTS_DIR/cc-fake-role.md"
B7=$(new_card "B7 角色真加载")
: > "$CALL_LOG"
OUT=$(FAKE_CLAUDE_MODE=commit CLAUDE_BIN="$FAKE_CLAUDE" WF_BOARD="$TEST_BOARD" WF_REPO="$REPO_NATIVE" WF_PYTHON="$PY" WF_HERMES="$HERMES_BIN" \
  WF_CLAUDE_AGENTS_DIR="$AGENTS_DIR" \
  bash scripts/dispatch-lane.sh "$B7" fake-role "B7 任务" "$REPO_NATIVE" "$TEST_BOARD" 2>&1)
RC=$?
if grep -q -- "--agent cc-fake-role" "$CALL_LOG"; then ok "B7 参数含 --agent cc-fake-role"; else bad "B7 参数缺 --agent cc-fake-role：$(cat "$CALL_LOG")"; fi
if grep -q -- "--permission-mode acceptEdits" "$CALL_LOG"; then ok "B7 参数含 --permission-mode acceptEdits"; else bad "B7 参数缺 --permission-mode acceptEdits"; fi
if grep -q "角色加载：--agent cc-fake-role" <<<"$OUT"; then ok "B7 日志提示 --agent cc-fake-role"; else bad "B7 日志缺 --agent 提示：$OUT"; fi
if [[ "$RC" -eq 0 ]]; then ok "B7 退出码 0（真产出正常收尾）"; else bad "B7 退出码期望 0，实际 $RC；输出：$OUT"; fi

echo "── B8 角色文件不存在：不传 --agent，留痕，卡仍收尾 ──"
AGENTS_EMPTY="$TMP/agents-empty"; mkdir -p "$AGENTS_EMPTY"
B8=$(new_card "B8 角色缺失")
: > "$CALL_LOG"
OUT=$(FAKE_CLAUDE_MODE=commit CLAUDE_BIN="$FAKE_CLAUDE" WF_BOARD="$TEST_BOARD" WF_REPO="$REPO_NATIVE" WF_PYTHON="$PY" WF_HERMES="$HERMES_BIN" \
  WF_CLAUDE_AGENTS_DIR="$AGENTS_EMPTY" \
  bash scripts/dispatch-lane.sh "$B8" backend-developer "B8 任务" "$REPO_NATIVE" "$TEST_BOARD" 2>&1)
RC=$?
if grep -- "--agent" "$CALL_LOG" >/dev/null 2>&1; then bad "B8 不应传 --agent：$(cat "$CALL_LOG")"; else ok "B8 不传 --agent"; fi
if grep -q "角色加载：跳过" <<<"$OUT"; then ok "B8 日志含「角色加载：跳过」"; else bad "B8 日志缺跳过说明：$OUT"; fi
B8_SHOW=$(card_show "$B8")
if [[ "$RC" -eq 0 ]] && echo "$B8_SHOW" | grep -q "^  status:[[:space:]]*done"; then
  ok "B8 卡正常 done（不因缺角色 block）"
else
  bad "B8 卡收尾异常：rc=$RC，状态 $(echo "$B8_SHOW" | grep '^  status:' || echo '?')"
fi

echo "── B9 ENABLE=0：角色文件在也不传 --agent ──"
B9=$(new_card "B9 强制关闭")
: > "$CALL_LOG"
OUT=$(FAKE_CLAUDE_MODE=commit CLAUDE_BIN="$FAKE_CLAUDE" WF_BOARD="$TEST_BOARD" WF_REPO="$REPO_NATIVE" WF_PYTHON="$PY" WF_HERMES="$HERMES_BIN" \
  WF_CLAUDE_AGENTS_DIR="$AGENTS_DIR" WF_CLAUDE_AGENT_ENABLE=0 \
  bash scripts/dispatch-lane.sh "$B9" fake-role "B9 任务" "$REPO_NATIVE" "$TEST_BOARD" 2>&1)
RC=$?
if grep -- "--agent" "$CALL_LOG" >/dev/null 2>&1; then bad "B9 不应传 --agent：$(cat "$CALL_LOG")"; else ok "B9 不传 --agent"; fi
if grep -q "角色加载：关闭（WF_CLAUDE_AGENT_ENABLE=0）" <<<"$OUT"; then ok "B9 日志含关闭说明"; else bad "B9 日志缺关闭说明：$OUT"; fi
if [[ "$RC" -eq 0 ]]; then ok "B9 退出码 0"; else bad "B9 退出码期望 0，实际 $RC；输出：$OUT"; fi

echo "── B10 PERMISSION_MODE=off：不传 --permission-mode ──"
B10=$(new_card "B10 权限模式关闭")
: > "$CALL_LOG"
OUT=$(FAKE_CLAUDE_MODE=commit CLAUDE_BIN="$FAKE_CLAUDE" WF_BOARD="$TEST_BOARD" WF_REPO="$REPO_NATIVE" WF_PYTHON="$PY" WF_HERMES="$HERMES_BIN" \
  WF_CLAUDE_AGENTS_DIR="$AGENTS_DIR" WF_CLAUDE_PERMISSION_MODE=off \
  bash scripts/dispatch-lane.sh "$B10" fake-role "B10 任务" "$REPO_NATIVE" "$TEST_BOARD" 2>&1)
RC=$?
if grep -- "--permission-mode" "$CALL_LOG" >/dev/null 2>&1; then bad "B10 不应传 --permission-mode：$(cat "$CALL_LOG")"; else ok "B10 不传 --permission-mode"; fi
if [[ "$RC" -eq 0 ]]; then ok "B10 退出码 0"; else bad "B10 退出码期望 0，实际 $RC；输出：$OUT"; fi

echo "── B11 cx-* 直接派单已废止：claim 前 exit 2，卡保持 ready ──"
# v5.0-P20 Claude 单车道：cx-* 不再是合法路由。拒绝必须发生在 unblock/claim
# 之前——卡状态一字不动（仍 ready），两个执行器都没被调。CODEX_BIN 仍注入假
# 替身：万一未来有人把 codex 分支加回来，这条断言立刻抓到。
B11=$(new_card "B11 cx 废止路由卡")
: > "$CALL_LOG"; : > "$CODEX_CALL_LOG"; : > "$CODEX_STDIN_LOG"
OUT=$(FAKE_CLAUDE_MODE=none FAKE_CODEX_CALLS="$CODEX_CALL_LOG" FAKE_CODEX_STDIN="$CODEX_STDIN_LOG" \
  FAKE_CLAUDE_CALLS="$CALL_LOG" FAKE_CLAUDE_REPO="$REPO_NATIVE" \
  CODEX_BIN="$FAKE_CODEX" CLAUDE_BIN="$FAKE_CLAUDE" \
  WF_BOARD="$TEST_BOARD" WF_REPO="$REPO_NATIVE" WF_PYTHON="$PY" WF_HERMES="$HERMES_BIN" \
  bash scripts/dispatch-lane.sh "$B11" cx-frontend "B11 前端任务" "$REPO_NATIVE" "$TEST_BOARD" 2>&1)
RC=$?
B11_SHOW=$(card_show "$B11")
if [[ "$RC" -eq 2 ]]; then ok "B11 退出码 2（实际 $RC）"; else bad "B11 退出码期望 2，实际 $RC；输出：$OUT"; fi
if echo "$OUT" | grep -q "已废止"; then ok "B11 日志明确 cx 已废止"; else bad "B11 日志缺废止说明：$OUT"; fi
if [[ ! -s "$CALL_LOG" ]]; then ok "B11 claude 未被调用"; else bad "B11 claude 被调用了：$(cat "$CALL_LOG")"; fi
if [[ ! -s "$CODEX_CALL_LOG" ]]; then ok "B11 codex 未被调用（执行器整体废止）"; else bad "B11 codex 被调用了：$(cat "$CODEX_CALL_LOG")"; fi
if echo "$B11_SHOW" | grep -q "^  status:[[:space:]]*ready"; then ok "B11 卡保持 ready（unblock/claim 之前拒绝）"; else bad "B11 卡状态不是 ready：$(echo "$B11_SHOW" | head -3)"; fi
fi

# ── B12/B13：审计卡零改动放行（D6=B）──
# 只读/核对型卡天生零改动，守卫⑥拿「HEAD/工作区有没有变」当唯一产出信号，
# 必然判 EMPTY → block → 两次熔断（实测 t_cb5116ee 就是这样死的，而它的三条
# 验收其实早已在 origin/master 满足）。放行必须**显式声明**：标题带 [audit]
# 或 AUDIT_CARD=1；普通卡仍走 B4（零产出 → 1/blocked），不许整体放宽。
echo "── B12 审计卡标题标记 [audit]：零改动放行 done ──"
B12=$(new_card "B12 审计卡[audit]（核对口径，零改动放行）")
OUT=$(FAKE_CLAUDE_MODE=none CLAUDE_BIN="$FAKE_CLAUDE" WF_BOARD="$TEST_BOARD" WF_REPO="$REPO_NATIVE" WF_PYTHON="$PY" WF_HERMES="$HERMES_BIN" \
  bash scripts/dispatch-lane.sh "$B12" backend-developer "B12 审计任务" "$REPO_NATIVE" "$TEST_BOARD" 2>&1)
RC=$?
B12_SHOW=$(card_show "$B12")
if [[ "$RC" -eq 0 ]]; then ok "B12 退出码 0（零改动被放行）"; else bad "B12 退出码期望 0，实际 $RC；输出：$OUT"; fi
if echo "$B12_SHOW" | grep -q "^  status:[[:space:]]*done"; then ok "B12 卡 done"; else bad "B12 卡状态异常：$(echo "$B12_SHOW" | head -3)"; fi
if echo "$B12_SHOW" | grep -q "audit"; then ok "B12 摘要留痕含 audit"; else bad "B12 摘要缺 audit 留痕：$(echo "$B12_SHOW" | head -8)"; fi
if grep -q "审计卡模式" <<<"$OUT"; then ok "B12 日志含审计卡模式"; else bad "B12 日志缺审计卡模式：$OUT"; fi

echo "── B13 AUDIT_CARD=1（标题无标记）：同样放行 ──"
B13=$(new_card "B13 手工声明审计卡")
OUT=$(AUDIT_CARD=1 FAKE_CLAUDE_MODE=none CLAUDE_BIN="$FAKE_CLAUDE" WF_BOARD="$TEST_BOARD" WF_REPO="$REPO_NATIVE" WF_PYTHON="$PY" WF_HERMES="$HERMES_BIN" \
  bash scripts/dispatch-lane.sh "$B13" backend-developer "B13 审计任务" "$REPO_NATIVE" "$TEST_BOARD" 2>&1)
RC=$?
B13_SHOW=$(card_show "$B13")
if [[ "$RC" -eq 0 ]]; then ok "B13 退出码 0（AUDIT_CARD=1 放行）"; else bad "B13 退出码期望 0，实际 $RC；输出：$OUT"; fi
if echo "$B13_SHOW" | grep -q "^  status:[[:space:]]*done"; then ok "B13 卡 done"; else bad "B13 卡状态异常：$(echo "$B13_SHOW" | head -3)"; fi
if grep -q "审计卡模式" <<<"$OUT"; then ok "B13 日志含审计卡模式（TASK.md 已带只读约束）"; else bad "B13 日志缺审计卡模式：$OUT"; fi

echo ""
echo "── B14 守卫⑥对未提交产出：worker 只改文件不提交 → 仍 produced，无代提交 ──"
# v5.0-P20 删除代提交（守卫⑤b）：其存在理由是 codex 沙箱写不进 worktree 的
# gitdir，单车道下理由消失，产出闭环交还 worker（DISPATCH_PROMPT 要求提交）。
# 守卫⑥语义必须不变：已跟踪文件被改 → 工作区指纹变化 → produced，卡 done；
# 同时断言派单器不再代为提交（HEAD 不前进、日志无代提交痕迹）。
B14=$(new_card "B14 未提交产出放行")
B14_HEAD_BEFORE="$(git -C "$REPO_NATIVE" rev-parse HEAD)"
OUT=$(FAKE_CLAUDE_MODE=dirty_tracked CLAUDE_BIN="$FAKE_CLAUDE" WF_BOARD="$TEST_BOARD" WF_REPO="$REPO_NATIVE" WF_PYTHON="$PY" WF_HERMES="$HERMES_BIN" \
  bash scripts/dispatch-lane.sh "$B14" backend-developer "B14 未提交产出任务" "$REPO_NATIVE" "$TEST_BOARD" 2>&1)
RC=$?
B14_HEAD_AFTER="$(git -C "$REPO_NATIVE" rev-parse HEAD)"
B14_SHOW=$(card_show "$B14")
if [[ "$RC" -eq 0 ]]; then ok "B14 退出码 0"; else bad "B14 退出码期望 0，实际 $RC；输出：$OUT"; fi
if echo "$B14_SHOW" | grep -q "^  status:[[:space:]]*done"; then ok "B14 卡 done"; else bad "B14 卡状态异常"; fi
if echo "$B14_SHOW" | grep -q "produced"; then ok "B14 摘要含 produced（工作区指纹变化仍算产出）"; else bad "B14 摘要缺 produced：$(echo "$B14_SHOW" | head -8)"; fi
if [[ "$B14_HEAD_BEFORE" == "$B14_HEAD_AFTER" ]]; then ok "B14 HEAD 未前进（派单器不再代提交）"; else bad "B14 HEAD 前进了，代提交仍在发生"; fi
if grep -q "代提交" <<<"$OUT"; then bad "B14 日志仍有代提交痕迹：$(tail -5 <<<"$OUT")"; else ok "B14 日志无代提交痕迹"; fi

echo ""
echo "── B15 静态：单车道无 Codex 残留；TASK.md 无前端禁改 ──"
# v5.0-P20：Codex 专属分支/配置/沙箱约束/代提交整体删除；TASK.md 只保留
# "全代码域"边界（files_scope 控制文件），不再按前后端禁改。
if grep -qF "执行环境（codex 车道" scripts/dispatch-lane.sh; then bad "B15 仍有 codex 车道执行环境段"; else ok "B15 codex 执行环境段已删除"; fi
if grep -qE 'CODEX_BIN|WF_CODEX_SANDBOX|sandbox_workspace_write' scripts/dispatch-lane.sh; then bad "B15 仍有 codex 配置/沙箱残留"; else ok "B15 codex 配置与沙箱参数已删除"; fi
if grep -qF "maybe_commit_worker_output" scripts/dispatch-lane.sh; then bad "B15 仍有代提交逻辑"; else ok "B15 worktree 代提交逻辑已删除"; fi
if grep -qF "*.Designer.cs" scripts/dispatch-lane.sh; then bad "B15 TASK.md 仍有前端禁改域"; else ok "B15 TASK.md 无前端禁改（只留全代码域边界）"; fi
if grep -qF "cx- 前端车道" scripts/dispatch-lane.sh; then bad "B15 仍引用 cx- 前端车道"; else ok "B15 无 cx- 前端车道引用"; fi
if grep -qF "全代码域" scripts/dispatch-lane.sh; then ok "B15 TASK.md 保留全代码域边界"; else bad "B15 缺全代码域边界"; fi

# ── T-KIT-OBS-DEV-1（B16–B18）：lane 结构化结果落盘 + 中断回收 + watchdog 只读信号 ──
# B16：正常产出路径（B3 已跑过同款派单）会在 <repo>/.hermes/logs/ 留下
#      lane-<task_id>-<时间戳>.json，内容含 is_error 等结构化字段。
#      为什么现在才断言：JSON 文件带时间戳，B3 的卡号已知，按卡号通配查找。
echo "── B16 lane JSON 落盘（B3 卡）：落盘机制生效 ──"
# 注意：B3 的假执行器不吐 JSON（stdout 为空），落盘的是零产出占位文件——
# 这也是设计行为（任务要求：崩溃/零产出分支同样留下该 JSON 文件）。
# 真实 claude 输出的 is_error/result 字段解析已由 parse_lane_json 单测覆盖
# （见任务收尾报告），这里断言"派单路径确实落了文件"。
B16_JSON=$(ls "$TMP/repo/.hermes/logs/"lane-"$B3"-*.json 2>/dev/null | head -1)
if [[ -n "$B16_JSON" && -f "$B16_JSON" ]]; then
  ok "B16 lane JSON 已落盘（零产出占位亦为设计行为）：$(basename "$B16_JSON")"
else
  bad "B16 找不到 B3 的 lane JSON（$TMP/repo/.hermes/logs/lane-$B3-*.json）"
fi

# B17：pid 文件生命周期——正常收尾（B3 done / B6 exit=7 blocked）后必须删除；
# 文件残留会让 watchdog 对已收尾的卡误报 LANE_PID_DEAD。
echo "── B17 pid 文件正常收尾后删除 ──"
if ls "$TMP/repo/.hermes/logs/"lane-"$B3".pid >/dev/null 2>&1; then
  bad "B17 B3 正常 done 后 pid 文件仍残留"
else
  ok "B17 B3 正常 done 后 pid 文件已删除"
fi
if ls "$TMP/repo/.hermes/logs/"lane-"$B6".pid >/dev/null 2>&1; then
  bad "B17 B6 失败收尾后 pid 文件仍残留"
else
  ok "B17 B6 失败收尾后 pid 文件已删除"
fi

# B18：静态——trap/pid/落盘/watchdog 信号四要素在源码里齐备。
# 为什么用静态断言兜底：中断回收路径（kill 正在派单的脚本）难以在套件里
# 无竞态地真实模拟（要精确掐在 claim 后 worker 运行中），四要素齐全 +
# B17 生命周期验证已能挡住最常见的回归（trap 被误删/信号名拼错）。
echo "── B18 静态：落盘/解析/trap/pid 机制在源码齐备 ──"
if grep -q "trap 'lane_cleanup_on_interrupt EXIT' EXIT" scripts/dispatch-lane.sh \
   && grep -q "lane_cleanup_on_interrupt INT" scripts/dispatch-lane.sh \
   && grep -q "lane_cleanup_on_interrupt TERM" scripts/dispatch-lane.sh; then
  ok "B18 trap（EXIT/INT/TERM）齐备"
else
  bad "B18 trap 挂载缺失（中断回收会失效）"
fi
# 单引号：${task_id} 是 dispatch-lane.sh 里的字面量，不能让测试脚本的 bash 展开
if grep -q 'lane-${task_id}.pid' scripts/dispatch-lane.sh; then
  ok "B18 worker PID 文件登记存在"
else
  bad "B18 worker PID 文件登记缺失（watchdog LANE_PID_DEAD 失效）"
fi
if grep -q "parse_lane_json" scripts/dispatch-lane.sh \
   && grep -qF 'lane-${task_id}-$(date' scripts/dispatch-lane.sh; then
  ok "B18 JSON 落盘与解析调用存在"
else
  bad "B18 JSON 落盘/解析缺失"
fi
if grep -q "LANE_PID_DEAD" scripts/kanban-watchdog.py; then
  ok "B18 watchdog LANE_PID_DEAD 信号存在"
else
  bad "B18 watchdog LANE_PID_DEAD 信号缺失"
fi

echo ""
echo "═══ 结果：$PASS 通过 / $FAIL 失败 ═══"
[[ "$FAIL" -eq 0 ]] && exit 0 || exit 1
