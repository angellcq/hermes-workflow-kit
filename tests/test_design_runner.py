#!/usr/bin/env python3
"""test_design_runner.py — hm-design 设计草稿子进程契约测试（合成回环端点，绝不触真模型）.

被测对象：scripts/hermes_roles.py 的 design 子命令 + scripts/design_runner.py。
端点是本进程内起的一次性 ThreadingHTTPServer（http://127.0.0.1:<随机端口>/v1），
逐请求把 path / Authorization 头 / 请求体 JSON 追加记录到 endpoint.calls，再按
server.mode 回放一份 OpenAI 兼容响应——「真走网络栈、假对端」，断言的是线上
契约而不是内部函数。全部流量只到 127.0.0.1 随机端口，绝无外部测试、绝无
exploit 载荷（坏响应用固定无害字节）。

契约（对应 design_runner.py docstring，全部 rc≠0 的路径必须零草稿落盘）：
  ① 成功（HLD/DD）：rc=0；stdout 一行 JSON（status=ok, role/stage/model/draft/
     input_sha256/output_sha256/approval_sha256）；草稿独占创建于
     <workdir>/.hermes/design-drafts/<name>；**线上请求体键集合 == {model,
     messages}**——tools/tool_choice/functions/function_call/stream 一个都不许
     出现在 wire 上；messages[0].content 是 build_model_input 的确定性组合
     输入（镜像 helper compose_model_input 逐字节断言）：HLD = stage 标记 +
     prompt 原文；DD 另加批准摘要行 + 已通过摘要校验的 HLD 字节解码为 UTF-8
     的原文（定界标记包裹）；input_sha256 == 组合输入的 sha256（绑定的是真实
     线上输入，不只是 prompt）；Authorization: Bearer <key>。
  ② DD 闸门：--approved-hld + --approved-hld-sha256 必须齐全且摘要逐位相符，
     不符/缺失在任何网络请求之前拒绝（端点零请求）；HLD 阶段携带批准参数
     直接拒绝。
  ③ 失败关闭：三键（WF_HERMES_DESIGN_MODEL/PROVIDER/BASE_URL）全空=
     unconfigured、半配置=invalid、MODEL=disabled 或总开关关闭=disabled、
     inherit-main=invalid（design 不允许继承主车道）、缺 key=missing_api_key
     ——全部 rc=2 且端点零请求。
  ④ 响应拒收：非法 JSON / 缺 choices / 空 content → malformed/empty 拒收；
     message 带 tool_calls/function_call → unexpected_tool_call；
     finish_reason=length → non_stop_finish（具体值不进错误详情）；
     302 重定向 → 不跟随（http_error_302）且端点只见一次请求；204 非 200 →
     http_error_204。以上全部零草稿。
  ⑤ 草稿名与落盘：../、子目录、反斜杠、无扩展名、非 .md、.md、"."/".." 一律
     拒绝且零请求（名字校验在出网前）；目标已存在绝不覆盖；drafts 目录是
     符号链接时拒绝发布；.hermes 是普通文件时拒绝且零请求——目的地预检全部
     在出网前完成且不创建任何东西。
  ⑥ 密钥纪律：密钥串出现在 wire 的 Authorization 头里，但绝不落在 stdout
     JSON / stderr 日志 / 草稿文件里。WF_HERMES_DESIGN_KEY_FILE 相对路径按
     --workdir 解析。
  ⑦ 角色回归：resolve 既有两角色契约不受 design 改动影响（review 未配置仍
     unconfigured；resolve --role design 被 argparse choices 拒绝）。
  ⑧ 防御性正常要求（全部合成回环）：
     - 组合输入总量受上限约束：超界 → input_oversized，零请求
     - 项目配置源绑定（design 专用）：显式 WF_ENV_FILE 必须位于 --workdir
       项目内——外来 wf.env 即使配齐三键也判 config_binding_invalid，套件
       安装树内的路径同样拒绝；未显式设置时缺省读
       <workdir>/.hermes/config/wf.env（绝不静默回落套件级/其它项目的
       配置）；workdir 内缺失文件沿用 wf_common 语义 → unconfigured；
       缺省与显式路径都做 realpath 包含校验：经项目内符号链接解析到项目外
       一律 config_binding_invalid（平台允许建链接才可测，否则跳过）；
       design 派发先于主流程套件级 load_config()：未绑定的外来配置在任何
       读取之前先判绑定无效（非法 UTF-8 毒饵配置绝不曾被打开——先读后拒
       会当场裸 traceback）
     - 回环端点直连传输：环境代理指向本进程「一收就断」的黑洞端口仍成功
     - 网络异常脱敏：坏状态行只报 network_error，原文不进 stdout/stderr
     - 端点非法（非回环 http / 非 http(s) scheme / userinfo / query /
       fragment / 缺主机名）出网前拒绝；超时配置非法拒绝；workdir 不存在拒绝
     - publish_draft 写失败不留半截草稿（进程内直测）
  ⑨ short 路线（T-PRD-ROUTE）：--stage short 必须携带 --approved-prd +
     --approved-prd-sha256（摘要逐位相符才放行，出网前拒绝）；组合输入绑
     定批准 PRD 摘要行 + 定界标记包裹的 PRD 原文（独立非信数据段）；
     approval_sha256 绑定进 stdout；跨阶段携带批准参数一律拒绝。

隔离手段（与 test_hermes_roles 同源）：每用例自建 tempfile.TemporaryDirectory；
空 wf.env 指给 WF_ENV_FILE；子进程 env 先剥光 WF_*/HERMES_*/PYTHONPATH 再注入。
"""
from __future__ import annotations

import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "hermes_roles.py"

PY = sys.executable

