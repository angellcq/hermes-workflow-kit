#!/usr/bin/env bash
# bootstrap-machine.sh 场景测试（T-KIT-P7）
# 用法：bash tests/test_bootstrap.sh
#
# ⚠ 绝对不许碰真实的 ~/.claude/agents、真实 $HERMES_HOME、真实 cron——
#   HERMES_HOME/项目目录全用临时目录伪造；hermes 用 PATH 注入的 FAKE 假命令。
# 10 条断言（T7 md5 反斜杠路径不误报；T8 技能备份落 skills/ 之外；
#   T9/T10 双车道角色模型）：
#   T1 默认（无 --apply）跑完：项目目录零写入（find|sort 前后一致）+ 输出含 OK/WARN/FAIL 计数行
#   T2 --apply：wf.env 生成，WF_BOARD=传入板名，三条路径均为 C:/ 形式（不含 /c/）
#   T3 --apply 二次运行：wf.env 内容不变（幂等），且存在 .wf.env.bak.* 备份
#   T4 --apply 时 wf.env 已有 WF_MAX_CONCURRENT=9：二次运行后仍是 9（不覆盖用户值）
#   T5 --board 与已有 wf.env 的 WF_BOARD 不一致：输出含 MISMATCH/板名不匹配 且返回非 0
#   T6 --with-cron 被 FAKE hermes 接住：断言参数含 every 5m / --no-agent / --script sentinel-<board>.sh
#   T9 无角色模型的非交互 --apply：rc=0，progress/review 双双报 MODEL_CONFIG_REQUIRED，
#      且绝不自动继承（wf.env 不出现任何非空 WF_HERMES_*_MODEL/PROVIDER 值）
#   T10 --apply --with-cron 带角色模型（隔离 HOME）：wf.env 落三键
#      WF_HERMES_PROGRESS_MODEL/PROVIDER + WF_HERMES_REVIEW_MODEL=disabled；
#      FAKE hermes 收到 progress cron create（--model model-a --provider provider-a
#      + monitor 包装壳）；review disabled → 无任何 review 车道的 cron/模型调用
# 输出契约：═══ 结果：<N> 通过 ═══（run_tests.sh 容错注册块按此解析）
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPT="$ROOT/scripts/bootstrap-machine.sh"
PASS=0; FAIL=0
ok()  { echo "  ✓ $1"; PASS=$((PASS + 1)); }
bad() { echo "  ✗ $1"; FAIL=$((FAIL + 1)); }

TMPD="$ROOT/.test-tmp/bootstrap"
rm -rf "$TMPD"; mkdir -p "$TMPD"
trap 'rm -rf "$TMPD"' EXIT
# 路径铁律：给脚本/原生程序的一律 C:/ 形式
TMP="$(cygpath -m "$TMPD" 2>/dev/null || echo "$TMPD")"

BOARD="kit-p7-test"
PROJ="$TMP/proj"                 # 伪造项目根
FAKE_HH="$TMP/hermes-home"       # 伪造 HERMES_HOME
mkdir -p "$FAKE_HH/scripts" "$FAKE_HH/logs" "$PROJ/.hermes/config" "$PROJ/.hermes/skills" \
         "$PROJ/.hermes/scripts" "$PROJ/.hermes/Hermes模板库" "$PROJ/.hermes/通用角色库"
cp "$ROOT/Hermes_制度层.md" "$PROJ/.hermes/Hermes制度层.md"

# FAKE hermes：把收到的参数写文件供断言（每次调用一行，参数空格拼接——
# 断言按子串 grep，"--script sentinel-*.sh" 必须同在一行才验得出 CLI 契约）；
# boards/cron list 返回空（逼出 create 分支）
mkdir -p "$TMP/fakebin"
cat > "$TMP/fakebin/hermes" <<'FAKE'
#!/usr/bin/env bash
printf '%s ' "$@" >> "$FAKE_ARGS_LOG"
echo >> "$FAKE_ARGS_LOG"
case "$1 $2" in
  "kanban boards") echo "boards: other-board" ;;
  "cron list")     echo "(no cron)" ;;
