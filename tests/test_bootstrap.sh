#!/usr/bin/env bash
# bootstrap-machine.sh 场景测试（T-KIT-P7）
# 用法：bash tests/test_bootstrap.sh
#
# ⚠ 绝对不许碰真实的 ~/.claude/agents、真实 $HERMES_HOME、真实 cron——
#   HERMES_HOME/项目目录全用临时目录伪造；hermes 用 PATH 注入的 FAKE 假命令。
# 14 条场景（T7 md5 反斜杠路径不误报；T8 技能备份落 skills/ 之外；
#   T9/T10 双车道角色模型；T11 cron 参数静态约束；
#   T12 model-only 半配置不挂 progress cron（P20 dev3）；
#   T13 progress-tracker python 探测：坏 python3 被真跑探测跳过（P20 dev3）；
#   T13c py -3 兜底：python3/python 假败桩全跳过，py 必收 -3 -c 探测参数再接 watchdog）；
#   T13d watchdog 路径原生归一：传给 python 的 watchdog 路径 = cygpath -m 归一结果且不以 /<单字母>/ 开头（P20）：
#   T1 默认（无 --apply）跑完：项目目录零写入（find|sort 前后一致）+ 输出含 OK/WARN/FAIL 计数行
#   T2 --apply：wf.env 生成，WF_BOARD=传入板名，三条路径均为 C:/ 形式（不含 /c/）
#   T3 --apply 二次运行：wf.env 内容不变（幂等），且存在 .wf.env.bak.* 备份
#   T4 --apply 时 wf.env 已有 WF_MAX_CONCURRENT=9：二次运行后仍是 9（不覆盖用户值）
#   T5 --board 与已有 wf.env 的 WF_BOARD 不一致：输出含 MISMATCH/板名不匹配 且返回非 0
#   T6 --with-cron 被 FAKE hermes 接住：断言参数含 every 5m / --no-agent / --script sentinel-<board>.sh
#   T6a~T6i 哨兵壳运行时探测行为（跑 T6 刚生成的 $FAKE_HH/scripts/sentinel-$BOARD.sh，赶在 T10 重生成壳之前；
#     假解释器桩 + 受限 PATH，绝不碰真 Python/live 路径）：T6a 静态守卫（零生成期钉死 + 探测要素齐备）；
#     T6b 稳定 venv 优先；T6c PATH 全败落 py -3（独立 argv）；T6d installs stale 跳过 + 运行时 glob 兜底；
#     T6e 全败 rc=127 零 tick 零心跳；T6f tick rc7 透传零心跳；T6g --dry-run rc=0 零心跳；
#     T6h 正常成功 touch 心跳；T6i cwd=<project>/.hermes + 透传 argv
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

# ══ T6a~T6i：哨兵壳行为（T6 刚生成的 FAKE_HH 壳；绝不碰 live sentinel 路径）══
# 根因回归：壳曾把 PY 生成期钉死到 installs 一次性环境 → 环境删除后 cron 全 127。
# 隔离铁律：假解释器全是 #!/bin/bash 绝对 shebang 假桩；PATH 只含本节 fakebin + utils
# （mkdir/touch 是微桩脚本、绝对路径 exec 原 coreutils——Git Bash 下无后缀 PE 拷贝不可靠，
#   真实解释器一概够不着）；HERMES_HOME 每场景独立假根，心跳互不污染。
# 壳的拉起必须用绝对解释器 "${BASH:-/bin/bash}"：env PATH=受限后再查 bash 只会 rc127
# （受限 PATH 里没有 bash），受限 PATH 只留给壳内部的候选探测。
SENT_WRAPPER="$FAKE_HH/scripts/sentinel-$BOARD.sh"
SENT_ROOT="$TMPD/sent"; SENT_N="$TMP/sent"   # MSYS 形式给 PATH 条目；原生形式给 HERMES_HOME
mkdir -p "$SENT_ROOT" "$SENT_N"
SENT_UTILS="$SENT_ROOT/utils"; mkdir -p "$SENT_UTILS"
# Git Bash/Windows：无后缀 PE 二进制拷贝执行不可靠——桩一律微脚本，绝对路径 exec 原 coreutils
for _su in mkdir touch; do
  _abs="$(command -v "$_su" 2>/dev/null || true)"
  [[ -n "$_abs" ]] || { echo "✗ 测试环境缺 $_su，建不了心跳工具桩" >&2; exit 2; }
  printf '#!/bin/bash\nexec "%s" "$@"\n' "$_abs" > "$SENT_UTILS/$_su"
  chmod +x "$SENT_UTILS/$_su"
