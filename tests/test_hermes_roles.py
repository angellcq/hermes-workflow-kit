#!/usr/bin/env python3
"""test_hermes_roles.py — scripts/hermes_roles.py 契约测试（TDD 先行：脚本实现前先落测试）.

被测对象（尚未实现，落盘后本文件自动生效）：scripts/hermes_roles.py ——
hermes 双车道角色解析器（progress=推进车道 / review=审查车道）。两个子命令：

  python scripts/hermes_roles.py resolve --role progress|review
      纯解析：不调用 hermes 可执行、不出网。stdout 输出 JSON 单对象
      （日志一律走 stderr，保证 stdout 可被机器 json.loads）：
          {"status": ..., "args": [...], ...其余键自由}
      status 取值与退出码：
          explicit      rc=0，args=["--model", <M>, "--provider", <P>]
          inherit-main  rc=0，args=[]（review 专用：继承主车道，不传任何模型参数）
          disabled      rc 非 0（建议 2，与 dispatch-lane.sh「参数或环境错误」对齐）
          unconfigured  rc 非 0
          invalid       rc 非 0（半配置即无效：provider 有而 model 无；
                        对称地 model 有而 provider 无也算 invalid）
      判定顺序：disabled > invalid > inherit-main(review 专用) > explicit；
      全空 = unconfigured。失败态（disabled/unconfigured/invalid）stdout
      也必须给出 JSON 状态——这就是「clear status」的落点。

  python scripts/hermes_roles.py review --prompt-file <文件> --workdir <目录>
      以 [WF_HERMES, "chat", "--oneshot", "--query-file", <文件>, "--in", <目录>,
      *args] 形态调 hermes 可执行（args 即 resolve 产出的模型参数片段；
      --prompt-file 落为 --query-file，--workdir 落为 --in），退出码**原样透传**，
      stdout/stderr 透传 hermes 输出。API key（HERMES_API_KEY 等）绝不落命令行
      ——hermes 从环境变量自取密钥。

本文件同时覆盖 design 子命令的**失败关闭门**（hm-design，S3 可选文本子进程）：
design 未配置/半配置/inherit-main/disabled 与 DD 批准 HLD 闸门一律 rc=2 +
stdout JSON，绝不触网、绝不写盘（design 不支持 inherit-main，三键必须成组显式）。
成功路径与 wire 契约（合成回环端点）在 tests/test_design_runner.py。

配置键（环境变量，与 wf.env 同名等价；优先级沿用 kit 约定：环境变量 > wf.env。
测试只走环境变量注入）：
  WF_HERMES_ROLES_ENABLE      总开关，"0"=整体关闭（配置再全也是 disabled）
  WF_HERMES                   hermes 可执行路径（留空探测；测试注入假执行器）
  WF_HERMES_PROGRESS_MODEL / WF_HERMES_PROGRESS_PROVIDER    progress 显式配置
  WF_HERMES_REVIEW_MODEL      特殊值 inherit-main=继承主车道；其余值=显式模型名
  WF_HERMES_REVIEW_PROVIDER   review 显式供应商（配 inherit-main 时无意义，忽略）

隔离手段（本测试不打真模型、不出网）：
  - 每用例自建 tempfile.TemporaryDirectory；空 wf.env 写入其中并指给 WF_ENV_FILE，
    绝不读到真实 config/wf.env
  - 子进程 env 先剥光 WF_* / HERMES_*（大小写都剥）与 PYTHONPATH 再注入测试值，
    防真实环境串扰
  - WF_HERMES 恒指向假执行器（Windows=.cmd / 其他=.sh，内部用当前解释器拉起
    记录器：argv 逐调用追加 JSON 行到 fake_hermes.calls，按 FAKE_HERMES_RC 退出）。
    即使被测实现有 bug 误调 hermes，也只会打到假执行器，绝不触网
  - env 里放 HERMES_API_KEY 钓饵，断言密钥串不出现在 argv
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "hermes_roles.py"

PY = sys.executable

# 契约固定值（模型/供应商名任意，测试只看参数是否忠实透传）
MODEL = "test-model-x"
PROVIDER = "test-provider-y"
# 钓饵密钥：喂进子进程 env，断言它绝不落在 hermes 的命令行上
SECRET = "sk-secret-hermes-0123456789abcdef"

# 假 hermes 的记录器源码：把本次调用的 argv（JSON 数组，一行一次调用）追加写入
# FAKE_HERMES_RECORD，然后按 FAKE_HERMES_RC 退出（缺省 0）。
_RECORDER_SRC = (
    "import json, os, sys\n"
    "rec = os.environ['FAKE_HERMES_RECORD']\n"
    "with open(rec, 'a', encoding='utf-8') as f:\n"
    "    f.write(json.dumps(sys.argv[1:]) + '\\n')\n"
    "sys.exit(int(os.environ.get('FAKE_HERMES_RC', '0')))\n"
)


class TestHermesRolesContract(unittest.TestCase):
    """scripts/hermes_roles.py 的六条契约（细节见模块 docstring）。"""

    maxDiff = None

    def setUp(self):
        # 每用例一次性临时目录：空 wf.env + 假执行器 + 调用记录全关在里面
        self._tmpdir = tempfile.TemporaryDirectory(prefix="hermes_roles_test_")
        self.addCleanup(self._tmpdir.cleanup)
        self.tmp = Path(self._tmpdir.name)
        # 空 wf.env：被测脚本的配置加载（wf_common 默认读 WF_ENV_FILE）只会
        # 读到空配置，绝不串到真实 config/wf.env
        (self.tmp / "wf.env").write_text("", encoding="utf-8")
        self.record = self.tmp / "fake_hermes.calls"

    # ── 假执行器与环境 ────────────────────────────────────────────────

    def _make_fake_hermes(self):
        """生成假 hermes 可执行（Windows=.cmd / 其他=.sh），返回其路径。

        内部用当前解释器拉起记录器：argv 追加记到 fake_hermes.calls，
        按 FAKE_HERMES_RC 退出。批处理退出码=最后一条命令的退出码，POSIX
        用 exec 换映像——两层都忠实透传记录器的 rc。
        """
        recorder = self.tmp / "fake_hermes_recorder.py"
        recorder.write_text(_RECORDER_SRC, encoding="utf-8")
        if os.name == "nt":
            fake = self.tmp / "fake_hermes.cmd"
            # %* 原样透传参数；落 UTF-8——tempdir 与解释器路径实际均为 ASCII
            fake.write_text(f'@echo off\r\n"{PY}" "{recorder}" %*\r\n',
                            encoding="utf-8")
        else:
            fake = self.tmp / "fake_hermes.sh"
            fake.write_text(f'#!/bin/sh\nexec "{PY}" "{recorder}" "$@"\n',
                            encoding="utf-8")
            fake.chmod(0o755)
        return fake

    def _env(self, fake_hermes, **wf):
        """构造子进程环境：先剥光真实 WF_*/HERMES_*/PYTHONPATH（防串扰），再注入测试值。"""
        env = {k: v for k, v in os.environ.items()
               if not k.upper().startswith(("WF_", "HERMES_", "PYTHONPATH"))}
        env.update({
            "WF_ENV_FILE": str(self.tmp / "wf.env"),  # 隔离真实配置
            "WF_HERMES": str(fake_hermes),            # 假执行器：绝不触真模型
            "FAKE_HERMES_RECORD": str(self.record),
            "FAKE_HERMES_RC": "0",
            "HERMES_API_KEY": SECRET,                 # 钓饵密钥
            "PYTHONIOENCODING": "utf-8",
        })
        env.update(wf)
        return env

    def _run(self, args, env):
        return subprocess.run(
            [PY, str(SCRIPT), *args],
            env=env, cwd=self.tmp,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            encoding="utf-8", errors="replace", timeout=60,
        )

    def _resolve(self, env, role):
        return self._run(["resolve", "--role", role], env)

    def _resolve_json(self, env, role):
        """resolve 并解析 stdout JSON；解析失败时把两侧输出都亮出来便于排障。"""
        r = self._resolve(env, role)
        try:
            data = json.loads(r.stdout)
        except json.JSONDecodeError:
            self.fail(
                f"resolve --role {role} 的 stdout 不是合法 JSON：\n"
                f"rc={r.returncode}\nstdout={r.stdout!r}\nstderr={r.stderr!r}")
        return r, data

    def _read_first_call(self):
        lines = self.record.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1,
                         f"假 hermes 应被恰好调用一次，实记 {len(lines)} 行")
        return json.loads(lines[0])

    # ── 契约①：progress 显式 model+provider → resolve 返回 explicit + 模型参数 ──

    def test_01_explicit_progress_resolve(self):
        fake = self._make_fake_hermes()
        env = self._env(fake,
                        WF_HERMES_PROGRESS_MODEL=MODEL,
                        WF_HERMES_PROGRESS_PROVIDER=PROVIDER)
        r, data = self._resolve_json(env, "progress")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(data["status"], "explicit")
        self.assertEqual(data["args"],
                         ["--model", MODEL, "--provider", PROVIDER])
        # resolve 是纯解析：不许偷调 hermes 可执行（假执行器留下调用记录即违规）
        self.assertFalse(self.record.exists(),
                         "resolve 模式不得调用 hermes 可执行")

    # ── 契约②：review=inherit-main → 不带任何模型参数 ──────────────────

    def test_02_review_inherit_main_no_model_args(self):
        fake = self._make_fake_hermes()
        env = self._env(fake, WF_HERMES_REVIEW_MODEL="inherit-main")
        r, data = self._resolve_json(env, "review")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(data["status"], "inherit-main")
        self.assertEqual(data.get("args"), [],
                         "inherit-main 必须不产生任何模型参数")
        self.assertFalse(self.record.exists(),
                         "resolve 模式不得调用 hermes 可执行")

    # ── 契约③：disabled 与 unconfigured 都非 0 退出且 JSON 状态明确 ─────

    def test_03_disabled_and_unconfigured_nonzero_with_status(self):
        fake = self._make_fake_hermes()
        # disabled：配置齐全但总开关关闭——开关必须压过一切配置
        env = self._env(fake, WF_HERMES_ROLES_ENABLE="0",
                        WF_HERMES_PROGRESS_MODEL=MODEL,
                        WF_HERMES_PROGRESS_PROVIDER=PROVIDER)
        r, data = self._resolve_json(env, "progress")
        self.assertNotEqual(r.returncode, 0, "disabled 必须非 0 退出")
        self.assertEqual(data["status"], "disabled")
        # unconfigured：开关开着但什么都没配（progress 与 review 同责）
        env = self._env(fake)
        for role in ("progress", "review"):
            r, data = self._resolve_json(env, role)
            self.assertNotEqual(r.returncode, 0,
                                f"{role} unconfigured 必须非 0 退出")
            self.assertEqual(data["status"], "unconfigured")

    # ── 契约④：只配 provider 不配 model = 半配置，判 invalid ────────────

    def test_04_provider_without_model_is_invalid(self):
        fake = self._make_fake_hermes()
        env = self._env(fake, WF_HERMES_PROGRESS_PROVIDER=PROVIDER)
        r, data = self._resolve_json(env, "progress")
        self.assertNotEqual(r.returncode, 0, "半配置必须非 0 退出")
        self.assertEqual(data["status"], "invalid")

    # ── 契约④b：只配 model 不配 provider 同为半配置，判 invalid ─────────

    def test_04b_model_without_provider_is_invalid(self):
        # 对称回归（T-KIT-P20 dev3）：provider-only 已有契约④，这里钉死 model-only
        # 方向——两车道都要判 invalid 且 rc≠0，防止「有 model 就当 explicit」回归。
        fake = self._make_fake_hermes()
        for role, mkey in (("progress", "WF_HERMES_PROGRESS_MODEL"),
                           ("review", "WF_HERMES_REVIEW_MODEL")):
            env = self._env(fake, **{mkey: MODEL})
            r, data = self._resolve_json(env, role)
            self.assertNotEqual(
                r.returncode, 0, f"{role} model-only 半配置必须非 0 退出")
            self.assertEqual(data["status"], "invalid")

    # ── 契约⑤：review 以 chat --oneshot --query-file/--in + 显式 --model/--provider
    #    调假 hermes，密钥绝不落 argv ─────────────────────────────────

    def test_05_review_run_invokes_fake_hermes_without_leaking_keys(self):
        fake = self._make_fake_hermes()
        env = self._env(fake,
                        WF_HERMES_REVIEW_MODEL=MODEL,
                        WF_HERMES_REVIEW_PROVIDER=PROVIDER)
        infile = self.tmp / "review_in.md"
        infile.write_text("被审文本\n", encoding="utf-8")

        r = self._run(["review", "--prompt-file", str(infile),
                       "--workdir", str(self.tmp)], env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.record.exists(),
                        "假 hermes 未被调用（无调用记录）")
        argv = self._read_first_call()

        def flagval(flag):
            self.assertIn(flag, argv, f"缺少 {flag}")
            i = argv.index(flag)
            self.assertLess(i + 1, len(argv), f"{flag} 缺值")
            return argv[i + 1]

        self.assertIn("chat", argv)
        self.assertIn("--oneshot", argv)
        self.assertEqual(flagval("--query-file"), str(infile))
        self.assertEqual(flagval("--in"), str(self.tmp))
        self.assertEqual(flagval("--model"), MODEL)
        self.assertEqual(flagval("--provider"), PROVIDER)

        # API key 绝不上命令行：密钥串与 api-key 形态的 flag 都不许出现
        joined = " ".join(argv)
        self.assertNotIn(SECRET, joined, "API key 泄漏到了 hermes 命令行")
        for a in argv:
            self.assertNotIn("api-key", a.lower())
            self.assertNotIn("api_key", a.lower())

    # ── 契约②b：progress=inherit-main → rc=0 / status=inherit-main / args=[] ──

    def test_02b_progress_inherit_main_empty_args(self):
        # inherit-main 官方语义虽是 review 专用，但解析器对 progress 也必须给出
        # 一致的 clear status：rc=0、status=inherit-main、args=[]（不带任何模型参数）。
        fake = self._make_fake_hermes()
        env = self._env(fake, WF_HERMES_PROGRESS_MODEL="inherit-main")
        r, data = self._resolve_json(env, "progress")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(data["status"], "inherit-main")
        self.assertEqual(data.get("args"), [],
                         "inherit-main 必须不产生任何模型参数")
        self.assertFalse(self.record.exists(),
                         "resolve 模式不得调用 hermes 可执行")

    # ── 契约⑤b：review=disabled → run 非 0 退出且绝不调用 hermes ─────

    def test_05b_review_disabled_run_never_calls_hermes(self):
        # disabled 车道在 run 子命令同样必须短路：非 0 退出 + stdout/stderr
        # 给出 JSON 状态，假执行器零调用记录（绝不触网）。
        fake = self._make_fake_hermes()
        env = self._env(fake, WF_HERMES_REVIEW_MODEL="disabled")
        infile = self.tmp / "review_in.md"
        infile.write_text("被审文本\n", encoding="utf-8")

        r = self._run(["review", "--prompt-file", str(infile),
                       "--workdir", str(self.tmp)], env)
        self.assertNotEqual(r.returncode, 0, "review=disabled 的 run 必须非 0 退出")
        self.assertFalse(self.record.exists(),
                         "review=disabled 不得调用 hermes 可执行（假执行器零调用记录）")

    # ── 契约⑥：run 的退出码原样透传 hermes 的非 0 退出 ─────────────────

    def test_06_review_run_propagates_nonzero_exit(self):
        fake = self._make_fake_hermes()
        env = self._env(fake,
                        WF_HERMES_REVIEW_MODEL=MODEL,
                        WF_HERMES_REVIEW_PROVIDER=PROVIDER)
        env["FAKE_HERMES_RC"] = "7"
        infile = self.tmp / "review_in.md"
        infile.write_text("被审文本\n", encoding="utf-8")

        r = self._run(["review", "--prompt-file", str(infile),
                       "--workdir", str(self.tmp)], env)
        self.assertEqual(
            r.returncode, 7,
            f"hermes 退出码必须原样透传，实际 rc={r.returncode}\n"
            f"stderr={r.stderr!r}")


class TestDesignGateFailClosed(unittest.TestCase):
    """design 子命令失败关闭门（hm-design）：未配置/半配置/inherit-main/disabled
    与 DD 批准闸门必须 rc=2 + stdout JSON，绝不触网、绝不写盘。占位端点
    127.0.0.1:9（discard 口）：这些用例必须在任何网络请求之前拒绝。配置绑定
    无效（WF_ENV_FILE 指向其它 workdir）同样失败关闭，用例在
    test_design_runner.py（需真实合成端点对照）。成功路径与 wire 契约见
    tests/test_design_runner.py。"""

    maxDiff = None

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory(prefix="design_gate_test_")
        self.addCleanup(self._tmpdir.cleanup)
        self.tmp = Path(self._tmpdir.name)
        (self.tmp / "wf.env").write_text("", encoding="utf-8")
        prompt = self.tmp / "prompt.md"
        prompt.write_text("证据文本\n", encoding="utf-8")
        self.prompt = prompt

    # ── 环境与执行 ────────────────────────────────────────────────

    def _env(self, **wf):
        env = {k: v for k, v in os.environ.items()
               if not k.upper().startswith(("WF_", "HERMES_", "PYTHONPATH"))}
        env.update({"WF_ENV_FILE": str(self.tmp / "wf.env"),
                    "PYTHONIOENCODING": "utf-8"})
        env.update(wf)
        return env

    def _design_full(self, model="design-model-x"):
        """design 三键全配（端点指向 discard 口 127.0.0.1:9，即使实现有 bug
        误出网也必然连接失败——绝不触真模型）。"""
        return self._env(WF_HERMES_DESIGN_MODEL=model,
                         WF_HERMES_DESIGN_PROVIDER="design-provider-y",
                         WF_HERMES_DESIGN_BASE_URL="http://127.0.0.1:9/v1",
                         WF_HERMES_DESIGN_API_KEY="sk-gate-bait-key")

    def _run_design(self, env, stage="hld", *extra):
        args = ["design", "--stage", stage, "--prompt-file", str(self.prompt),
                "--workdir", str(self.tmp), "--draft-name", "draft.md", *extra]
        return subprocess.run([PY, str(SCRIPT), *args], env=env, cwd=self.tmp,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              encoding="utf-8", errors="replace", timeout=60)

    def _error_of(self, r):
        self.assertEqual(r.returncode, 2,
                         f"必须 rc=2：\nstdout={r.stdout!r}\nstderr={r.stderr!r}")
        try:
            data = json.loads(r.stdout)
        except json.JSONDecodeError:
            self.fail(f"design 的 stdout 不是合法 JSON：{r.stdout!r}")
        self.assertEqual(data["status"], "error")
        self.assertEqual(data["role"], "design")
        return data

    # ── 门①：三键全空 = unconfigured ─────────────────────────────

    def test_d1_unconfigured_fail_closed(self):
        r = self._run_design(self._env())
        self.assertEqual(self._error_of(r)["error"], "unconfigured")
        self.assertFalse((self.tmp / ".hermes").exists(), "绝不写盘")

    # ── 门②：半配置与 inherit-main = invalid（design 不继承主车道）──

    def test_d2_half_config_and_inherit_main_invalid(self):
        cases = [
            {"WF_HERMES_DESIGN_MODEL": "m"},                    # 只有 model
            {"WF_HERMES_DESIGN_MODEL": "m",
             "WF_HERMES_DESIGN_PROVIDER": "p"},                 # 缺 BASE_URL
            {"WF_HERMES_DESIGN_PROVIDER": "p",
             "WF_HERMES_DESIGN_BASE_URL": "http://127.0.0.1:9/v1"},  # 缺 model
        ]
        for extra in cases:
            r = self._run_design(self._env(**extra))
            self.assertEqual(self._error_of(r)["error"], "invalid",
                             f"半配置必须 invalid：{extra}")
        r = self._run_design(self._design_full(model="inherit-main"))
        self.assertEqual(self._error_of(r)["error"], "invalid",
                         "design 车道不允许 inherit-main")
        self.assertFalse((self.tmp / ".hermes").exists(), "绝不写盘")

    # ── 门③：显式关闭（总开关与 MODEL=disabled）──────────────────

    def test_d3_disabled_fail_closed(self):
        env = self._design_full()
        env["WF_HERMES_ROLES_ENABLE"] = "0"
        self.assertEqual(self._error_of(self._run_design(env))["error"],
                         "disabled")
        self.assertEqual(
            self._error_of(self._run_design(self._design_full(
                model="disabled")))["error"], "disabled")
        self.assertFalse((self.tmp / ".hermes").exists(), "绝不写盘")

    # ── 门④：DD 批准 HLD 闸门与 HLD 阶段参数互斥 ────────────────

    def test_d4_dd_approval_gate(self):
        # DD 缺批准 HLD/摘要：rc=2 不出网
        r = self._run_design(self._design_full(), stage="dd")
        self.assertEqual(self._error_of(r)["error"], "approved_hld_required")
        # HLD 阶段携带批准参数：拒绝（两参数在 HLD 无意义）。
        # 注意 stage 必须按位置传（helper 签名是 (env, stage="hld", *extra)）：
        # 若位置实参之后再以关键字传 stage，会与已按位置绑定的形参冲突，
        # Python 直接 TypeError（QA 曾在此卡住）。
        r = self._run_design(self._design_full(), "hld", "--approved-hld",
                             str(self.prompt), "--approved-hld-sha256", "a" * 64)
        self.assertEqual(self._error_of(r)["error"], "hld_rejects_approved_args")
        self.assertFalse((self.tmp / ".hermes").exists(), "绝不写盘")


if __name__ == "__main__":
    unittest.main(verbosity=2)