esac
exit 0
FAKE
chmod +x "$TMP/fakebin/hermes"
export FAKE_ARGS_LOG="$TMP/hermes-args.log"

# 隔离探测：CC_AGENTS_DIR 指到临时目录（bootstrap 的测试钩子，绝不碰真实 ~/.claude/agents）
export CC_AGENTS_DIR="$TMP/agents"
# PATH 注意：MSYS bash 的 command -v 只认 /c/... 形式的 PATH 条目（C:/ 形式查不到），
# 假 hermes 必须用 $TMPD（/c/... 本形式）拼进 PATH，否则真 venv hermes 抢跑、沙箱失守。
# HERMES_BIN：bootstrap 的测试钩子——PATH 注入接不住 $HERMES_EXE 绝对路径调用，必须显式接管
COMMON_ENV=(env "HERMES_HOME=$FAKE_HH" "CC_AGENTS_DIR=$CC_AGENTS_DIR" "HERMES_BIN=$TMP/fakebin/hermes" "PATH=$TMPD/fakebin:$PATH")

snapshot() { (cd "$PROJ" && find . | sort); }

echo "══ T1 默认（无 --apply）零写入 ══"
BEFORE=$(snapshot)
T1_OUT=$("${COMMON_ENV[@]}" bash "$SCRIPT" --project "$PROJ" --board "$BOARD" 2>&1)
T1_RC=$?
AFTER=$(snapshot)
if [[ "$BEFORE" == "$AFTER" ]]; then
  ok "项目目录零写入（find|sort 前后一致）"
else
  diff <(echo "$BEFORE") <(echo "$AFTER") | head -5
  bad "探测模式写了项目目录"
fi
if echo "$T1_OUT" | grep -qE '检查结果：OK=[0-9]+ WARN=[0-9]+ FAIL=[0-9]+'; then
  ok "输出含 OK/WARN/FAIL 计数行"
else
  bad "输出缺计数行（rc=$T1_RC）：$(echo "$T1_OUT" | tail -3)"
fi

echo "══ T2 --apply 生成 wf.env ══"
T2_OUT=$("${COMMON_ENV[@]}" bash "$SCRIPT" --project "$PROJ" --board "$BOARD" --apply 2>&1)
T2_RC=$?
WFE="$PROJ/.hermes/config/wf.env"
if [[ -f "$WFE" ]] && grep -q "^WF_BOARD=$BOARD$" "$WFE"; then
  ok "wf.env 已生成且 WF_BOARD=$BOARD"
else
  echo "$T2_OUT" | tail -5
  bad "wf.env 未生成或 WF_BOARD 不对（rc=$T2_RC）"
fi
# 三条路径（WF_REPO/WF_PYTHON/WF_BASH）必须是 C:/ 或 *_HOME 形式，禁止 /c/
BAD_PATHS=$(grep -E '^(WF_REPO|WF_PYTHON|WF_BASH)=' "$WFE" | grep -E '=(/c/)|=(/[a-z]/)' || true)
if [[ -z "$BAD_PATHS" ]]; then
  ok "三条路径均为 C:/ 形式（无 /c/ 泄漏）"
else
  bad "路径含 MSYS 形式：$BAD_PATHS"
fi

echo "══ T3 幂等 + 备份 ══"
C1="$(cat "$WFE")"
md5sum "$WFE" > /dev/null  # 触发读
T3_OUT=$("${COMMON_ENV[@]}" bash "$SCRIPT" --project "$PROJ" --board "$BOARD" --apply 2>&1)
C2="$(cat "$WFE")"
if [[ "$C1" == "$C2" ]]; then
  ok "二次 --apply wf.env 内容不变（幂等）"
else
  diff <(echo "$C1") <(echo "$C2") | head -10
  bad "二次 --apply 改了 wf.env 内容"