done
# 假解释器：<path> <log> [probe_rc] [tick_rc]——记录每次 argv（逐参数一行）与 CWD；
# 含 -c 的调用退 probe_rc（探测），其余退 tick_rc（tick）。
sent_fake_py() {
  cat > "$1" <<FPY
#!/bin/bash
{ echo "==="; printf 'ARG:%s\n' "\$@"; echo "CWD:\$(pwd)"; } >> "$2"
case " \$* " in
  *" -c "*) exit ${3:-0} ;;
esac
exit ${4:-0}
FPY
  chmod +x "$1"
}

echo "══ T6a 哨兵壳静态守卫：零生成期钉死 + 运行时探测齐备 ══"
if [[ -f "$SENT_WRAPPER" ]] \
   && ! grep -Eq '^PY="?([A-Za-z]:[/\\]|/)' "$SENT_WRAPPER" \
   && ! grep -Eq '^PROJ_HERMES="/[a-z]/' "$SENT_WRAPPER" \
   && grep -qF '_probe_py' "$SENT_WRAPPER" \
   && grep -qF 'installs/*/environments/*/venv/Scripts/python.exe' "$SENT_WRAPPER" \
   && grep -qF 'py -3' "$SENT_WRAPPER" \
   && grep -qF '</dev/null >/dev/null 2>&1' "$SENT_WRAPPER" \
   && grep -qF -- '--dry-run' "$SENT_WRAPPER"; then
  ok "壳内无 PY= 钉死路径；运行时探测（venv/py -3/installs glob/全重定向/dry-run 守卫）齐备"
else
  bad "哨兵壳静态形态不对：$(grep -nE '^PY=|^PROJ_HERMES=' "$SENT_WRAPPER" | head -3)"
fi

echo "══ T6b 稳定解释器优先：hermes-agent venv 胜过 PATH python ══"
T6B_HH="$SENT_N/prefer-hh"; T6B_BIN="$SENT_ROOT/prefer-bin"
mkdir -p "$T6B_HH/hermes-agent/venv/Scripts" "$T6B_BIN"
sent_fake_py "$T6B_HH/hermes-agent/venv/Scripts/python.exe" "$T6B_BIN/venv.log"
sent_fake_py "$T6B_BIN/python"  "$T6B_BIN/path.log"
sent_fake_py "$T6B_BIN/python3" "$T6B_BIN/path3.log"
T6B_OUT=$(env "HERMES_HOME=$T6B_HH" "PATH=$T6B_BIN:$SENT_UTILS" "${BASH:-/bin/bash}" "$SENT_WRAPPER" 2>&1); T6B_RC=$?
if [[ "$T6B_RC" -eq 0 ]] \
   && grep -qF 'ARG:scripts/sentinel_tick.py' "$T6B_BIN/venv.log" 2>/dev/null \
   && [[ ! -s "$T6B_BIN/path.log" && ! -s "$T6B_BIN/path3.log" ]]; then
  ok "tick 落在 hermes-agent venv python；PATH 候选零调用（rc=0）"
else
  bad "venv 优先级不对（rc=$T6B_RC）：venv 有 tick=$(grep -c sentinel_tick "$T6B_BIN/venv.log" 2>/dev/null || echo 0)"
fi

