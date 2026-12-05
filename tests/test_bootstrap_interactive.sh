#!/usr/bin/env bash
# test_bootstrap_interactive.sh — 静态 TDD 测试（不执行脚本）。
# 用 sed 从 scripts/bootstrap-machine.sh 提取 ensure_role_model_keys 函数体，
# 对当前内联实现逐条断言（PASS/FAIL）：
#   - ≥2 处 grep -qE 键存在性检查（模型键 + 提供方键各一次）
#   - ≥2 处 sed -i 原地替换（键已存在含空占位行 → 原地填值）
#   - ≥2 处 else 分支（键缺失路径）
#   - ≥2 处 else 之后的 printf 追加行（键缺失 → 追加）
#   - 本体内不得再调用 set_wf_key（当前实现为内联，不再经过助手函数）
set -u

SRC="scripts/bootstrap-machine.sh"
pass=0
fail=0

ok()  { pass=$((pass+1)); }
bad() { fail=$((fail+1)); echo "FAIL: $1"; }

BODY="$(sed -n '/^[[:space:]]*ensure_role_model_keys[[:space:]]*()/,/^}/p' "$SRC" 2>/dev/null)"

if [ -z "$BODY" ]; then
  bad "cannot extract ensure_role_model_keys body from $SRC (sed range empty)"
else
  # 1. ≥2 处 grep -qE 键存在性检查
  n_gq="$(printf '%s\n' "$BODY" | grep -cE 'grep[[:space:]]+-qE' || true)"
  if [ "$n_gq" -ge 2 ]; then
    ok
  else
    bad "ensure_role_model_keys: grep -qE 键存在性检查不足 2 处（实际 $n_gq）"
  fi

  # 2. ≥2 处 sed -i 原地替换
  n_sed="$(printf '%s\n' "$BODY" | grep -cE 'sed[[:space:]]+-i' || true)"
  if [ "$n_sed" -ge 2 ]; then
    ok
  else
    bad "ensure_role_model_keys: sed -i 原地替换不足 2 处（实际 $n_sed）"
  fi

  # 3. ≥2 处 else 分支
  n_else="$(printf '%s\n' "$BODY" | grep -cE '(^|[;{[:space:]])else([;}]?[[:space:]]*$)' || true)"
  if [ "$n_else" -ge 2 ]; then
    ok
  else
    bad "ensure_role_model_keys: else 分支不足 2 处（实际 $n_else）"
  fi

  # 4. ≥2 处 else 之后的 printf 追加行（追加必须发生在 else 分支内）
  n_app="$(printf '%s\n' "$BODY" | awk '/(^|[;{[:space:]])else([;}]?[[:space:]]*$)/ {e=NR} /printf/ && />>/ && e && NR > e {n++} END {print n+0}')"
  if [ "$n_app" -ge 2 ]; then
    ok
  else
    bad "ensure_role_model_keys: else 之后的 printf 追加行不足 2 处（实际 $n_app）"
  fi

  # 5. 本体内不得再调用 set_wf_key（当前实现为内联）
  if printf '%s\n' "$BODY" | grep -q 'set_wf_key'; then
    bad "ensure_role_model_keys 仍引用 set_wf_key —— 当前实现应为内联（grep -qE + sed -i + else 内 printf 追加）"
  else
    ok
  fi
fi

if [ "$fail" -eq 0 ]; then
  echo "结果: PASS (pass=$pass)"
  exit 0
else
  echo "结果: FAIL (pass=$pass fail=$fail)"
  exit 1
fi