fi
BAK_N=$(find "$PROJ/.hermes/config" -name '.wf.env.bak.*' -type f | wc -l)
if [[ "$BAK_N" -ge 1 ]]; then
  ok "存在 .wf.env.bak.* 备份（$BAK_N 份）"
else
  bad "没有 .wf.env.bak.* 备份文件"
fi

echo "══ T4 用户已改值不被覆盖 ══"
printf 'WF_MAX_CONCURRENT=9\n' >> "$WFE"
T4_OUT=$("${COMMON_ENV[@]}" bash "$SCRIPT" --project "$PROJ" --board "$BOARD" --apply 2>&1)
V9=$(grep -E '^WF_MAX_CONCURRENT=' "$WFE" | tail -1 | cut -d= -f2)
if [[ "$V9" == "9" ]]; then
  ok "WF_MAX_CONCURRENT=9 保持不变（不覆盖用户值）"
else
  bad "用户值被覆盖：WF_MAX_CONCURRENT=$V9"
fi

echo "══ T5 板名不一致报错 ══"
T5_PROJ="$TMP/proj-mismatch"; mkdir -p "$T5_PROJ/.hermes/config"
printf 'WF_BOARD=other-board\n' > "$T5_PROJ/.hermes/config/wf.env"
T5_OUT=$("${COMMON_ENV[@]}" bash "$SCRIPT" --project "$T5_PROJ" --board "$BOARD" --apply 2>&1)
T5_RC=$?
if [[ "$T5_RC" -ne 0 ]] && echo "$T5_OUT" | grep -qE 'MISMATCH|板名不匹配'; then
  ok "MISMATCH 提示 + 非零退出"
else
  bad "rc=$T5_RC，输出：$(echo "$T5_OUT" | tail -3)"
fi

echo "══ T6 --with-cron 被 FAKE hermes 接住 ══"
: > "$FAKE_ARGS_LOG"
T6_OUT=$("${COMMON_ENV[@]}" bash "$SCRIPT" --project "$PROJ" --board "$BOARD" --apply --with-cron 2>&1)
T6_RC=$?
ARGS=$(cat "$FAKE_ARGS_LOG" 2>/dev/null || true)
if [[ "$T6_RC" -eq 0 ]] && echo "$ARGS" | grep -q "every 5m" \
   && echo "$ARGS" | grep -q -- "--no-agent" \
   && echo "$ARGS" | grep -q -- "--script sentinel-$BOARD.sh"; then
  ok "FAKE hermes 收到 create 参数（every 5m / --no-agent / --script sentinel-$BOARD.sh）"
else
  echo "$T6_OUT" | tail -5
  echo "--- FAKE hermes 收到的参数 ---"; echo "$ARGS" | head -20
  bad "cron create 参数不对或未被假 hermes 接住（rc=$T6_RC）"
fi
# 包装壳生成且落在 $HERMES_HOME/scripts/（--script 只认文件名的约束）
if [[ -f "$FAKE_HH/scripts/sentinel-$BOARD.sh" ]]; then
  ok "包装壳已生成：\$HERMES_HOME/scripts/sentinel-$BOARD.sh"
else
  bad "包装壳未生成在 \$HERMES_HOME/scripts/ 下"
fi

echo "══ T7 反斜杠 HERMES_HOME 下 watchdog md5 不误报 ══"
# 真机踩过：md5sum 是原生程序，反斜杠路径会让 MSYS 给整行加前缀 \ 并转义，
# 于是 cut -d' ' -f1 拿到 "\<hash>" 恒不等于 hash → 同字节也报"旧版"。
# 这里把同字节的 watchdog 放进反斜杠形态的 HERMES_HOME，必须判一致。
cp "$ROOT/scripts/kanban-watchdog.py" "$FAKE_HH/scripts/kanban-watchdog.py"
BACK_HH="$(printf '%s' "$FAKE_HH" | sed 's#/#\\#g')"
T7_OUT=$(env "HERMES_HOME=$BACK_HH" "CC_AGENTS_DIR=$CC_AGENTS_DIR" \
             "HERMES_BIN=$TMP/fakebin/hermes" "PATH=$TMPD/fakebin:$PATH" \
             bash "$SCRIPT" --project "$PROJ" --board "$BOARD" 2>&1)