echo "══ T6c 坏候选回退：python3/python 坏探测桩被跳过，py -3 独立 argv 接管 ══"
T6C_HH="$SENT_N/py3-hh"; T6C_BIN="$SENT_ROOT/py3-bin"
mkdir -p "$T6C_HH" "$T6C_BIN"
sent_fake_py "$T6C_BIN/python3" "$T6C_BIN/python3.log" 1
sent_fake_py "$T6C_BIN/python"  "$T6C_BIN/python.log"  1
sent_fake_py "$T6C_BIN/py"      "$T6C_BIN/py.log"      0
T6C_OUT=$(env "HERMES_HOME=$T6C_HH" "PATH=$T6C_BIN:$SENT_UTILS" "${BASH:-/bin/bash}" "$SENT_WRAPPER" 2>&1); T6C_RC=$?
if [[ "$T6C_RC" -eq 0 ]] \
   && grep -qx 'ARG:-3' "$T6C_BIN/py.log" 2>/dev/null \
   && grep -qx 'ARG:-c' "$T6C_BIN/py.log" 2>/dev/null \
   && grep -qF 'ARG:scripts/sentinel_tick.py' "$T6C_BIN/py.log" 2>/dev/null \
   && ! grep -qF 'sentinel_tick' "$T6C_BIN/python3.log" "$T6C_BIN/python.log" 2>/dev/null; then
  ok "py 收到独立 argv（-3 / -c 各占一行）并执行 tick；坏桩只被探测从未 tick（rc=0）"
else
  bad "py -3 回退不对（rc=$T6C_RC）：$(head -6 "$T6C_BIN/py.log" 2>/dev/null)"
fi

echo "══ T6d installs 运行时兜底：stale 环境被跳过、好环境接管（PATH 全坏逼出 glob）══"
T6D_HH="$SENT_N/inst-hh"; T6D_BIN="$SENT_ROOT/inst-bin"
mkdir -p "$T6D_HH/installs/appA/environments/stale-env/venv/Scripts" \
         "$T6D_HH/installs/appB/environments/good-env/venv/Scripts" "$T6D_BIN"
sent_fake_py "$T6D_HH/installs/appA/environments/stale-env/venv/Scripts/python.exe" "$T6D_BIN/stale.log" 1
sent_fake_py "$T6D_HH/installs/appB/environments/good-env/venv/Scripts/python.exe" "$T6D_BIN/good.log"
sent_fake_py "$T6D_BIN/python"  "$T6D_BIN/path.log" 1
sent_fake_py "$T6D_BIN/python3" "$T6D_BIN/path.log" 1
sent_fake_py "$T6D_BIN/py"      "$T6D_BIN/path.log" 1
T6D_OUT=$(env "HERMES_HOME=$T6D_HH" "PATH=$T6D_BIN:$SENT_UTILS" "${BASH:-/bin/bash}" "$SENT_WRAPPER" 2>&1); T6D_RC=$?
if [[ "$T6D_RC" -eq 0 ]] \
   && grep -qF 'ARG:scripts/sentinel_tick.py' "$T6D_BIN/good.log" 2>/dev/null \
   && grep -qF 'ARG:-c' "$T6D_BIN/stale.log" 2>/dev/null \
   && ! grep -qF 'sentinel_tick' "$T6D_BIN/stale.log" 2>/dev/null; then
  ok "stale 环境仅被探测即跳过，good-env 接管 tick（rc=0）"
else
  bad "installs 兜底不对（rc=$T6D_RC）：good 有 tick=$(grep -c sentinel_tick "$T6D_BIN/good.log" 2>/dev/null || echo 0)"
fi

echo "══ T6e 全候选失败：rc=127 + 诊断可辨 + 逐候选真探、零 tick、零心跳 ══"
T6E_HH="$SENT_N/dead-hh"; T6E_BIN="$SENT_ROOT/dead-bin"
mkdir -p "$T6E_HH/installs/appA/environments/broken-env/venv/Scripts" "$T6E_BIN"
sent_fake_py "$T6E_HH/installs/appA/environments/broken-env/venv/Scripts/python.exe" "$T6E_BIN/inst.log" 1
sent_fake_py "$T6E_BIN/python"  "$T6E_BIN/all.log" 1
sent_fake_py "$T6E_BIN/python3" "$T6E_BIN/all.log" 1
sent_fake_py "$T6E_BIN/py"      "$T6E_BIN/all.log" 1
T6E_OUT=$(env "HERMES_HOME=$T6E_HH" "PATH=$T6E_BIN:$SENT_UTILS" "${BASH:-/bin/bash}" "$SENT_WRAPPER" 2>&1); T6E_RC=$?
# 防假通过：rc=127 与「壳没被拉起」（bash 找不到等启动失败）同码——必须同时看到
# 诊断子串 + 每个候选的探测记录（PATH python/python3/py 各 1 次 -c 探测、installs 1 次），
# 才算真走到了全候选探测失败分支，而非壳本身没跑起来
if [[ "$T6E_RC" -eq 127 ]] \
   && echo "$T6E_OUT" | grep -q '哨兵找不到 python' \
   && [[ "$(grep -cx 'ARG:-c' "$T6E_BIN/all.log" 2>/dev/null)" -eq 3 ]] \
   && [[ "$(grep -cx 'ARG:-c' "$T6E_BIN/inst.log" 2>/dev/null)" -eq 1 ]] \
   && ! grep -qF 'sentinel_tick' "$T6E_BIN/all.log" "$T6E_BIN/inst.log" 2>/dev/null \
   && [[ ! -e "$T6E_HH/logs/sentinel_state.json" ]]; then
  ok "无可用 Python：rc=127 + 诊断「哨兵找不到 python」+ 4 候选全真探（PATH×3 + installs×1）+ 零 tick + 零心跳"
