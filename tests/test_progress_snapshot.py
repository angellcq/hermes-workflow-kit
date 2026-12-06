"""tests/test_progress_snapshot.py — progress_snapshot.py 纯逻辑单测。

全程 mock scripts.progress_snapshot._cli（个别用例下沉到 _spawn，验证容噪
JSON 解析全路径；绝不真调 hermes CLI / 真板），覆盖四块契约：卡级状态指纹
（头部计数 / 终态卡剔除 / 状态互换必变）、排序确定性（输入顺序无关、逐字
节稳定）、QA 证据（TASK 实测全判据 fixture / 只认 runs[-1]：新非 pass 或
running 的 run 压住旧 pass → 恰好 none，绝不下翻 / 判定变化敏感 / 评论不
扰动 / 合成 run 不认 / launcher 噪音 + pretty JSON 照解 / show 故障信号）、
list 故障信号（失败即止不去 show）。
"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.progress_snapshot import card_lines, qa_evidence_lines, snapshot_lines


def _ok(data):
    return (data, None)


def _err(msg):
    return (None, msg)


# ---------------------------------------------------------------------------
# QA 证据共享 fixture：qa_evidence_lines 全部判据同时成立的真实 show 载荷形状。
# 判据（production 只看 runs[-1]，任一不成立 → 恰好 QA_EVIDENCE <卡> none）：
#   run.status=done、outcome=completed、profile=hm-verify、
#   ended_at 为正整数 Unix 秒、metadata.wf_qa_v1.verdict=pass、
#   dev_task_id ∈ 卡级 parents、commit 为 40/64 位小写 hex、evidence 非空。
# ---------------------------------------------------------------------------
COMMIT40 = "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0"
COMMIT64 = "c3d4e5f6a7b8c9d0" * 4  # 64 位小写 hex（sha256 口径）


def _valid_show(**run_overrides):
    """全判据成立的 show 载荷；run_overrides 覆盖 run 顶层字段（如 status）。"""
    run = {
        "id": "r-ok",
        "status": "done",
        "outcome": "completed",
        "profile": "hm-verify",
        "ended_at": 1796601600,
        "metadata": {"wf_qa_v1": {
            "verdict": "pass",
            "dev_task_id": "T-1",
            "commit": COMMIT40,
            "evidence": "doc/qa_evidence_Q-1.md",
        }},
    }
    run.update(run_overrides)
    return {"id": "Q-1", "parents": ["T-1"], "runs": [run]}


def _expected_line(run_id="r-ok", commit=COMMIT40, evidence="doc/qa_evidence_Q-1.md"):
    """全判据成立时 production 必须逐字节吐出的指纹行。"""
    return (f"QA_EVIDENCE Q-1 {run_id} verdict=pass dev=T-1 commit={commit}"
            f" profile=hm-verify evidence={evidence}")


class CardLinesTests(unittest.TestCase):
    def test_card_level_state_header_and_terminal_excluded(self):
        tasks = [
            {"id": "T-2", "status": "doing", "assignee": "hm-dev"},
            {"id": "T-1", "status": "ready", "assignee": None},
            {"id": "Q-1", "status": "doing", "assignee": "hm-verify"},
            {"id": "T-9", "status": "archived", "assignee": "hm-dev"},
            {"id": "T-8", "status": "cancelled", "assignee": "hm-dev"},
            "not-a-dict",
        ]
        with mock.patch("scripts.progress_snapshot._cli", return_value=_ok(tasks)):
            lines, qa = card_lines("b1")
        self.assertEqual([
            "PROG_BOARD b1 cards=3 qa=1",
            "CARD Q-1 doing hm-verify",
            "CARD T-1 ready -",
            "CARD T-2 doing hm-dev",
        ], lines)
        self.assertEqual(["Q-1"], qa)

    def test_same_counts_swapped_statuses_change_fingerprint(self):
        a = [{"id": "A", "status": "ready", "assignee": "-"},
             {"id": "B", "status": "doing", "assignee": "hm-dev"}]
        b = [{"id": "A", "status": "doing", "assignee": "hm-dev"},
             {"id": "B", "status": "ready", "assignee": "-"}]
        with mock.patch("scripts.progress_snapshot._cli", return_value=_ok(a)):
            la, _qa = card_lines("b")
        with mock.patch("scripts.progress_snapshot._cli", return_value=_ok(b)):
            lb, _qa = card_lines("b")
        self.assertEqual(la[0], lb[0])  # 头部计数不变
        self.assertNotEqual(la, lb)     # 状态在行内 → 指纹必变

    def test_sorted_stable_regardless_of_input_order(self):
        tasks = [
            {"id": "T-3", "status": "ready", "assignee": "-"},
            {"id": "T-1", "status": "doing", "assignee": "hm-dev"},
            {"id": "T-2", "status": "doing", "assignee": "hm-dev"},
        ]
        with mock.patch("scripts.progress_snapshot._cli", return_value=_ok(tasks)):
            l1, _ = card_lines("b")
        with mock.patch("scripts.progress_snapshot._cli", return_value=_ok(list(reversed(tasks)))):
            l2, _ = card_lines("b")
        self.assertEqual(l1, l2)
        self.assertEqual(l1[1:], sorted(l1[1:]))


class QaEvidenceTests(unittest.TestCase):
    def _patch_show(self, data):
        return mock.patch("scripts.progress_snapshot._cli", return_value=_ok(data))

    def test_latest_matching_run_wins(self):
        # runs[-1] 唯一被检：两条全判据成立时必取末元素（首匹配语义会取 r-mid，必炸）；
        # 中间的合成 run（status=completed，fixture 强制结案）也不认。
        show = _valid_show()
        show["runs"] = [
            dict(show["runs"][0], id="r-mid"),
            {"id": "r-synthetic", "status": "completed",
             "metadata": {"wf_qa_v1": {"verdict": "fake"}}},
            dict(show["runs"][0], id="r-new"),
        ]
        with self._patch_show(show):
            lines = qa_evidence_lines("b", ["Q-1"])
        self.assertEqual([_expected_line(run_id="r-new")], lines)

    def test_newer_non_pass_run_reports_none_not_old_pass(self):
        # 旧 run 全判据成立也不下翻：末条 verdict=fail → 恰好 none，不是旧 pass。
        show = _valid_show()
        newer = _valid_show(run_id="r-new")
        newer["runs"][0]["metadata"]["wf_qa_v1"]["verdict"] = "fail"
        show["runs"].append(newer["runs"][0])
        with self._patch_show(show):
            lines = qa_evidence_lines("b", ["Q-1"])
        self.assertEqual(["QA_EVIDENCE Q-1 none"], lines)

    def test_newer_running_run_reports_none_not_old_pass(self):
        # 末条 run 还在跑（running、无 ended_at）→ 恰好 none，不是旧 pass。
        show = _valid_show()
        show["runs"].append(
            _valid_show(run_id="r-new", status="running",
                        outcome=None, ended_at=None)["runs"][0])
        with self._patch_show(show):
            lines = qa_evidence_lines("b", ["Q-1"])
        self.assertEqual(["QA_EVIDENCE Q-1 none"], lines)

    def test_verdict_change_alters_line(self):
        with self._patch_show(_valid_show()):
            lp = qa_evidence_lines("b", ["Q-1"])
        fail_show = _valid_show()
        fail_show["runs"][0]["metadata"]["wf_qa_v1"]["verdict"] = "fail"
        with self._patch_show(fail_show):
            lf = qa_evidence_lines("b", ["Q-1"])
        self.assertEqual([_expected_line()], lp)
        self.assertEqual(["QA_EVIDENCE Q-1 none"], lf)

    def test_comments_do_not_perturb(self):
        # show.comments 等其余字段一律不参与指纹 → 加评论前后逐字节同线。
        with_comments = _valid_show()
        with_comments["comments"] = [{"body": "有人吵了一架"},
                                     {"body": "噪音片段 [1m] 也不扰"}]
        with self._patch_show(with_comments):
            l_with = qa_evidence_lines("b", ["Q-1"])
        with self._patch_show(_valid_show()):
            l_without = qa_evidence_lines("b", ["Q-1"])
        self.assertEqual([_expected_line()], l_with)
        self.assertEqual(l_with, l_without)

    def test_wrong_parent_reports_none(self):
        # dev_task_id 不在该卡 parents → none（防跨卡认领证据）。
        show = _valid_show()
        show["parents"] = ["T-9"]
        with self._patch_show(show):
            self.assertEqual(["QA_EVIDENCE Q-1 none"],
                             qa_evidence_lines("b", ["Q-1"]))

    def test_single_criterion_violation_reports_none(self):
        # 每条判据单独击破 → 恰好 none（不凑合、不下翻）。
        def w(show):
            return show["runs"][0]["metadata"]["wf_qa_v1"]

        cases = {
            "runs_empty": lambda s: s.update(runs=[]),
            "runs_not_list": lambda s: s.update(runs={"oops": 1}),
            "status_running": lambda s: s["runs"][0].update(status="running"),
            "outcome_missing": lambda s: s["runs"][0].pop("outcome"),
            "outcome_failed": lambda s: s["runs"][0].update(outcome="failed"),
            "profile_wrong": lambda s: s["runs"][0].update(profile="hm-dev"),
            "ended_at_missing": lambda s: s["runs"][0].pop("ended_at"),
            "ended_at_str": lambda s: s["runs"][0].update(ended_at="1796601600"),
            "ended_at_zero": lambda s: s["runs"][0].update(ended_at=0),
            "metadata_missing": lambda s: s["runs"][0].pop("metadata"),
            "wf_qa_v1_not_dict": lambda s: s["runs"][0].update(
                metadata={"wf_qa_v1": "pass"}),
            "verdict_fail": lambda s: w(s).update(verdict="fail"),
            "dev_task_id_none": lambda s: w(s).update(dev_task_id=None),
            "parents_missing": lambda s: s.pop("parents"),
            "dev_not_in_parents": lambda s: s.update(parents=["T-9"]),
            "commit_uppercase": lambda s: w(s).update(commit=COMMIT40.upper()),
            "commit_short": lambda s: w(s).update(commit="abc123"),
            "evidence_blank": lambda s: w(s).update(evidence="   "),
            "evidence_missing": lambda s: w(s).pop("evidence"),
        }
        for name, mutate in cases.items():
            with self.subTest(case=name):
                show = _valid_show()
                mutate(show)
                with self._patch_show(show):
                    self.assertEqual(["QA_EVIDENCE Q-1 none"],
                                     qa_evidence_lines("b", ["Q-1"]))

    def test_commit_accepts_40_and_64_lowercase_hex(self):
        for commit in (COMMIT40, COMMIT64):
            with self.subTest(commit=commit):
                show = _valid_show()
                show["runs"][0]["metadata"]["wf_qa_v1"]["commit"] = commit
                with self._patch_show(show):
                    self.assertEqual([_expected_line(commit=commit)],
                                     qa_evidence_lines("b", ["Q-1"]))

    def test_launcher_chatter_before_pretty_json_still_parses(self):
        # 真机 hermes 每次往 stdout 打更新锁提示；其后跟 pretty-printed 多行
        # JSON 也必须整段解出（_cli 全路径：_spawn → 容噪解析 → 指纹行）。
        chatter = (
            "hermes: a source update could not be finished automatically "
            "(stale update lock, will retry)\n"
            "hermes: [1m]update skipped[0m\n"
        )
        payload = json.dumps(_valid_show(), ensure_ascii=False, indent=2)
        fake = mock.Mock(returncode=0, stdout=chatter + payload + "\n", stderr="")
        with mock.patch("scripts.progress_snapshot._spawn", return_value=fake):
            lines = qa_evidence_lines("b", ["Q-1"])
        self.assertEqual([_expected_line()], lines)

    def test_no_matching_run_reports_none(self):
        runs = [
            # fixture 强制结案的合成 DEV run：status=completed ≠ done，绝不当证据
            {"id": "r-syn", "status": "completed",
             "metadata": {"wf_qa_v1": {"verdict": "fake"}}},
            # done 但无 wf_qa_v1
            {"id": "r-noqa", "status": "done", "outcome": "completed",
             "profile": "hm-verify", "ended_at": 1796601600},
        ]
        with self._patch_show({"runs": runs}):
            lines = qa_evidence_lines("b", ["Q-1"])
        self.assertEqual(["QA_EVIDENCE Q-1 none"], lines)

    def test_show_failure_emits_prog_error(self):
        with mock.patch("scripts.progress_snapshot._cli", return_value=_err("cli_exit=1")):
            lines = qa_evidence_lines("b", ["Q-1"])
        self.assertEqual(["PROG_ERROR qa_show Q-1 cli_exit=1"], lines)


class FailureAndSnapshotTests(unittest.TestCase):
    def test_list_failure_emits_prog_error_no_qa_probe(self):
        with mock.patch("scripts.progress_snapshot._cli",
                        return_value=_err("cli_timeout=240s")) as m:
            lines, qa = card_lines("b")
        self.assertEqual(["PROG_ERROR kanban_list cli_timeout=240s"], lines)
        self.assertEqual([], qa)
        self.assertEqual(1, m.call_count)  # list 失败即止，不去 show 任何卡

    def test_list_bad_shape_emits_prog_error(self):
        with mock.patch("scripts.progress_snapshot._cli", return_value=_ok({"oops": 1})):
            lines, qa = card_lines("b")
        self.assertEqual(["PROG_ERROR kanban_list bad_shape"], lines)
        self.assertEqual([], qa)

    def test_snapshot_lines_combines_board_and_qa(self):
        tasks = [{"id": "Q-1", "status": "doing", "assignee": "hm-verify"},
                 {"id": "T-1", "status": "doing", "assignee": "hm-dev"}]
        show = _valid_show()

        def fake_cli(board, sub_args):
            return _ok(show) if sub_args[0] == "show" else _ok(tasks)

        with mock.patch("scripts.progress_snapshot._cli", side_effect=fake_cli):
            lines = snapshot_lines("b")
        self.assertEqual([
            "PROG_BOARD b cards=2 qa=1",
            "CARD Q-1 doing hm-verify",
            "CARD T-1 doing hm-dev",
            _expected_line(),
        ], lines)


if __name__ == "__main__":
    unittest.main()