if echo "$T7_OUT" | grep -q '与仓库副本 md5 一致' && ! echo "$T7_OUT" | grep -q 'md5 不一致'; then
  ok "反斜杠路径判一致（$BACK_HH）"
else
  bad "反斜杠路径误判：$(echo "$T7_OUT" | grep -i watchdog | head -2)"
fi

echo "══ T8 旧技能副本备份落到 skills/ 之外 ══"
# 真机踩过：备份成 skills/devops/kanban-executor.bak.<ts> 会被技能发现当成一个新技能
# （与正本同名歧义、索引翻倍）。备份必须落到 $HERMES_HOME/.skill-backups/。
mkdir -p "$FAKE_HH/skills/devops/kanban-executor"
printf 'stale\n' > "$FAKE_HH/skills/devops/kanban-executor/SKILL.md"
T8_OUT=$("${COMMON_ENV[@]}" bash "$SCRIPT" --project "$PROJ" --board "$BOARD" --apply 2>&1)
STRAY=$(find "$FAKE_HH/skills" -maxdepth 3 -name '*bak*' 2>/dev/null | wc -l)
BAK_HIT=$(find "$FAKE_HH/.skill-backups" -maxdepth 1 -name 'kanban-executor.bak.*' 2>/dev/null | wc -l)
if [[ "$BAK_HIT" -ge 1 && "$STRAY" -eq 0 ]] \
   && [[ "$(cat "$FAKE_HH/skills/devops/kanban-executor/SKILL.md")" != "stale" ]]; then
  ok "备份落 .skill-backups/（$BAK_HIT 份），skills/ 下零 bak，正本已更新"
else
  bad "技能备份位置不对：.skill-backups=$BAK_HIT，skills/ 下 bak=$STRAY"
fi

echo "══ T9 无角色模型 --apply：MODEL_CONFIG_REQUIRED 双报 + 拒绝自动继承 ══"
# 非交互且未传任何角色模型：不熔断（rc=0），progress/review 双双报
# MODEL_CONFIG_REQUIRED，且绝不静默自动继承（输出不得出现 MODEL_AUTO_INHERIT）。
T9_OUT=$("${COMMON_ENV[@]}" bash "$SCRIPT" --project "$PROJ" --board "$BOARD" --apply 2>&1)
T9_RC=$?
if [[ "$T9_RC" -eq 0 ]] \
   && echo "$T9_OUT" | grep -q 'MODEL_CONFIG_REQUIRED role=progress' \
   && echo "$T9_OUT" | grep -q 'MODEL_CONFIG_REQUIRED role=review' \
   && ! echo "$T9_OUT" | grep -q 'MODEL_AUTO_INHERIT'; then
  ok "rc=0，progress/review 双报 MODEL_CONFIG_REQUIRED，无 MODEL_AUTO_INHERIT"
else
  echo "$T9_OUT" | tail -5
  bad "无角色模型 --apply 判定不对（rc=$T9_RC）：缺 MODEL_CONFIG_REQUIRED 或出现 MODEL_AUTO_INHERIT"
fi

echo "══ T10 角色模型双车道：progress cron 带模型 + review disabled ══"
# T-KIT-P19 双车道：--progress-model/--progress-provider 落 wf.env 三键；
# progress 车道 cron 用 every 15m 且带上模型与监控壳参数；--review-model disabled
# → review 车道静默：无任何 review 车道的 cron/模型调用（FAKE hermes 参数日志零 review）。
: > "$FAKE_ARGS_LOG"
T10_OUT=$("${COMMON_ENV[@]}" bash "$SCRIPT" --project "$PROJ" --board "$BOARD" --apply --with-cron \
  --progress-model model-a --progress-provider provider-a --review-model disabled 2>&1)