else
  bad "全败分支不对（rc=$T6E_RC）：$(echo "$T6E_OUT" | tail -2)"
fi

echo "══ T6f tick 非零透传：rc 原样上抛、不碰全局心跳 ══"
T6F_HH="$SENT_N/tickfail-hh"; T6F_BIN="$SENT_ROOT/tickfail-bin"
mkdir -p "$T6F_HH/hermes-agent/venv/Scripts" "$T6F_BIN"
sent_fake_py "$T6F_HH/hermes-agent/venv/Scripts/python.exe" "$T6F_BIN/venv.log" 0 7
T6F_OUT=$(env "HERMES_HOME=$T6F_HH" "PATH=$T6F_BIN:$SENT_UTILS" "${BASH:-/bin/bash}" "$SENT_WRAPPER" 2>&1); T6F_RC=$?
if [[ "$T6F_RC" -eq 7 ]] && [[ ! -e "$T6F_HH/logs/sentinel_state.json" ]]; then
  ok "tick rc=7 原样透传，心跳未写"
else
  bad "非零透传不对（rc=$T6F_RC）：$T6F_OUT"
fi

echo "══ T6g dry-run 不写全局心跳 ══"
T6G_HH="$SENT_N/dryrun-hh"; T6G_BIN="$SENT_ROOT/dryrun-bin"
mkdir -p "$T6G_HH/hermes-agent/venv/Scripts" "$T6G_BIN"
sent_fake_py "$T6G_HH/hermes-agent/venv/Scripts/python.exe" "$T6G_BIN/venv.log"
T6G_OUT=$(env "HERMES_HOME=$T6G_HH" "PATH=$T6G_BIN:$SENT_UTILS" "${BASH:-/bin/bash}" "$SENT_WRAPPER" --dry-run 2>&1); T6G_RC=$?
if [[ "$T6G_RC" -eq 0 ]] \
   && grep -qx 'ARG:--dry-run' "$T6G_BIN/venv.log" 2>/dev/null \
   && [[ ! -e "$T6G_HH/logs/sentinel_state.json" ]]; then
  ok "dry-run 轮 rc=0 但心跳未写（--dry-run 已透传 tick）"
else
  bad "dry-run 心跳抑制不对（rc=$T6G_RC）：$T6G_OUT"
fi

echo "══ T6h 正常成功轮写全局心跳 ══"
T6H_HH="$SENT_N/ok-hh"; T6H_BIN="$SENT_ROOT/ok-bin"
mkdir -p "$T6H_HH/hermes-agent/venv/Scripts" "$T6H_BIN"
sent_fake_py "$T6H_HH/hermes-agent/venv/Scripts/python.exe" "$T6H_BIN/venv.log"
T6H_OUT=$(env "HERMES_HOME=$T6H_HH" "PATH=$T6H_BIN:$SENT_UTILS" "${BASH:-/bin/bash}" "$SENT_WRAPPER" 2>&1); T6H_RC=$?
if [[ "$T6H_RC" -eq 0 ]] && [[ -f "$T6H_HH/logs/sentinel_state.json" ]]; then
  ok "成功轮心跳已 touch：\$HERMES_HOME/logs/sentinel_state.json"
else
  bad "正常心跳没写（rc=$T6H_RC）：$T6H_OUT"
fi