MODEL = "design-model-x"
PROVIDER = "design-provider-y"
SECRET = "sk-design-secret-0123456789abcdef"
FILE_KEY = "sk-file-key-fedcba9876543210"
CONTENT = "# HLD 草稿（合成回环端点返回的纯文本）\n\n- 组件 A\n- 接口 B\n"
PROMPT_TEXT = "以下为 PRD 证据（有界文本）：……\n请输出 HLD 草稿。\n"


def compose_model_input(stage, prompt_text, approved_text="", approval_digest=""):
    """线上契约镜像：与 design_runner.build_model_input 的组合形态逐字节一致。

    这里刻意在测试侧独立复写组合规则——wire 上看得到什么就断言什么；实现若
    漂移必须显式改这里（契约测试的落点），而不是 import 实现自证。"""
    lines = [f"[hm-design stage={stage}]"]
    if stage == "dd":
        lines.append(f"[approved_hld_sha256={approval_digest}]")
    elif stage == "short":
        lines.append(f"[approved_prd_sha256={approval_digest}]")
    lines.append("")
    lines.append(prompt_text)
    if stage == "dd":
        lines += ["", "<!-- approved-hld:begin -->", approved_text,
                  "<!-- approved-hld:end -->"]
    elif stage == "short":
        lines += ["", "<!-- approved-prd:begin -->", approved_text,
                  "<!-- approved-prd:end -->"]
    return "\n".join(lines)


