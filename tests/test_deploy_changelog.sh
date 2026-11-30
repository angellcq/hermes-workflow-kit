#!/usr/bin/env bash
# deploy-one-project.sh 的 CHANGELOG 局部段回归测试
# 用法：bash tests/test_deploy_changelog.sh
#
# 背景（实测事故）：脚本用 comm -13 按「行集合」摘项目独有 CHANGELOG 行，两类误判会污染项目：
#   1. 套件 CHANGELOG 被**改写过的旧措辞**（旧行不在新文件里）被当成项目记录搬到末尾 ——
#      6 个项目各被灌进 5 行陈旧套件措辞；
#   2. 上次部署自己追加的「项目局部记录」段被再算一遍 —— 每部署一次多叠一层，标题重复。
#
# 断言（C1..C4）：
#   C1  套件历史旧措辞（历史有、当前无）不被追加
#   C2  真·项目独有行被保留，且只留一次
#   C3  局部段标题不随重复部署累积（连跑两次仍为 1）
#   C4  项目 CHANGELOG 最终 = 套件 CHANGELOG + 那唯一一行项目记录（无其他噪音）
#
# ⚠ SRC 指向 kit 工作树（需是 git 仓库，历史行靠 git log 提取）；全用临时目录，不碰真实项目。
# 输出契约：═══ 结果：<N> 通过 ═══（run_tests.sh 场景注册块按此解析）
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPT="$ROOT/skills/hermes-workflow-update/scripts/deploy-one-project.sh"
# 原生 git 收不到 MSYS 风格 /d/... 路径（本机 path 转换关闭）→ 统一转盘符正斜杠
ROOT_N="$(cygpath -m "$ROOT" 2>/dev/null || echo "$ROOT")"
PASS=0; FAIL=0
ok()  { echo "  ✓ $1"; PASS=$((PASS + 1)); }
bad() { echo "  ✗ $1"; FAIL=$((FAIL + 1)); }

if ! git -C "$ROOT_N" rev-parse --git-dir >/dev/null 2>&1; then
  echo "  (跳过：kit 不是 git 仓库，无法提取历史行)"
  echo "═══ 结果：0 通过 ═══"
  exit 0
fi

TMP="$(mktemp -d "${TMPDIR:-/tmp}/deploy-changelog-test.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

# 取一行「套件历史里被删掉、当前版本已无」的旧措辞（过去被误灌进项目的正是这类行）
STALE="$(comm -23 \
  <(git -C "$ROOT_N" log -p --format= -- CHANGELOG.md 2>/dev/null | sed -n 's/^-//p' | grep -vE '^[[:space:]]*$|^-- ' | sort -u) \
  <(sort -u "$ROOT/CHANGELOG.md") | head -1)"
if [[ -z "$STALE" ]]; then
  echo "  (跳过：取不到套件历史旧行，环境差异)"
  echo "═══ 结果：0 通过 ═══"
  exit 0
fi
LOCAL_LINE='- 本项目独有记录：上报口径按本项目租户调整（回归测试夹具）'

PROJ="$TMP/proj"
mkdir -p "$PROJ/.hermes"
{ cat "$ROOT/CHANGELOG.md"; echo ""; echo "$STALE"; echo ""; echo "$LOCAL_LINE"; } > "$PROJ/.hermes/CHANGELOG.md"

run_deploy() { SRC="$ROOT" bash "$SCRIPT" "$PROJ" > "$TMP/out$1.log" 2>&1; }

run_deploy 1
run_deploy 2

CH="$PROJ/.hermes/CHANGELOG.md"

# C1: 旧措辞没被搬进来
if ! grep -Fqx -- "$STALE" "$CH"; then
  ok "C1 套件历史旧措辞未被追加"
else
  bad "C1 套件历史旧措辞被当成项目记录搬进末尾"
fi

# C2: 项目独有行保留且只一次
n=$(grep -Fxc -- "$LOCAL_LINE" "$CH" || true)
if [[ "$n" == "1" ]]; then
  ok "C2 项目独有行保留且仅 1 次"
else
  bad "C2 项目独有行出现 $n 次（应为 1）"
fi

# C3: 标题不累积
h=$(grep -c '^## 项目局部记录（部署时保留）$' "$CH" || true)
if [[ "$h" == "1" ]]; then
  ok "C3 局部段标题不累积（连跑两次仍为 1）"
else
  bad "C3 局部段标题出现 $h 次（重复部署在叠加）"
fi

# C4: 最终文件 = 套件 CHANGELOG + 唯一一行项目记录（行集合层面无多余内容）
extra=$(comm -13 <(sort -u "$ROOT/CHANGELOG.md") <(sort -u "$CH") | grep -vE '^[[:space:]]*$|^---$|^## 项目局部记录（部署时保留）$' | grep -c . || true)
if [[ "$extra" == "1" ]] && grep -Fqx -- "$LOCAL_LINE" "$CH"; then
  ok "C4 最终内容无噪音（套件正文 + 1 行项目记录）"
else
  bad "C4 最终内容含 $extra 行非预期内容"
fi

echo "═══ 结果：$PASS 通过 ═══"
[[ "$FAIL" -eq 0 ]]