echo "══ T6i cwd 与 argv：tick 必在 <project>/.hermes 下收到透传参数 ══"
T6I_HH="$SENT_N/cwd-hh"; T6I_BIN="$SENT_ROOT/cwd-bin"
mkdir -p "$T6I_HH/hermes-agent/venv/Scripts" "$T6I_BIN"
sent_fake_py "$T6I_HH/hermes-agent/venv/Scripts/python.exe" "$T6I_BIN/venv.log"
T6I_OUT=$(env "HERMES_HOME=$T6I_HH" "PATH=$T6I_BIN:$SENT_UTILS" "${BASH:-/bin/bash}" "$SENT_WRAPPER" --flag-x 2>&1); T6I_RC=$?
T6I_CWD="$(grep -A4 -F 'ARG:scripts/sentinel_tick.py' "$T6I_BIN/venv.log" 2>/dev/null | grep -m1 '^CWD:' | cut -d: -f2- || true)"
command -v cygpath &>/dev/null && [[ -n "$T6I_CWD" ]] && T6I_CWD="$(cygpath -m "$T6I_CWD" 2>/dev/null || echo "$T6I_CWD")"
if [[ "$T6I_RC" -eq 0 ]] \
   && grep -qx 'ARG:--flag-x' "$T6I_BIN/venv.log" 2>/dev/null \
   && [[ "$T6I_CWD" == "$PROJ/.hermes" ]]; then
  ok "tick 在 $PROJ/.hermes 下执行且收到透传 argv（--flag-x）"
else
  bad "cwd/argv 不对（rc=$T6I_RC）：CWD=[$T6I_CWD] 期望 [$PROJ/.hermes]"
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

echo "══ T12 model-only 半配置：不挂 progress cron + reason=provider_missing ══"
# T-KIT-P20 dev3：WF_HERMES_PROGRESS_MODEL=普通模型名 但 PROVIDER 为空 = 半配置，
# 绝不挂 progress cron（空 provider 挂出去必败），必须输出
# MODEL_CONFIG_REQUIRED role=progress reason=provider_missing + 修法说明；
# 且不熔断（rc=0，其余动作照常）。
T12_PROJ="$TMP/proj-half"
mkdir -p "$T12_PROJ/.hermes/config" "$T12_PROJ/.hermes/skills" "$T12_PROJ/.hermes/scripts" \
         "$T12_PROJ/.hermes/Hermes模板库" "$T12_PROJ/.hermes/通用角色库"
cp "$ROOT/Hermes_制度层.md" "$T12_PROJ/.hermes/Hermes制度层.md"
printf 'WF_BOARD=%s\nWF_HERMES_PROGRESS_MODEL=model-half\n' "$BOARD" > "$T12_PROJ/.hermes/config/wf.env"
: > "$FAKE_ARGS_LOG"
T12_OUT=$("${COMMON_ENV[@]}" bash "$SCRIPT" --project "$T12_PROJ" --board "$BOARD" --apply --with-cron 2>&1)
T12_RC=$?
ARGS12=$(cat "$FAKE_ARGS_LOG" 2>/dev/null || true)
if [[ "$T12_RC" -eq 0 ]] \
   && echo "$T12_OUT" | grep -q 'MODEL_CONFIG_REQUIRED role=progress reason=provider_missing' \
   && echo "$T12_OUT" | grep -q '修法：'; then
  ok "rc=0，输出含 MODEL_CONFIG_REQUIRED role=progress reason=provider_missing + 修法"
else
  echo "$T12_OUT" | tail -5
  bad "半配置未报 MODEL_CONFIG_REQUIRED role=progress reason=provider_missing（rc=$T12_RC）"
fi
if ! echo "$ARGS12" | grep -q 'model-half' && ! echo "$ARGS12" | grep -q 'every 15m'; then
  ok "model-only 半配置零 progress cron 调用（FAKE hermes 无 every 15m / model-half）"
else
  echo "--- FAKE hermes 收到的参数 ---"; echo "$ARGS12" | head -20
  bad "半配置仍挂了 progress cron（rc=$T12_RC）"
fi

echo "══ T12b inherit-main 仍挂 progress cron（守卫不误伤合法配置）══"
T12B_PROJ="$TMP/proj-inherit"
mkdir -p "$T12B_PROJ/.hermes/config" "$T12B_PROJ/.hermes/skills" "$T12B_PROJ/.hermes/scripts" \
         "$T12B_PROJ/.hermes/Hermes模板库" "$T12B_PROJ/.hermes/通用角色库"