T10_RC=$?
ARGS10=$(cat "$FAKE_ARGS_LOG" 2>/dev/null || true)
if grep -q '^WF_HERMES_PROGRESS_MODEL=model-a$' "$WFE" \
   && grep -q '^WF_HERMES_PROGRESS_PROVIDER=provider-a$' "$WFE" \
   && grep -q '^WF_HERMES_REVIEW_MODEL=disabled$' "$WFE"; then
  ok "wf.env 落三键：PROGRESS_MODEL/PROGRESS_PROVIDER=model-a/provider-a + REVIEW_MODEL=disabled"
else
  echo "$T10_OUT" | tail -5
  grep -E '^WF_HERMES_' "$WFE" || echo "(wf.env 无 WF_HERMES_* 键)"
  bad "wf.env 缺角色模型三键（rc=$T10_RC）"
fi
# progress cron create 契约：schedule=every 15m（角色车道轮询更密），同一行必须带上
# --model model-a --provider provider-a 与监控包装壳 --monitor-script progress-$BOARD.sh
# （FAKE hermes 每次调用一行，分不开行就验不出 CLI 契约——同 T6 的同-invoke 断言思路）
if echo "$ARGS10" | grep -E "cron create" | grep -F "every 15m" | grep -F -- "--model model-a" \
   | grep -F -- "--provider provider-a" | grep -F -- "--monitor-script progress-$BOARD.sh" >/dev/null; then
  ok "progress cron create：every 15m + --model/--provider + 监控壳 progress-$BOARD.sh"
else
  echo "--- FAKE hermes 收到的参数 ---"; echo "$ARGS10" | head -20
  bad "progress cron create 契约不对（rc=$T10_RC）"
fi
if ! echo "$ARGS10" | grep -q "review"; then
  ok "review disabled：FAKE hermes 零 review 车道调用"
else
  bad "review=disabled 仍有 review 调用：$(echo "$ARGS10" | grep review | head -3)"
fi

echo "══ T11 静态：cron create 不许传 --prompt（schedule/提示词必须位置参数） ══"
# hermes cron create 不支持 --prompt 旗标——提示词/schedule 都是位置参数。
# 误传会被真 hermes 拒收（参数解析失败），这里静态扫源码防回归：
# bootstrap-machine.sh 中 cron create 调用点不得出现 --prompt 旗标。
HITS=$(grep -n -- '--prompt' "$SCRIPT" | grep -vE '^[0-9]+:[[:space:]]*#')
if [[ -n "$HITS" ]]; then
  bad "bootstrap-machine.sh 向 hermes cron create 传了不支持的 --prompt（必须位置参数）：$(echo "$HITS" | head -3)"
else
  ok "bootstrap-machine.sh 无 --prompt 旗标（cron create 参数全部合规）"
fi
# 进度提示词必须是 schedule 后紧跟的引号位置参数（hermes cron create 无 --prompt 旗标，
# 提示词走 "every 15m" 之后的第二个位置参数），且同一调用邻近 --name hermes-progress。
PROG_CREATE="$(grep -A6 -F 'cron create "every 15m"' "$SCRIPT" || true)"
if echo "$PROG_CREATE" | grep -qF '"$_PROGRESS_PROMPT"' \
   && echo "$PROG_CREATE" | grep -qF 'hermes-progress-'; then
  ok "progress cron create：提示词为 every 15m 后紧跟的引号位置参数，邻近 --name hermes-progress"
else
  bad "progress cron create 形态不对：缺 every 15m 后的引号位置提示词或邻近 --name hermes-progress"
fi

echo ""
echo "═══ 结果：$PASS 通过 ═══"
[[ "$FAIL" -eq 0 ]] && exit 0 || exit 1
