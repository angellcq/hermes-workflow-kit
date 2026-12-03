#!/usr/bin/env python3
"""test_card_check.py — card_check 指纹内容维度的单元测试（T-KIT-D2-CARDCHECK-FP）

守卫级端到端覆盖在 tests/test_dispatch_guards.sh B4b；本文件补算法级
单元覆盖，用 tempfile 建一次性 git 仓，不依赖网络与看板：

  - 未跟踪文件改内容   → 指纹变（旧算法的核心盲区：?? 状态行不变）
  - 已跟踪脏文件再改内容 → 指纹变（M 状态行同样不变）
  - 删除已跟踪文件     → 哈希阶段不炸且指纹变（删除由状态行 D 覆盖）
  - 无改动             → 指纹稳定
  - 非 git 目录        → 内容哈希降级返回 None（不 fail-open）
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import card_check  # noqa: E402


def _git(repo: str, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", repo, *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=60,
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} rc={proc.returncode}: {proc.stderr.decode('utf-8', errors='replace')}"
        )
    return proc.stdout.decode("utf-8", errors="replace")


class FingerprintContentTest(unittest.TestCase):
    def setUp(self):
        self.repo = card_check.native_path(tempfile.mkdtemp(prefix="card-check-fp-"))
        _git(self.repo, "init", "-q")
        _git(self.repo, "config", "user.name", "t")
        _git(self.repo, "config", "user.email", "t@t")
        with open(os.path.join(self.repo, "base.txt"), "w", encoding="utf-8") as fh:
            fh.write("base\n")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-qm", "base")

    def tearDown(self):
        shutil.rmtree(self.repo, ignore_errors=True)

    def _status_lines(self) -> list[str]:
        rc, out, _ = card_check._run_git(self.repo, "status", "--porcelain")
        self.assertEqual(rc, 0)
        return out.splitlines()

    def _fp(self) -> str:
        fp, degraded = card_check._fingerprint(self.repo, self._status_lines())
        self.assertFalse(degraded, "内容哈希不应降级")
        return fp

    def test_untracked_content_change_changes_fingerprint(self):
        # 核心盲区：文件本来就是 ??，改内容后状态行一字不变
        p = os.path.join(self.repo, "pre-untracked.txt")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("v1\n")
        fp1 = self._fp()
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("v2\n")
        fp2 = self._fp()
        self.assertNotEqual(fp1, fp2, "未跟踪文件改内容必须改变指纹")

    def test_dirty_tracked_content_change_changes_fingerprint(self):
        # 先弄脏（状态行 M 出现），再改一次内容（状态行一字不变）
        p = os.path.join(self.repo, "base.txt")
        with open(p, "a", encoding="utf-8") as fh:
            fh.write("more\n")
        fp1 = self._fp()
        with open(p, "a", encoding="utf-8") as fh:
            fh.write("more2\n")
        fp2 = self._fp()
        self.assertNotEqual(fp1, fp2, "脏文件再改内容必须改变指纹")

    def test_deleted_tracked_file_no_crash_and_changes(self):
        clean_fp = self._fp()
        os.remove(os.path.join(self.repo, "base.txt"))
        fp = self._fp()  # 删除路径不进 hash-object（rc=128），不得抛异常
        self.assertNotEqual(clean_fp, fp, "删除由状态行 D 覆盖，指纹应变化")

    def test_fingerprint_stable_when_no_change(self):
        p = os.path.join(self.repo, "u.txt")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("v1\n")
        self.assertEqual(self._fp(), self._fp(), "无改动时指纹必须稳定")

    def test_content_hashes_none_outside_repo(self):
        # 非 git 目录：ls-files 失败 → 整体降级返回 None，绝不 fail-open
        outside = card_check.native_path(tempfile.mkdtemp(prefix="card-check-nogit-"))
        try:
            self.assertIsNone(card_check._content_hashes(outside))
        finally:
            shutil.rmtree(outside, ignore_errors=True)


class AuditMarkTest(unittest.TestCase):
    """审计卡识别（D6=B）：_audit_reason 是判定器唯一的放行入口，必须只有
    "显式声明"能命中，且两种标记互不替代、大小写不敏感。"""

    def setUp(self):
        self._saved = os.environ.pop("AUDIT_CARD", None)

    def tearDown(self):
        os.environ.pop("AUDIT_CARD", None)
        if self._saved is not None:
            os.environ["AUDIT_CARD"] = self._saved

    def test_env_marker(self):
        os.environ["AUDIT_CARD"] = "1"
        self.assertIn("AUDIT_CARD=1", card_check._audit_reason("普通标题"))

    def test_title_marker_case_insensitive(self):
        for title in ("核对视图口径 [audit]", "核对视图口径 [AUDIT]", "核对视图口径 [Audit]"):
            self.assertIn(card_check.AUDIT_MARKER, card_check._audit_reason(title), title)

    def test_no_marker_is_empty(self):
        # 不给标记就绝不能放行——放宽成"零改动也算完成"会让假 done 全部过关
        for title in ("", "普通开发卡", "验收卡（无标记，靠关键词走验证型分支）"):
            self.assertEqual(card_check._audit_reason(title), "", title)

    def test_env_zero_is_not_marker(self):
        os.environ["AUDIT_CARD"] = "0"
        self.assertEqual(card_check._audit_reason("普通标题"), "")

    def test_title_marker_wins_over_env(self):
        # dispatch-lane 对标题卡也会置 AUDIT_CARD=1；摘要必须报"卡标题标记"，
        # 否则操作员在卡上看不到真正的放行依据。
        os.environ["AUDIT_CARD"] = "1"
        self.assertIn(card_check.AUDIT_MARKER, card_check._audit_reason("核对口径 [audit]"))


if __name__ == "__main__":
    unittest.main()