cp "$ROOT/Hermes_制度层.md" "$T12B_PROJ/.hermes/Hermes制度层.md"
printf 'WF_BOARD=%s\nWF_HERMES_PROGRESS_MODEL=inherit-main\n' "$BOARD" > "$T12B_PROJ/.hermes/config/wf.env"
: > "$FAKE_ARGS_LOG"
T12B_OUT=$("${COMMON_ENV[@]}" bash "$SCRIPT" --project "$T12B_PROJ" --board "$BOARD" --apply --with-cron 2>&1)
T12B_RC=$?
ARGS12B=$(cat "$FAKE_ARGS_LOG" 2>/dev/null || true)
T12B_LINE="$(echo "$ARGS12B" | grep -F 'every 15m' | head -1)"
if [[ -n "$T12B_LINE" ]] && [[ "$T12B_LINE" != *'--model'* ]] \
   && echo "$T12B_LINE" | grep -qF "hermes-progress-$BOARD"; then
  ok "inherit-main 仍挂 progress cron（every 15m + hermes-progress-$BOARD，无 --model）"
else
  echo "--- FAKE hermes 收到的参数 ---"; echo "$ARGS12B" | head -20
  bad "inherit-main 未挂 progress cron 或带了模型参数（rc=$T12B_RC）"
fi

echo "══ T13 progress-tracker python 探测：坏 python3 跳过 / 全败 rc=3 ══"
# T-KIT-P20 dev3：python3 在 Windows 可能是 Store 存根（PATH 命中但执行必败）。
# tracker 必须逐候选真跑 `-c 'import sys'`：坏 python3 被跳过落到下一个候选；
# 全部候选（python3/python/py -3）失败才 rc=3。假 python 隔离验证，不碰真实解释器。
T13_DIR="$TMPD/pyprobe"; mkdir -p "$T13_DIR"
cp "$ROOT/scripts/progress-tracker.sh" "$T13_DIR/progress-tracker.sh"
T13_BIN="$TMPD/pybin-ok"; mkdir -p "$T13_BIN"
printf '#!/usr/bin/env bash\nexit 1\n' > "$T13_BIN/python3"          # 坏 python3（模拟 Store 桩）
cat > "$T13_BIN/python" <<PYF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$T13_BIN/py-args.log"
exit 0
PYF
chmod +x "$T13_BIN/python3" "$T13_BIN/python"
T13_OUT=$(env "PATH=$T13_BIN:$PATH" WF_BOARD="$BOARD" bash "$T13_DIR/progress-tracker.sh" 2>&1)
T13_RC=$?
if [[ "$T13_RC" -eq 0 ]] \
   && grep -qF "kanban-watchdog.py --board $BOARD" "$T13_BIN/py-args.log" 2>/dev/null; then
  ok "坏 python3 被真跑探测跳过，落到 python 并 exec watchdog（rc=0）"
else
  echo "$T13_OUT" | tail -3
  bad "python 探测不对（rc=$T13_RC）：$(head -3 "$T13_BIN/py-args.log" 2>/dev/null)"
fi

T13B_BIN="$TMPD/pybin-bad"; mkdir -p "$T13B_BIN"
for _f in python3 python py; do
  printf '#!/usr/bin/env bash\nexit 1\n' > "$T13B_BIN/$_f"
  chmod +x "$T13B_BIN/$_f"
done
T13B_OUT=$(env "PATH=$T13B_BIN:$PATH" WF_BOARD="$BOARD" bash "$T13_DIR/progress-tracker.sh" 2>&1)
T13B_RC=$?
if [[ "$T13B_RC" -eq 3 ]] && echo "$T13B_OUT" | grep -q 'no working Python'; then
  ok "全部候选失败：rc=3 + no working Python（含 py -3）提示"
else
  bad "全败分支不对（rc=$T13B_RC）：$(echo "$T13B_OUT" | tail -2)"
fi