def _ok_response(content=CONTENT):
    return {"id": "chatcmpl-test", "object": "chat.completion", "model": MODEL,
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": content}}]}


class _FakeHandler(BaseHTTPRequestHandler):
    """逐请求记录 + 按 server.mode 回放。mode：ok / badjson / nochoices /
    empty / tool / function / length / redirect / nocontent / badstatus"""

    protocol_version = "HTTP/1.1"

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        rec = {"path": self.path,
               "authorization": self.headers.get("Authorization") or ""}
        try:
            rec["body"] = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            rec["body_raw"] = raw.decode("utf-8", "replace")
        with open(self.server.record_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

        mode = self.server.mode
        if mode == "redirect":
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:9/evil")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if mode == "nocontent":  # 2xx 但非 200：必须拒绝
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if mode == "badstatus":  # 非 HTTP 响应行：网络异常必须脱敏
            self.wfile.write(b"NOT-HTTP\r\n")
            self.close_connection = True
            return
        if mode == "badjson":
            payload = "<<<这不是 JSON>>>".encode("utf-8")
        elif mode == "nochoices":
            payload = json.dumps({"object": "chat.completion"}).encode("utf-8")
        elif mode == "empty":
            payload = json.dumps(_ok_response("")).encode("utf-8")
        elif mode == "tool":
            r = _ok_response()
            r["choices"][0]["message"]["tool_calls"] = [
                {"id": "call_1", "type": "function",
                 "function": {"name": "f", "arguments": "{}"}}]
            payload = json.dumps(r).encode("utf-8")
        elif mode == "function":
            r = _ok_response()
            r["choices"][0]["message"]["function_call"] = {
                "name": "f", "arguments": "{}"}
            payload = json.dumps(r).encode("utf-8")
        elif mode == "length":
            r = _ok_response()
            r["choices"][0]["finish_reason"] = "length"
            payload = json.dumps(r).encode("utf-8")
        else:  # ok
            payload = json.dumps(_ok_response(), ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):  # 静默
        pass


class TestDesignRunnerContract(unittest.TestCase):
    """design 子命令的线上契约（细节见模块 docstring）。"""

    maxDiff = None

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory(prefix="design_runner_test_")
        self.addCleanup(self._tmpdir.cleanup)
        self.tmp = Path(self._tmpdir.name)
        (self.tmp / "wf.env").write_text("", encoding="utf-8")
        # 合成回环端点：随机端口、逐请求留痕
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeHandler)
        self.server.mode = "ok"
        self.server.record_path = str(self.tmp / "endpoint.calls")
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever,
                         kwargs={"poll_interval": 0.05}, daemon=True).start()

    # ── 夹具与环境 ────────────────────────────────────────────────

    def _base_url(self):
        return f"http://127.0.0.1:{self.server.server_port}/v1"

    def _env(self, **wf):
        env = {k: v for k, v in os.environ.items()
               if not k.upper().startswith(("WF_", "HERMES_", "PYTHONPATH"))}
        env.update({
            "WF_ENV_FILE": str(self.tmp / "wf.env"),   # 隔离真实配置
            "PYTHONIOENCODING": "utf-8",
        })
        env.update(wf)
        return env

    def _full_env(self, **extra):
        wf = {"WF_HERMES_DESIGN_MODEL": MODEL,
              "WF_HERMES_DESIGN_PROVIDER": PROVIDER,
              "WF_HERMES_DESIGN_BASE_URL": self._base_url(),
              "WF_HERMES_DESIGN_API_KEY": SECRET}
        wf.update(extra)
        return self._env(**wf)

    def _write_prompt(self, name="prompt.md", text=PROMPT_TEXT):
        p = self.tmp / name
        p.write_text(text, encoding="utf-8")
        return p

    def _run(self, args, env):
        return subprocess.run(
            [PY, str(SCRIPT), "design", *args],
            env=env, cwd=self.tmp,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            encoding="utf-8", errors="replace", timeout=60,
        )

    def _design_args(self, stage="hld", draft="draft-hld.md", prompt=None):
        if prompt is None:
            prompt = self._write_prompt()
        return ["--stage", stage, "--prompt-file", str(prompt),
                "--workdir", str(self.tmp), "--draft-name", draft]

    def _json(self, r, expect_rc=0):
        try:
            data = json.loads(r.stdout)
        except json.JSONDecodeError:
            self.fail(f"stdout 不是合法 JSON：\nrc={r.returncode}\n"
                      f"stdout={r.stdout!r}\nstderr={r.stderr!r}")
        if expect_rc == 0:
            self.assertEqual(r.returncode, 0, r.stderr)
        else:
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertEqual(data.get("status"), "error")
        return data

    def _requests(self):
        """端点收到的请求列表（无请求 → 空列表）。"""
        p = Path(self.server.record_path)
        if not p.exists():
            return []
        return [json.loads(line) for line in
                p.read_text(encoding="utf-8").splitlines() if line.strip()]

    def _draft_path(self, name):
        return self.tmp / ".hermes" / "design-drafts" / name

    def _assert_no_request(self):
        self.assertEqual(self._requests(), [], "端点不应收到任何请求")

    def _assert_no_draft(self, name="draft-hld.md"):
        self.assertFalse(self._draft_path(name).exists(), "不应有草稿落盘")

    # ── 契约①：HLD 成功——真走网络栈，wire 上零工具字段 ───────────

    def test_01_hld_success_wire_has_zero_tool_fields(self):
        prompt = self._write_prompt()
        r = self._run(self._design_args(prompt=prompt), self._full_env())
        data = self._json(r)
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["role"], "design")
        self.assertEqual(data["stage"], "hld")
        self.assertEqual(data["model"], MODEL)
        self.assertEqual(data["provider"], PROVIDER)
        self.assertEqual(data["draft"], ".hermes/design-drafts/draft-hld.md")
        self.assertIsNone(data["approval_sha256"])
        out_sha = hashlib.sha256(CONTENT.encode("utf-8")).hexdigest()
        self.assertEqual(data["output_sha256"], out_sha)
        # 草稿独占创建且内容=模型纯文本
        draft = self._draft_path("draft-hld.md")
        self.assertTrue(draft.is_file())
        self.assertEqual(draft.read_text(encoding="utf-8"), CONTENT)
        # 字节保真（Windows 回归）：磁盘原始字节必须与 CONTENT 的 UTF-8 字节
        # 逐位一致——os.open 缺文本模式会把 LF 翻译成 CRLF，草稿字节漂移后
        # output_sha256（按 content 字节计算）就不再是磁盘文件的真实摘要。
        # read_text 的通用换行翻译会洗掉 \r，必须用 read_bytes 断言。
        draft_raw = draft.read_bytes()
        self.assertEqual(draft_raw, CONTENT.encode("utf-8"),
                         "草稿磁盘字节必须与 CONTENT UTF-8 字节逐位一致")
        self.assertEqual(
            data["output_sha256"],
            hashlib.sha256(draft_raw).hexdigest(),
            "output_sha256 必须等于草稿磁盘原始字节的 sha256")

        # wire 断言：恰好一次请求；请求体键集合 == {model, messages}
        reqs = self._requests()
        self.assertEqual(len(reqs), 1, "必须恰好一次非流式请求（无重试）")
        req = reqs[0]
        self.assertTrue(req["path"].endswith("/chat/completions"))
        body = req["body"]
        self.assertEqual(set(body.keys()), {"model", "messages"},
                         f"请求体只允许 model/messages，实际键：{sorted(body.keys())}")
        self.assertNotIn("tools", body)
        self.assertNotIn("tool_choice", body)
        self.assertNotIn("functions", body)
        self.assertNotIn("function_call", body)
        self.assertNotIn("stream", body)
        self.assertEqual(body["model"], MODEL)
        # messages[0].content = 组合输入（stage 标记 + prompt 原文），逐字节断言。
        # 期望输入必须取磁盘**原始字节**解码：Windows 文本模式写入会把 \n
        # 落盘为 \r\n，runner 按字节忠实读取、绝不做换行归一；read_text 的
        # 通用换行翻译会把 \r\n 洗回 \n，测不出字节级契约。
        prompt_text = prompt.read_bytes().decode("utf-8")
        expected_input = compose_model_input("hld", prompt_text)
        self.assertEqual(body["messages"],
                         [{"role": "user", "content": expected_input}])
        # input_sha256 绑定的是真实线上输入（组合输入），不是仅 prompt
        self.assertEqual(
            data["input_sha256"],
            hashlib.sha256(expected_input.encode("utf-8")).hexdigest())
        self.assertEqual(req["authorization"], "Bearer " + SECRET)

    # ── 密钥纪律：key 只上 wire 的 Authorization 头 ───────────────

    def test_02_secret_never_in_output_or_draft(self):
        r = self._run(self._design_args(), self._full_env())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(SECRET, r.stdout, "密钥泄漏进 stdout JSON")
        self.assertNotIn(SECRET, r.stderr, "密钥泄漏进 stderr 日志")
        draft = self._draft_path("draft-hld.md")
        self.assertNotIn(SECRET, draft.read_text(encoding="utf-8"))

    # ── 契约①/②：DD 成功——批准 HLD 摘要相符才放行，且绑定进输入 ──

    def test_03_dd_success_with_approved_hld(self):
        hld_text = "# 已批准的 HLD\n\n- 架构 A\n"
        approved = self.tmp / "HLD_approved.md"
        approved.write_text(hld_text, encoding="utf-8")
        # 摘要与模型输入绑定的是磁盘**原始字节**：Windows 文本模式写入会把
        # \n 落盘为 \r\n，期望的 HLD 原文必须用 read_bytes().decode 还原
        # 同一份字节（与摘要校验通过、进入模型输入的那份完全一致）
        hld_raw = approved.read_bytes().decode("utf-8")
        sha = hashlib.sha256(approved.read_bytes()).hexdigest()
        prompt = self._write_prompt()
        args = self._design_args(stage="dd", draft="draft-dd.md", prompt=prompt)
        r = self._run(args + ["--approved-hld", str(approved),
                              "--approved-hld-sha256", sha.upper()],
                      self._full_env())
        data = self._json(r)
        self.assertEqual(data["stage"], "dd")
        self.assertEqual(data["approval_sha256"], sha.lower())
        self.assertEqual(self._draft_path("draft-dd.md").read_text(
            encoding="utf-8"), CONTENT)
        reqs = self._requests()
        self.assertEqual(len(reqs), 1)
        self.assertEqual(set(reqs[0]["body"].keys()), {"model", "messages"})
        # DD 模型输入绑定：摘要行 + 摘要校验通过的那份 HLD 字节解码出的原文
        # （prompt 与 HLD 都取磁盘原始字节解码，见上——绝不假设 \n 落盘不变）
        expected_input = compose_model_input(
            "dd", prompt.read_bytes().decode("utf-8"), hld_raw, sha.lower())
        self.assertEqual(reqs[0]["body"]["messages"],
                         [{"role": "user", "content": expected_input}])
        self.assertEqual(
            data["input_sha256"],
            hashlib.sha256(expected_input.encode("utf-8")).hexdigest())
        # 摘要与 HLD 原文都必须真实出现在线上输入里
        self.assertIn(f"[approved_hld_sha256={sha.lower()}]", expected_input)
        self.assertIn(hld_raw, expected_input)

    def test_04_dd_wrong_sha_refused_before_network(self):
        approved = self.tmp / "HLD_approved.md"
        approved.write_text("# 已批准的 HLD\n", encoding="utf-8")
        bad = "0" * 64
        args = self._design_args(stage="dd")
        r = self._run(args + ["--approved-hld", str(approved),
                              "--approved-hld-sha256", bad], self._full_env())
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "approved_hld_sha_mismatch")
        self._assert_no_request()
        self._assert_no_draft("draft-hld.md")

    def test_05_dd_missing_approved_args_refused(self):
        # 两者都缺
        r = self._run(self._design_args(stage="dd"), self._full_env())
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "approved_hld_required")
        # 只给文件不给摘要
        approved = self.tmp / "HLD_approved.md"
        approved.write_text("x", encoding="utf-8")
        r = self._run(self._design_args(stage="dd")
                      + ["--approved-hld", str(approved)], self._full_env())
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "approved_hld_sha_required")
        # 只给摘要不给文件
        r = self._run(self._design_args(stage="dd")
                      + ["--approved-hld-sha256", "a" * 64], self._full_env())
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "approved_hld_required")
        self._assert_no_request()

    def test_06_hld_stage_rejects_approved_args(self):
        approved = self.tmp / "HLD_approved.md"
        approved.write_text("x", encoding="utf-8")
        r = self._run(self._design_args(stage="hld")
                      + ["--approved-hld", str(approved),
                         "--approved-hld-sha256", "a" * 64], self._full_env())
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "hld_rejects_approved_args")
        self._assert_no_request()

    # ── 契约③：失败关闭——配置/密钥问题零请求 ────────────────────

    def test_07_unconfigured_fail_closed(self):
        r = self._run(self._design_args(), self._env())
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "unconfigured")
        self._assert_no_request()

    def test_08_half_config_is_invalid(self):
        cases = [
            {"WF_HERMES_DESIGN_MODEL": MODEL},                       # 只有 model
            {"WF_HERMES_DESIGN_MODEL": MODEL,
             "WF_HERMES_DESIGN_PROVIDER": PROVIDER},                 # 缺 BASE_URL
            {"WF_HERMES_DESIGN_PROVIDER": PROVIDER,
             "WF_HERMES_DESIGN_BASE_URL": self._base_url()},         # 缺 model
        ]
        for extra in cases:
            r = self._run(self._design_args(), self._env(**extra))
            data = self._json(r, expect_rc=2)
            self.assertEqual(data["error"], "invalid", f"半配置必须 invalid：{extra}")
        self._assert_no_request()

    def test_09_disabled_and_inherit_main_fail_closed(self):
        base = {"WF_HERMES_DESIGN_MODEL": MODEL,
                "WF_HERMES_DESIGN_PROVIDER": PROVIDER,
                "WF_HERMES_DESIGN_BASE_URL": self._base_url()}
        # MODEL=disabled：显式关闭
        env = self._env(**{**base, "WF_HERMES_DESIGN_MODEL": "disabled"})
        r = self._run(self._design_args(), env)
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "disabled")
        # 总开关关闭：配置再全也 disabled
        env = self._env(**{**base, "WF_HERMES_ROLES_ENABLE": "0"})
        r = self._run(self._design_args(), env)
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "disabled")
        # design 不支持 inherit-main：判 invalid（失败关闭）
        env = self._env(**{**base, "WF_HERMES_DESIGN_MODEL": "inherit-main"})
        r = self._run(self._design_args(), env)
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "invalid")
        self._assert_no_request()

    def test_10_absent_key_no_request(self):
        env = self._env(WF_HERMES_DESIGN_MODEL=MODEL,
                        WF_HERMES_DESIGN_PROVIDER=PROVIDER,
                        WF_HERMES_DESIGN_BASE_URL=self._base_url())
        r = self._run(self._design_args(), env)
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "missing_api_key")
        self._assert_no_request()

    def test_11_key_file_relative_to_workdir(self):
        key_file = self.tmp / "secrets" / "design.key"
        key_file.parent.mkdir()
        key_file.write_text(FILE_KEY + "\n", encoding="utf-8")
        env = self._env(WF_HERMES_DESIGN_MODEL=MODEL,
                        WF_HERMES_DESIGN_PROVIDER=PROVIDER,
                        WF_HERMES_DESIGN_BASE_URL=self._base_url(),
                        WF_HERMES_DESIGN_KEY_FILE="secrets/design.key")
        r = self._run(self._design_args(), env)
        data = self._json(r)
        self.assertEqual(data["status"], "ok")
        reqs = self._requests()
        self.assertEqual(len(reqs), 1)
        self.assertEqual(reqs[0]["authorization"], "Bearer " + FILE_KEY)
        # 密钥（文件形态）同样绝不进输出
        self.assertNotIn(FILE_KEY, r.stdout)
        self.assertNotIn(FILE_KEY, r.stderr)

    # ── 契约④：响应拒收（请求已发生，草稿绝不落盘）──────────────

    def _refusal_case(self, mode, expect_error):
        # 端点请求日志按调用累计（同一用例会连续多次 _refusal_case），
        # 「恰好一次」必须按本次调用的**增量**断言，不能用绝对计数
        before = len(self._requests())
        self.server.mode = mode
        r = self._run(self._design_args(), self._full_env())
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], expect_error,
                         f"mode={mode}: 期望 {expect_error}，实际 {data['error']}")
        self.assertEqual(len(self._requests()), before + 1,
                         "本次调用应恰好一次请求（无重试）")
        self._assert_no_draft()

    def test_12_malformed_response_refused(self):
        self._refusal_case("badjson", "malformed_response")
        self._refusal_case("nochoices", "malformed_response")
        self._refusal_case("empty", "empty_content")

    def test_13_unexpected_tool_call_refused(self):
        self._refusal_case("tool", "unexpected_tool_call")
        self._refusal_case("function", "unexpected_tool_call")

    def test_14_non_stop_finish_refused(self):
        self.server.mode = "length"
        r = self._run(self._design_args(), self._full_env())
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "non_stop_finish")
        # 错误详情固定脱敏：finish_reason 具体值（length）不进任何输出
        self.assertNotIn("length", data.get("detail", ""),
                         "finish_reason 具体值不得出现在错误详情")
        self.assertNotIn("length", r.stderr)
        self.assertEqual(len(self._requests()), 1)
        self._assert_no_draft()

    def test_15_redirect_not_followed(self):
        self._refusal_case("redirect", "http_error_302")
        self.assertEqual(len(self._requests()), 1, "重定向不得被跟随（无第二次请求）")

    def test_16_http_status_must_be_exactly_200(self):
        self._refusal_case("nocontent", "http_error_204")

    def test_17_network_error_sanitized(self):
        # 坏状态行：预期内的网络失败 → JSON rc=2 network_error，原文脱敏
        self.server.mode = "badstatus"
        r = self._run(self._design_args(), self._full_env())
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "network_error")
        self.assertEqual(len(self._requests()), 1, "请求应恰好一次（无重试）")
        self._assert_no_draft()
        self.assertNotIn("NOT-HTTP", data.get("detail", ""),
                         "网络异常原因文本不得出现在错误详情")
        self.assertNotIn("NOT-HTTP", r.stdout)
        self.assertNotIn("NOT-HTTP", r.stderr)

    # ── 契约⑤：草稿名与落盘边界（预检在出网前、不创建任何东西）───

    def test_18_invalid_draft_names_refused(self):
        for bad in ("../escape.md", "sub/dir.md", "sub\\dir.md",
                    "no_ext", "wrong.txt", ".md", ".", ".."):
            r = self._run(self._design_args(draft=bad), self._full_env())
            data = self._json(r, expect_rc=2)
            self.assertEqual(data["error"], "invalid_draft_name",
                             f"草稿名 {bad!r} 应拒绝，实际 {data['error']}")
        self._assert_no_request()
        self.assertFalse((self.tmp / "escape.md").exists())

    def test_19_existing_target_never_overwritten_and_no_request(self):
        drafts = self.tmp / ".hermes" / "design-drafts"
        drafts.mkdir(parents=True)
        target = drafts / "draft-hld.md"
        target.write_text("旧草稿，绝不覆盖\n", encoding="utf-8")
        r = self._run(self._design_args(), self._full_env())
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "existing_target")
        self.assertEqual(target.read_text(encoding="utf-8"),
                         "旧草稿，绝不覆盖\n")
        # 出网前目的地预检：已存在 → 零请求
        self._assert_no_request()

    def test_20_symlink_drafts_dir_refused(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        hermes = self.tmp / ".hermes"
        hermes.mkdir()
        link = hermes / "design-drafts"
        try:
            os.symlink(outside, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("本环境不支持创建符号链接")
        r = self._run(self._design_args(), self._full_env())
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "draft_path_escape")
        self.assertEqual(list(outside.iterdir()), [], "符号链接外目录必须零写入")
        self._assert_no_request()

    def test_21_hermes_file_not_dir_refused_before_request(self):
        # 目录健全性预检：.hermes 是普通文件 → 拒绝且零请求，绝不创建/改写
        (self.tmp / ".hermes").write_text("not a dir\n", encoding="utf-8")
        r = self._run(self._design_args(), self._full_env())
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "draft_path_escape")
        self.assertTrue((self.tmp / ".hermes").is_file(), "预检绝不创建任何东西")
        self.assertFalse((self.tmp / ".hermes" / "design-drafts").exists())
        self._assert_no_request()
        self._assert_no_draft()

    # ── 契约⑧：防御性正常要求（合成回环，绝无外部测试）───────────

    def test_22_total_input_bounded_before_network(self):
        # 组合输入（stage 标记 + prompt + 摘要行 + HLD 全文）超上限 → 零请求
        prompt = self._write_prompt("big-prompt.md", "p" * 900_000)
        approved = self.tmp / "HLD_big.md"
        approved.write_text("x" * 1_600_000, encoding="utf-8")
        sha = hashlib.sha256(approved.read_bytes()).hexdigest()
        args = ["--stage", "dd", "--prompt-file", str(prompt),
                "--workdir", str(self.tmp), "--draft-name", "big.md",
                "--approved-hld", str(approved), "--approved-hld-sha256", sha]
        r = self._run(args, self._full_env())
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "input_oversized")
        self._assert_no_request()
        self._assert_no_draft("big.md")

    def test_23_config_binding_foreign_workdir_rejected(self):
        # WF_ENV_FILE 显式指向另一「项目」：即使外来配置把三键配齐，也必须
        # 判 config_binding_invalid，绝不静默读其它 workdir 的配置出网
        with tempfile.TemporaryDirectory(prefix="design_binding_other_") as other:
            foreign = Path(other) / "wf.env"
            foreign.write_text(
                f"WF_HERMES_DESIGN_MODEL={MODEL}\n"
                f"WF_HERMES_DESIGN_PROVIDER={PROVIDER}\n"
                f"WF_HERMES_DESIGN_BASE_URL={self._base_url()}\n",
                encoding="utf-8")
            env = self._env(WF_ENV_FILE=str(foreign),
                            WF_HERMES_DESIGN_API_KEY=SECRET)
            r = self._run(self._design_args(), env)
            data = self._json(r, expect_rc=2)
            self.assertEqual(data["error"], "config_binding_invalid")
        self._assert_no_request()
        self._assert_no_draft()

    def test_24_config_file_missing_inside_workdir_is_unconfigured(self):
        # workdir 内配置文件缺失：沿用 wf_common 语义（缺失=空配置）→
        # 失败关闭为 unconfigured（仍零请求），而非 binding 错误
        env = self._env(WF_ENV_FILE=str(self.tmp / "no-such" / "wf.env"))
        r = self._run(self._design_args(), env)
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "unconfigured")
        self._assert_no_request()

    def test_24b_default_config_source_is_project_wf_env(self):
        # 缺省（不设 WF_ENV_FILE）时 design 必须读 --workdir 项目自身的
        # <workdir>/.hermes/config/wf.env：三键只写进项目配置也能成功——
        # 反证实现没有静默回落套件级缺省（本测试从套件源目录发起调用，
        # 套件级 wf.env 没有这些键；回落即 unconfigured rc=2）
        proj_cfg = self.tmp / ".hermes" / "config" / "wf.env"
        proj_cfg.parent.mkdir(parents=True)
        proj_cfg.write_text(
            f"WF_HERMES_DESIGN_MODEL={MODEL}\n"
            f"WF_HERMES_DESIGN_PROVIDER={PROVIDER}\n"
            f"WF_HERMES_DESIGN_BASE_URL={self._base_url()}\n",
            encoding="utf-8")
        # 不设 WF_ENV_FILE：真实环境变量仍可注入 key（优先级 环境变量 > wf.env）
        env = {k: v for k, v in os.environ.items()
               if not k.upper().startswith(("WF_", "HERMES_", "PYTHONPATH"))}
        env.update({"PYTHONIOENCODING": "utf-8",
                    "WF_HERMES_DESIGN_API_KEY": SECRET})
        r = self._run(self._design_args(), env)
        data = self._json(r)
        self.assertEqual(data["status"], "ok")
        self.assertEqual(len(self._requests()), 1)
        self.assertTrue(self._draft_path("draft-hld.md").is_file())

    def test_24c_kit_tree_env_file_rejected(self):
        # 旧版放行「套件安装树内」的 WF_ENV_FILE；现契约只认项目内配置：
        # 显式指向套件安装树（scripts/ 上一级）→ config_binding_invalid。
        # 校验只看路径归属、在任何读取之前发生——套件配置不被打开。
        env = self._env(WF_ENV_FILE=str(ROOT / "config" / "wf.env"),
                        WF_HERMES_DESIGN_API_KEY=SECRET)
        r = self._run(self._design_args(), env)
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "config_binding_invalid")
        self._assert_no_request()
        self._assert_no_draft()

    def test_24d_design_never_prereads_unbound_config(self):
        # design 派发必须先于主流程的套件级 load_config()：WF_ENV_FILE 指向
        # 项目外的「未绑定」配置时，正确行为是在任何读取之前判
        # config_binding_invalid。用字节毒饵（非法 UTF-8）把「先读后拒」
        # 变成可观测失败：若实现退回先无条件读一遍再派发，主流程读这份
        # 配置会当场 UnicodeDecodeError（load_config 只兜 OSError）→ 裸
        # traceback rc=1；正确实现绝不打开它，干净 JSON rc=2。
        with tempfile.TemporaryDirectory(prefix="design_binding_unbound_") as other:
            poison = Path(other) / "wf.env"
            poison.write_bytes(b"\xff\xfe not-utf8 \xff\n")
            env = self._env(WF_ENV_FILE=str(poison))
            r = self._run(self._design_args(), env)
            data = self._json(r, expect_rc=2)
            self.assertEqual(data["error"], "config_binding_invalid")
        self.assertNotIn("Traceback", r.stderr,
                         "绑定校验必须先于任何配置读取（出现 traceback = 先读后拒）")
        self._assert_no_request()
        self._assert_no_draft()

    def test_24e_default_config_symlink_escape_rejected(self):
        # 缺省配置源同样做 realpath 包含校验：<workdir>/.hermes/config/wf.env
        # 是符号链接、解析到项目外时，读的仍是别的项目的配置 → 即使外来
        # 配置三键齐全也判 config_binding_invalid（平台不允许建链接则跳过）
        with tempfile.TemporaryDirectory(prefix="design_binding_out_") as other:
            outside_wf = Path(other) / "wf.env"
            outside_wf.write_text(
                f"WF_HERMES_DESIGN_MODEL={MODEL}\n"
                f"WF_HERMES_DESIGN_PROVIDER={PROVIDER}\n"
                f"WF_HERMES_DESIGN_BASE_URL={self._base_url()}\n",
                encoding="utf-8")
            cfg_dir = self.tmp / ".hermes" / "config"
            cfg_dir.mkdir(parents=True)
            link = cfg_dir / "wf.env"
            try:
                os.symlink(outside_wf, link)
            except (OSError, NotImplementedError):
                self.skipTest("本环境不支持创建符号链接")
            # 不设 WF_ENV_FILE：走缺省路径；key 只走真实环境变量。
            # 外来配置若被静默读取，三键齐全会直接成功——拒绝即证明没读。
            env = {k: v for k, v in os.environ.items()
                   if not k.upper().startswith(("WF_", "HERMES_", "PYTHONPATH"))}
            env.update({"PYTHONIOENCODING": "utf-8",
                        "WF_HERMES_DESIGN_API_KEY": SECRET})
            r = self._run(self._design_args(), env)
            data = self._json(r, expect_rc=2)
            self.assertEqual(data["error"], "config_binding_invalid")
        self._assert_no_request()
        self._assert_no_draft()

    def test_24f_explicit_env_file_symlink_escape_rejected(self):
        # 显式 WF_ENV_FILE 用项目内的符号链接指到项目外：realpath 解析出
        # 项目外同样 config_binding_invalid（平台不允许建链接则跳过）
        with tempfile.TemporaryDirectory(prefix="design_binding_out_") as other:
            outside_wf = Path(other) / "wf.env"
            outside_wf.write_text(
                f"WF_HERMES_DESIGN_MODEL={MODEL}\n"
                f"WF_HERMES_DESIGN_PROVIDER={PROVIDER}\n"
                f"WF_HERMES_DESIGN_BASE_URL={self._base_url()}\n",
                encoding="utf-8")
            link = self.tmp / "proj-wf.env"
            try:
                os.symlink(outside_wf, link)
            except (OSError, NotImplementedError):
                self.skipTest("本环境不支持创建符号链接")
            env = self._env(WF_ENV_FILE=str(link),
                            WF_HERMES_DESIGN_API_KEY=SECRET)
            r = self._run(self._design_args(), env)
            data = self._json(r, expect_rc=2)
            self.assertEqual(data["error"], "config_binding_invalid")
        self._assert_no_request()
        self._assert_no_draft()

    def test_25_loopback_direct_transport_bypasses_proxy(self):
        # 环境代理指向本进程「一收就断」黑洞端口：直连传输必须绕开它，
        # 请求直达合成回环端点并成功
        killer = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        killer.bind(("127.0.0.1", 0))
        killer.listen(16)

        def _refuse():
            while True:
                try:
                    conn, _addr = killer.accept()
                    conn.close()
                except OSError:
                    return

        threading.Thread(target=_refuse, daemon=True).start()
        self.addCleanup(killer.close)
        blackhole = f"http://127.0.0.1:{killer.getsockname()[1]}"
        env = self._full_env()
        for var in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
            env[var] = blackhole
        env["no_proxy"] = ""
        env["NO_PROXY"] = ""
        r = self._run(self._design_args(), env)
        data = self._json(r)  # rc=0：直连成功；若误走代理则必然 rc=2
        self.assertEqual(data["status"], "ok")
        self.assertEqual(len(self._requests()), 1)

    def test_26_endpoint_validation_fail_closed(self):
        cases = {
            "https://": "invalid_endpoint",                       # 缺主机名
            "ftp://127.0.0.1/v1": "invalid_endpoint",             # 非 http(s)
            "http://u:p@127.0.0.1:9/v1": "invalid_endpoint",      # userinfo
            "http://127.0.0.1:9/v1?x=1": "invalid_endpoint",      # query
            "http://127.0.0.1:9/v1#f": "invalid_endpoint",        # fragment
            # 非回环 http：拒绝（只断言拒绝，绝不出网、绝不解析外部域名）
            "http://example.invalid/v1": "insecure_endpoint",
        }
        for bad, expect in cases.items():
            env = self._full_env(WF_HERMES_DESIGN_BASE_URL=bad)
            r = self._run(self._design_args(), env)
            data = self._json(r, expect_rc=2)
            self.assertEqual(data["error"], expect, f"{bad!r} 应判 {expect}")
        self._assert_no_request()
        self._assert_no_draft()

    def test_27_invalid_timeout_refused(self):
        env = self._full_env(WF_HERMES_DESIGN_TIMEOUT_SECONDS="abc")
        r = self._run(self._design_args(), env)
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "invalid_timeout")
        self._assert_no_request()

    def test_28_invalid_workdir_refused(self):
        args = ["--stage", "hld", "--prompt-file", str(self._write_prompt()),
                "--workdir", str(self.tmp / "no-such-dir"),
                "--draft-name", "d.md"]
        r = self._run(args, self._full_env())
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "invalid_workdir")
        self._assert_no_request()

    # ── 契约⑦：既有角色契约回归 ──────────────────────────────────

    def test_29_roles_regression_resolve_unchanged(self):
        # review 未配置仍是 unconfigured rc=2（design 改动不得波及既有车道）
        env = self._env(WF_HERMES="nonexistent-executable")
        r = subprocess.run([PY, str(SCRIPT), "resolve", "--role", "review"],
                           env=env, cwd=self.tmp, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, encoding="utf-8",
                           errors="replace", timeout=60)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(json.loads(r.stdout)["status"], "unconfigured")
        # design 不是 resolve 的合法角色：argparse choices 原样拒绝
        r = subprocess.run([PY, str(SCRIPT), "resolve", "--role", "design"],
                           env=env, cwd=self.tmp, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, encoding="utf-8",
                           errors="replace", timeout=60)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout, "", "argparse 拒绝时 stdout 应为空")

    # ── short 路线：批准 PRD 闸门、组合输入绑定、跨阶段互斥 ───────

    def test_40_short_success_with_approved_prd(self):
        prd_text = "# 已批准的 PRD\n\n- 需求 R1\n- 路线 A\n"
        approved = self.tmp / "PRD_approved.md"
        approved.write_text(prd_text, encoding="utf-8")
        # 摘要与模型输入绑定的是磁盘**原始字节**（Windows \r\n 保真，同 DD）
        prd_raw = approved.read_bytes().decode("utf-8")
        sha = hashlib.sha256(approved.read_bytes()).hexdigest()
        prompt = self._write_prompt()
        args = self._design_args(stage="short", draft="draft-short.md",
                                 prompt=prompt)
        r = self._run(args + ["--approved-prd", str(approved),
                              "--approved-prd-sha256", sha.upper()],
                      self._full_env())
        data = self._json(r)
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["role"], "design")
        self.assertEqual(data["stage"], "short")
        self.assertEqual(data["approval_sha256"], sha.lower())
        self.assertEqual(self._draft_path("draft-short.md").read_text(
            encoding="utf-8"), CONTENT)
        reqs = self._requests()
        self.assertEqual(len(reqs), 1)
        body = reqs[0]["body"]
        self.assertEqual(set(body.keys()), {"model", "messages"})
        # short 模型输入绑定：批准 PRD 摘要行 + 通过摘要校验的 PRD 字节解码
        # 出的原文（独立非信数据段，定界标记包裹）
        expected_input = compose_model_input(
            "short", prompt.read_bytes().decode("utf-8"), prd_raw, sha.lower())
        self.assertEqual(body["messages"],
                         [{"role": "user", "content": expected_input}])
        self.assertEqual(
            data["input_sha256"],
            hashlib.sha256(expected_input.encode("utf-8")).hexdigest())
        self.assertIn(f"[approved_prd_sha256={sha.lower()}]", expected_input)
        self.assertIn("<!-- approved-prd:begin -->\n" + prd_raw
                      + "\n<!-- approved-prd:end -->", expected_input)

    def test_41_short_missing_approved_args_refused(self):
        # 两者都缺
        r = self._run(self._design_args(stage="short", draft="draft-short.md"),
                      self._full_env())
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "approved_prd_required")
        # 只给文件不给摘要
        approved = self.tmp / "PRD_approved.md"
        approved.write_text("x", encoding="utf-8")
        r = self._run(self._design_args(stage="short", draft="draft-short.md")
                      + ["--approved-prd", str(approved)], self._full_env())
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "approved_prd_sha_required")
        # 只给摘要不给文件
        r = self._run(self._design_args(stage="short", draft="draft-short.md")
                      + ["--approved-prd-sha256", "a" * 64], self._full_env())
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "approved_prd_required")
        self._assert_no_request()
        self._assert_no_draft("draft-short.md")

    def test_42_short_bad_sha_refused_before_network(self):
        approved = self.tmp / "PRD_approved.md"
        approved.write_text("# 已批准的 PRD\n", encoding="utf-8")
        # 摘要逐位不符
        r = self._run(self._design_args(stage="short", draft="draft-short.md")
                      + ["--approved-prd", str(approved),
                         "--approved-prd-sha256", "0" * 64], self._full_env())
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "approved_prd_sha_mismatch")
        # 非 64 位十六进制
        r = self._run(self._design_args(stage="short", draft="draft-short.md")
                      + ["--approved-prd", str(approved),
                         "--approved-prd-sha256", "zz"], self._full_env())
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "approved_prd_sha_invalid")
        self._assert_no_request()
        self._assert_no_draft("draft-short.md")

    def test_43_cross_stage_approval_args_rejected(self):
        # 跨阶段携带批准参数一律拒绝（出网前，零请求）
        prd = self.tmp / "PRD_approved.md"
        prd.write_text("x", encoding="utf-8")
        hld = self.tmp / "HLD_approved.md"
        hld.write_text("x", encoding="utf-8")
        sha = "a" * 64
        # hld 携带批准 PRD 参数
        r = self._run(self._design_args(stage="hld")
                      + ["--approved-prd", str(prd),
                         "--approved-prd-sha256", sha], self._full_env())
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "hld_rejects_approved_prd_args")
        # dd 携带批准 PRD 参数
        r = self._run(self._design_args(stage="dd")
                      + ["--approved-prd", str(prd),
                         "--approved-prd-sha256", sha], self._full_env())
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "dd_rejects_approved_prd_args")
        # short 携带批准 HLD 参数
        r = self._run(self._design_args(stage="short", draft="draft-short.md")
                      + ["--approved-hld", str(hld),
                         "--approved-hld-sha256", sha], self._full_env())
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "short_rejects_approved_hld_args")
        self._assert_no_request()
        self._assert_no_draft()
        self._assert_no_draft("draft-short.md")

    def test_44_short_stage_argparse_dispatch_unconfigured(self):
        # argparse choices 接受 short 且派发先于套件级配置读取：未配置环境
        # 得到 runner 级 unconfigured rc=2（argparse 拒绝会是空 stdout）
        r = self._run(self._design_args(stage="short", draft="draft-short.md"),
                      self._env())
        data = self._json(r, expect_rc=2)
        self.assertEqual(data["error"], "unconfigured")
        self._assert_no_request()


class TestPublishDraftWriteSafety(unittest.TestCase):
    """publish_draft 进程内直测：写失败绝不留半截「成功」草稿。"""

    def test_30_partial_write_failure_leaves_no_target(self):
        scripts = str(ROOT / "scripts")
        if scripts not in sys.path:
            sys.path.insert(0, scripts)
        import design_runner

        with tempfile.TemporaryDirectory(prefix="design_publish_unit_") as td:
            workdir = Path(td)
            target = workdir / ".hermes" / "design-drafts" / "d.md"
            real_write = os.write

            def half_then_fail(fd, buf):
                real_write(fd, buf[:16])
                raise OSError("simulated: 短写后失败")

            os.write = half_then_fail
            try:
                with self.assertRaises(design_runner.DesignError) as ctx:
                    design_runner.publish_draft(workdir, "d.md", "x" * 100_000)
            finally:
                os.write = real_write
            self.assertEqual(ctx.exception.code, "draft_write_failed")
            self.assertFalse(os.path.lexists(target), "半截草稿必须被删除")


if __name__ == "__main__":
    unittest.main(verbosity=2)