echo "══ T13c py -3 兜底：探测参数必须经数组展开为独立 argv ══"
# 回归：旧实现把候选整串加引号执行（"${_cand}" -c …），"py -3" 成了名为
# "py -3" 的单个命令必然失败——py -3 兜底从未真正通过过。数组化后 "py -3"
# 拆成 argv (py -3)：command -v py 验可执行 → py 收到 -3 与 -c 两个独立参数。
# 这里 python3/python 都是假败桩，逼 tracker 落到 py -3 候选。
T13C_BIN="$TMPD/pybin-py3"; mkdir -p "$T13C_BIN"
printf '#!/usr/bin/env bash\nexit 1\n' > "$T13C_BIN/python3"
printf '#!/usr/bin/env bash\nexit 1\n' > "$T13C_BIN/python"
cat > "$T13C_BIN/py" <<PYF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$T13C_BIN/py-args.log"
exit 0
PYF
chmod +x "$T13C_BIN/python3" "$T13C_BIN/python" "$T13C_BIN/py"
T13C_OUT=$(env "PATH=$T13C_BIN:$PATH" WF_BOARD="$BOARD" bash "$T13_DIR/progress-tracker.sh" 2>&1)
T13C_RC=$?
# py -3 探测形态：候选循环先真跑 -c 'import sys'，随后 exec watchdog；
# 参数日志依次出现 -c 探测行与 watchdog 行，且 -3 在 -c 之前（独立 argv）
if [[ "$T13C_RC" -eq 0 ]] \
   && grep -qxF -- '-3 -c import sys' "$T13C_BIN/py-args.log" 2>/dev/null \
   && grep -qF "kanban-watchdog.py --board $BOARD" "$T13C_BIN/py-args.log" 2>/dev/null; then
  ok "py -3 兜底：py 收到独立 argv（-3 -c import sys）后 exec watchdog（rc=0）"
else
  echo "$T13C_OUT" | tail -3
  bad "py -3 兜底不对（rc=$T13C_RC）：$(head -3 "$T13C_BIN/py-args.log" 2>/dev/null)"
fi

echo "══ T13d watchdog 路径原生归一：MSYS /x/ 形式必须转盘符形式 ══"
# T-KIT-P20：Windows Git Bash 下 SCRIPT_DIR 是 MSYS 形式（/d/...），原生 python.exe
# 不认这种路径（Errno 2）。tracker 必须把 kanban-watchdog.py 路径过 to_native
# （cygpath -m）归一成 D:/... 再传给 python。python3 假败桩逼 tracker 落到 python
# （日志桩），断言收到的 watchdog 首参：cygpath 可用时等于 cygpath -m 归一结果，
# 且不以 /<单字母>/ 开头。
T13D_BIN="$TMPD/pybin-native"; mkdir -p "$T13D_BIN"
printf '#!/usr/bin/env bash\nexit 1\n' > "$T13D_BIN/python3"
cat > "$T13D_BIN/python" <<PYF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$T13D_BIN/py-args.log"
exit 0
PYF
chmod +x "$T13D_BIN/python3" "$T13D_BIN/python"
T13D_OUT=$(env "PATH=$T13D_BIN:$PATH" WF_BOARD="$BOARD" bash "$T13_DIR/progress-tracker.sh" 2>&1)
T13D_RC=$?
T13D_ARG="$(grep -F 'kanban-watchdog.py' "$T13D_BIN/py-args.log" 2>/dev/null | head -1 || true)"
T13D_WD="${T13D_ARG%% --board*}"
T13D_EXPECT="$(cygpath -m "$T13_DIR/kanban-watchdog.py" 2>/dev/null || echo "$T13_DIR/kanban-watchdog.py")"
if [[ "$T13D_RC" -eq 0 ]] && [[ -n "$T13D_WD" ]] && [[ "$T13D_WD" == "$T13D_EXPECT" ]] \
   && { ! command -v cygpath &>/dev/null || [[ "$T13D_WD" != /?/* ]]; }; then
  ok "watchdog 路径已原生归一：$T13D_WD（= cygpath -m 结果，非 /<单字母>/ 形式）"
else
  echo "$T13D_OUT" | tail -3
  bad "watchdog 路径未归一（rc=$T13D_RC）：收到 [$T13D_WD]，期望 [$T13D_EXPECT]"
fi

echo ""
echo "═══ 结果：$PASS 通过 ═══"
[[ "$FAIL" -eq 0 ]] && exit 0 || exit 1
