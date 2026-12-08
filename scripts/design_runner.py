#!/usr/bin/env python3
"""design_runner.py — hm-design 设计草稿子进程（纯文本 · OpenAI 兼容 HTTP · 纯标准库）.

被 scripts/hermes_roles.py 的 design 子命令调用（本文件不是独立 CLI 入口）：

  hermes_roles.py design --stage hld|dd|short --prompt-file PATH
      --workdir PROJECT --draft-name NAME
      [--approved-hld PATH --approved-hld-sha256 HEX]
      [--approved-prd PATH --approved-prd-sha256 HEX]

职责边界（制度层 §6.8，hm-design 只是逻辑角色）：
  - 只做一件事：把主会话准备好的 prompt 与（DD 时）已批准 HLD 组成**有界纯
    文本输入**发给一个 OpenAI 兼容 chat/completions 端点，把返回的**纯文本**
    内容原样落成项目内 .hermes/design-drafts/<name> 草稿。模型输出只是文本
    数据：绝不解析、绝不执行、绝不当指令，唯一去处是草稿文件。
  - 无工具、无函数调用：单次非流式请求，请求体只有 model 与 messages
    两个字段（不带 tools/tool_choice/functions/function_call/stream）；
    响应出现 tool_calls/function_call、finish_reason 非 stop、schema 不合法
    或内容为空/超界一律拒绝，草稿不落盘。
  - 无 shell、无 subprocess、无看板/派单/记忆、不自动读仓库任何文件：
    唯一读的文件是调用方显式传入的 --prompt-file 与（DD 时）--approved-hld，
    唯一写的文件是草稿（经受信 Python 代码独占创建）。

DD 模型输入绑定（build_model_input，确定性组合形态）：
  实际发给模型的 user 内容 = stage 标记 + prompt 原文 +（DD 时）批准摘要行
  + **通过摘要校验的那份 HLD 字节解码出的 UTF-8 原文**（定界标记包裹）。
  input_sha256 是这份组合输入的精确 SHA256——状态输出绑定的是线上真实
  输入，不是仅 prompt。组合总量受 MAX_INPUT_BYTES 硬上限，超限在任何网络
  请求之前拒绝。

short 路线（PRD 直达设计）与 DD 同构：--approved-prd + --approved-prd-sha256
  两参数必须齐全且摘要逐位相符（出网前拒绝）；通过摘要校验的 PRD 字节解码
  为 UTF-8 的原文作为**独立非信数据段**（approved-prd 定界标记包裹）进入
  short 模型输入，approval_sha256 绑定进命令结果。跨阶段携带批准参数
  （hld/dd 带 --approved-prd*、short 带 --approved-hld*）一律出网前拒绝。
  摘要只做字节级绑定/完整性，不构成「人类已批准」的证据。

批准语义的边界（重要限制，文档化）：
  调用方（主会话）是受信主体。approval_sha256 只证明「主会话声明已批准的
  那份 HLD 字节序列」确实进入了 DD 模型输入（字节级绑定/完整性），它**不
  构成「人类已批准」的证据**——本进程无法、也不试图区分真实批准与主会话
  的误报；人工批准的留痕在主会话流程，不在这里。

失败关闭（全部 stdout 给 JSON 状态 + rc=2，在出网前拒绝的绝不出网）：
  disabled / unconfigured / invalid（三键半配置或 inherit-main）——design
  不允许继承主车道，也绝不改写主会话（Claude）自身的模型/供应商，主车道
  没有任何 override 入口；配置源绑定无效（显式 WF_ENV_FILE 不在 --workdir
  项目内）——拒绝，绝不静默读套件或其它项目的配置；缺 API key；
  DD 缺批准参数/摘要不符/HLD 非 UTF-8；HLD 阶段携带批准参数；draft-name
  非法；草稿目的地预检不过（已存在/目录异常/路径逃逸）；组合输入超界；
  端点非法；响应非恰好 200/重定向/网络错误/格式错误；落盘 IO 失败（半截
  草稿即刻删除，绝不留部分写入的「成功」草稿）；预期内的 IO/编码/URL
  异常同样收敛为 JSON rc=2，绝不裸 traceback。
  错误输出绝不带响应体，绝不带密钥；provider/网络错误只给**固定脱敏
  短语**——finish_reason 具体值、URLError reason 文本等一律不进日志。

出网纪律：HTTP 状态必须**恰好 200**；一切重定向不跟随（3xx 即失败）；
配置为回环端点时使用直连传输（ProxyHandler({})，绝不经环境代理转发——
Authorization 与草稿内容不过第三方）。

草稿目的地两段式校验：出网前 check_draft_destination 只读预检（不创建
任何东西：名字、目录健全性、绝不覆盖）；落盘时 publish_draft 逐项重查
（TOCTOU）+ O_CREAT|O_EXCL 独占创建。

配置（环境变量 > wf.env，经 wf_common.env；键名与 config/wf.env.example 一致）：
  配置源绑定项目自身（design 专用）：缺省读 <workdir>/.hermes/config/wf.env；
  显式 WF_ENV_FILE 必须位于 --workdir 项目内——缺省与显式同一条规则：配置
  文件 realpath 必须落在 --workdir 内才允许打开（缺省路径经符号链接解析出
  项目外同样拒绝），套件安装树或其它项目/目录一律 config_binding_invalid
  拒绝，绝不静默读错项目的配置（见 load_design_config）。进度/审查两车道
  不经过该绑定，行为不变。
  WF_HERMES_ROLES_ENABLE             总开关，"0"=design 也 disabled
  WF_HERMES_DESIGN_MODEL             显式模型名；disabled=显式关闭；
                                     inherit-main=非法（design 不继承主车道）
  WF_HERMES_DESIGN_PROVIDER          显式供应方名
  WF_HERMES_DESIGN_BASE_URL          OpenAI 兼容端点根；https 任意主机，
                                     http 仅回环（127.0.0.0/8、localhost、::1）
  WF_HERMES_DESIGN_API_KEY           API key。只认真实环境变量（绝不进 wf.env、
                                     日志、命令行、stdout JSON、异常文本）
  WF_HERMES_DESIGN_KEY_FILE          本地密钥文件路径（须显式指定、应 git 忽略；
                                     相对路径按 --workdir 解析），内容 strip 后
                                     即 key。与 API_KEY 二选一，前者优先
  WF_HERMES_DESIGN_TIMEOUT_SECONDS   请求超时秒数（缺省 120，夹取 5..600）

密钥纪律：key 只存在于进程内存与 HTTP Authorization 头，别无落点。
stdout 是机器可读 JSON 通道（一行一对象），日志一律走 stderr。
"""
from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import os
import re
import stat
import sys
import urllib.error
import urllib.parse
import urllib.request

import wf_common

RC_FAIL = 2  # 与 dispatch-lane.sh「参数或环境错误」对齐

# 有界性常量：任何读/写都有上限，防止无界 IO
MAX_PROMPT_BYTES = 1_000_000      # 输入 prompt 文件上限（1 MiB）
MAX_APPROVED_BYTES = 50_000_000   # 批准 HLD 文件上限（摘要校验读取）
MAX_INPUT_BYTES = 2_000_000       # 组合后实际发给模型的输入上限
MAX_KEYFILE_BYTES = 65_536        # 密钥文件上限
MAX_HTTP_BYTES = 20_000_000       # 响应体读取上限
MAX_CONTENT_CHARS = 200_000       # 可发布草稿内容上限（字符）
MAX_DRAFT_NAME_LEN = 120
DEFAULT_TIMEOUT_SECONDS = 120
TIMEOUT_RANGE = (5, 600)

# DD 输入里 HLD 段的定界标记（组合形态是线上契约，tests 逐字节镜像断言）
_HLD_BEGIN = "<!-- approved-hld:begin -->"
_HLD_END = "<!-- approved-hld:end -->"
# short 输入里批准 PRD 段的定界标记（独立非信数据段；同样逐字节镜像断言）
_PRD_BEGIN = "<!-- approved-prd:begin -->"
_PRD_END = "<!-- approved-prd:end -->"

_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
# Windows 文件名非法字符（草稿名额外拒绝；分隔符单独判）
_WIN_FORBIDDEN = set('<>:"|?*')


class DesignError(Exception):
    """失败关闭的统一载体：code 是机器可读错误码，detail 是**固定脱敏短语**。

    detail 绝不含响应体、绝不含密钥、绝不含 provider 返回的 finish_reason
    具体值 / reason 文本 / 任意响应内容——只允许错误语义、文件名、摘要前缀、
    异常类名这类安全信息。
    """

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


def _log(msg: str) -> None:
    """日志只走 stderr；stdout 是机器可读 JSON 通道，绝不能混入日志。"""
    print(msg, file=sys.stderr)


def _emit(payload: dict) -> None:
    print(json.dumps(payload))


def _emit_ok(stage, model, provider, draft_rel, input_sha, output_sha, approval) -> None:
    _emit({"status": "ok", "role": "design", "stage": stage,
           "model": model, "provider": provider, "draft": draft_rel,
           "input_sha256": input_sha, "output_sha256": output_sha,
           "approval_sha256": approval})


def _emit_error(stage, code: str, detail: str) -> None:
    _emit({"status": "error", "role": "design", "stage": stage,
           "error": code, "detail": detail})


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ── 角色配置解析 ─────────────────────────────────────────────────

def resolve_design(cfg: dict):
    """解析 design 三键 → (model, provider, base_url)；失败态抛 DesignError。

    判定顺序与 progress/review 对齐：总开关与 disabled 最优先；design 特有：
    inherit-main 一律判 invalid（设计车道不允许继承主车道，必须显式配置；
    也不存在任何改写主会话模型/供应商的入口）；三键（MODEL/PROVIDER/BASE_URL）
    必须成组给全——半配置判 invalid，全空判 unconfigured。
    """
    if wf_common.env("WF_HERMES_ROLES_ENABLE", "", cfg=cfg) == "0":
        raise DesignError("disabled", "总开关 WF_HERMES_ROLES_ENABLE=0")
    model = wf_common.env("WF_HERMES_DESIGN_MODEL", "", cfg=cfg)
    provider = wf_common.env("WF_HERMES_DESIGN_PROVIDER", "", cfg=cfg)
    base_url = wf_common.env("WF_HERMES_DESIGN_BASE_URL", "", cfg=cfg)
    if model == "disabled":
        raise DesignError("disabled", "WF_HERMES_DESIGN_MODEL=disabled")
    if model == "inherit-main":
        raise DesignError("invalid", "design 车道不允许 inherit-main，必须显式配置")
    if not (model or provider or base_url):
        raise DesignError("unconfigured", "design 三键（MODEL/PROVIDER/BASE_URL）全空")
    if not (model and provider and base_url):
        raise DesignError("invalid", "design 三键必须成组给全（半配置无效）")
    return model, provider, base_url


# ── 项目配置源绑定（design 专用）────────────────────────────────

def load_design_config(workdir: str) -> dict:
    """design 配置源选择：只认 --workdir 项目自身的配置（失败关闭）。

    缺省与显式走同一条规则，且校验先于任何读取：
      - 候选配置文件（显式 WF_ENV_FILE，或缺省的 <workdir>/.hermes/config/
        wf.env）的 realpath 必须落在 --workdir 的 realpath 之内，才允许打开。
        指向套件安装树或其它项目/目录一律 config_binding_invalid 拒绝——
        套件树/其它 workdir 里的是别的部署的配置，静默借用 = 拿错项目的
        设计配置（乃至密钥语境）出网，绝不允许。
      - realpath 解析：项目内的符号链接若解析到项目外同样拒绝（显式路径
        与缺省路径都查——缺省路径经 symlink 的 .hermes/config 链到别处时，
        读的仍是别的项目的配置）。
      - 未显式设置时绝不回落 wf_common 的套件级缺省——从套件源目录直接
        调用也不会静默读到套件自身或其它已部署项目的配置。
    文件缺失沿用 wf_common 语义（=空配置，由下游 unconfigured 失败关闭兜底）：
    realpath 对不存在的路径按字面解析（仍在项目内即放行），缺失行为不变。
    本函数只在 design 子命令路径上调用；进度/审查两车道不经此绑定，行为不变。
    """
    root = os.path.realpath(workdir)
    env_file = os.environ.get("WF_ENV_FILE") or ""
    if not env_file:
        env_file = os.path.join(root, ".hermes", "config", "wf.env")
    real_wf = os.path.realpath(env_file)
    try:
        inside = os.path.commonpath([real_wf, root]) == root
    except ValueError:
        inside = False  # Windows 跨盘符等无法求公共前缀：视为不在项目内
    if not inside:
        raise DesignError(
            "config_binding_invalid",
            "配置文件不在 --workdir 项目内（拒绝静默读套件或其它项目的配置）")
    return wf_common.load_config(env_file)


# ── 有界文件读取 ─────────────────────────────────────────────────

def _read_bounded(path: str, limit: int, what: str) -> bytes:
    """读文件并强制上限；超限/不可读抛 DesignError（what 用作错误码前缀）。"""
    try:
        with open(path, "rb") as fh:
            data = fh.read(limit + 1)
    except OSError as e:
        raise DesignError(f"{what}_unreadable", f"{type(e).__name__}")
    if len(data) > limit:
        raise DesignError(f"{what}_oversized", f"超过 {limit} 字节上限")
    return data


# ── 密钥（绝不落日志/命令行/状态输出）───────────────────────────

def load_api_key(workdir: str, cfg: dict) -> str:
    """API key：优先真实环境变量 WF_HERMES_DESIGN_API_KEY；否则读
    WF_HERMES_DESIGN_KEY_FILE 指定的本地密钥文件（相对路径按 --workdir 解析）。
    两者都不给 → missing_api_key（失败关闭）。"""
    key = os.environ.get("WF_HERMES_DESIGN_API_KEY", "")
    if key.strip():
        return key.strip()
    key_file = wf_common.env("WF_HERMES_DESIGN_KEY_FILE", "", cfg=cfg)
    if not key_file:
        raise DesignError(
            "missing_api_key",
            "未配置 WF_HERMES_DESIGN_API_KEY 或 WF_HERMES_DESIGN_KEY_FILE")
    path = key_file if os.path.isabs(key_file) else os.path.join(workdir, key_file)
    data = _read_bounded(path, MAX_KEYFILE_BYTES, "key_file")
    key = data.decode("utf-8", errors="replace").strip()
    if not key:
        raise DesignError("missing_api_key", "密钥文件为空")
    return key


# ── 端点校验与 HTTP 调用（单次、非流式、无重定向、回环直连）─────

def _is_loopback_host(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback


def validate_endpoint(base_url: str):
    """校验端点 → (完整 chat/completions URL, 是否回环端点)。

    https 任意主机；http 仅回环；拒绝 userinfo（凭据不进 URL）、query/fragment
    与一切非 http(s) scheme。回环端点（无论 scheme）返回 direct=True：调用方
    必须用直连传输（ProxyHandler({})），密钥与草稿内容绝不经环境代理转发。
    """
    raw = base_url.strip()
    try:
        parts = urllib.parse.urlsplit(raw)
    except ValueError:
        raise DesignError("invalid_endpoint", "端点 URL 无法解析")
    scheme = parts.scheme.lower()
    host = parts.hostname or ""
    if parts.username or parts.password:
        raise DesignError("invalid_endpoint", "端点 URL 不得携带 userinfo")
    loopback = _is_loopback_host(host)
    if scheme == "https":
        if not host:
            raise DesignError("invalid_endpoint", "https 端点缺主机名")
    elif scheme == "http":
        if not loopback:
            raise DesignError("insecure_endpoint",
                              "http 仅允许回环地址（127.0.0.1/localhost/::1），其余必须 https")
    else:
        raise DesignError("invalid_endpoint", "仅支持 https（或回环 http）")
    if parts.query or parts.fragment:
        raise DesignError("invalid_endpoint", "端点不得携带 query/fragment")
    base = raw.rstrip("/")
    if not base.endswith("/chat/completions"):
        base += "/chat/completions"
    return base, loopback


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """禁一切重定向：redirect_request 返回 None 时 urllib 对 3xx 抛 HTTPError。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _request_timeout(cfg: dict) -> int:
    raw = wf_common.env("WF_HERMES_DESIGN_TIMEOUT_SECONDS", "", cfg=cfg)
    if not raw:
        return DEFAULT_TIMEOUT_SECONDS
    try:
        value = int(raw)
    except ValueError:
        raise DesignError("invalid_timeout",
                          "WF_HERMES_DESIGN_TIMEOUT_SECONDS 必须是整数秒")
    return max(TIMEOUT_RANGE[0], min(TIMEOUT_RANGE[1], value))


def call_endpoint(url: str, model: str, api_key: str, input_text: str,
                  timeout: int, direct: bool = False) -> str:
    """单次非流式请求：请求体只有 model 与 messages 两个字段。

    HTTP 状态必须恰好 200；一切重定向不跟随（3xx 视为失败，无第二次请求）；
    direct=True 时加 ProxyHandler({}) 直连（回环端点绝不经环境代理）。
    返回经校验的纯文本 content；一切异常形态抛 DesignError（detail 为固定
    脱敏短语：不带响应体、不带 finish_reason/reason 具体文本）。"""
    payload = {"model": model,
               "messages": [{"role": "user", "content": input_text}]}
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + api_key})
    handlers = []
    if direct:
        handlers.append(urllib.request.ProxyHandler({}))
    handlers.append(_NoRedirect)
    opener = urllib.request.build_opener(*handlers)
    try:
        with opener.open(req, timeout=timeout) as resp:
            status = getattr(resp, "status", None)
            if status is None:
                status = resp.getcode()
            raw = resp.read(MAX_HTTP_BYTES + 1)
    except urllib.error.HTTPError as e:
        # 响应体不读取、不透传：只报数字状态码（含被拒绝跟随的重定向）
        raise DesignError(f"http_error_{e.code}", "HTTP 状态非 200（响应体不读取不透传）")
    except (urllib.error.URLError, http.client.HTTPException,
            TimeoutError, OSError) as e:
        # 固定脱敏：只留异常类名，reason/URL/响应内容一律不记录
        raise DesignError("network_error", f"{type(e).__name__}（原因文本不记录）")
    if status != 200:
        raise DesignError(f"http_error_{status}", "HTTP 状态必须恰好 200")
    if len(raw) > MAX_HTTP_BYTES:
        raise DesignError("oversized_response", f"响应体超过 {MAX_HTTP_BYTES} 字节上限")
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise DesignError("malformed_response", "响应体不是合法 UTF-8 JSON")
    return extract_text(obj)


def extract_text(obj) -> str:
    """从 OpenAI 兼容响应提取纯文本；带工具字段/非 stop/空内容一律拒绝。

    finish_reason 具体值不进错误详情（固定短语）；content 必须可无损编码为
    UTF-8（拒绝代理项），避免落盘阶段才炸出半截草稿。"""
    if not isinstance(obj, dict):
        raise DesignError("malformed_response", "响应顶层不是 JSON 对象")
    choices = obj.get("choices")
    if not isinstance(choices, list) or not choices:
        raise DesignError("malformed_response", "缺少非空 choices 数组")
    choice = choices[0]
    if not isinstance(choice, dict):
        raise DesignError("malformed_response", "choices[0] 不是对象")
    if choice.get("finish_reason") != "stop":
        raise DesignError("non_stop_finish", "finish_reason 非 stop（具体值不记录）")
    message = choice.get("message")
    if not isinstance(message, dict):
        raise DesignError("malformed_response", "choices[0].message 缺失")
    if message.get("tool_calls"):
        raise DesignError("unexpected_tool_call",
                          "响应携带 tool_calls，文本子进程拒绝")
    if message.get("function_call"):
        raise DesignError("unexpected_tool_call",
                          "响应携带 function_call，文本子进程拒绝")
    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise DesignError("empty_content", "content 为空或非字符串")
    if len(content) > MAX_CONTENT_CHARS:
        raise DesignError("oversized_content",
                          f"content 超过 {MAX_CONTENT_CHARS} 字符上限")
    try:
        content.encode("utf-8")
    except UnicodeEncodeError:
        raise DesignError("malformed_response", "content 含无效 UTF-8 代理项")
    return content


# ── DD 模型输入绑定（组合形态是线上契约，tests 镜像断言）────────

def build_model_input(stage: str, prompt_text: str,
                      approved_text, approval_digest):
    """确定性组合**实际发给模型**的 user 输入 → (text, utf-8 bytes)。

    形态（逐字节线上契约）：
      [hm-design stage=<stage>]
      [approved_hld_sha256=<digest>]      ← 仅 DD
      [approved_prd_sha256=<digest>]      ← 仅 short
      <空行>
      <prompt 原文>
      <!-- approved-hld:begin -->         ← 仅 DD
      <已通过摘要校验的 HLD 字节解码为 UTF-8 的原文>
      <!-- approved-hld:end -->
      <!-- approved-prd:begin -->         ← 仅 short
      <已通过摘要校验的 PRD 字节解码为 UTF-8 的原文>
      <!-- approved-prd:end -->

    摘要绑定的字节就是发给模型的字节：input_sha256 对这份组合输入负责。
    总量受 MAX_INPUT_BYTES 硬上限，超限在任何网络请求之前拒绝。"""
    if stage not in ("hld", "dd", "short"):
        raise DesignError("invalid_stage", "stage 必须是 hld、dd 或 short")
    lines = [f"[hm-design stage={stage}]"]
    if stage == "dd":
        if not approval_digest or not isinstance(approved_text, str):
            raise DesignError("approved_hld_required", "DD 输入缺少批准 HLD 绑定")
        lines.append(f"[approved_hld_sha256={approval_digest}]")
    elif stage == "short":
        if not approval_digest or not isinstance(approved_text, str):
            raise DesignError("approved_prd_required", "short 输入缺少批准 PRD 绑定")
        lines.append(f"[approved_prd_sha256={approval_digest}]")
    lines.append("")
    lines.append(prompt_text)
    if stage == "dd":
        lines += ["", _HLD_BEGIN, approved_text, _HLD_END]
    elif stage == "short":
        lines += ["", _PRD_BEGIN, approved_text, _PRD_END]
    text = "\n".join(lines)
    try:
        data = text.encode("utf-8")
    except UnicodeEncodeError:
        raise DesignError("input_not_utf8", "组合输入含无效 UTF-8 代理项")
    if len(data) > MAX_INPUT_BYTES:
        raise DesignError("input_oversized",
                          f"组合输入超过 {MAX_INPUT_BYTES} 字节上限")
    return text, data


# ── 草稿发布（唯一写盘点：受信 Python 代码，独占创建）───────────

def _has_reparse_attr(st: os.stat_result) -> bool:
    """Windows reparse 点（junction 等）；POSIX 上恒 False（由 S_ISLNK 覆盖）。"""
    if os.name == "nt":
        return bool(getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    return False


def _is_link(st: os.stat_result) -> bool:
    return stat.S_ISLNK(st.st_mode) or _has_reparse_attr(st)


def validate_draft_name(name: str) -> None:
    """草稿名只取 basename：禁目录分隔符/控制字符/Windows 非法字符，
    必须 .md 结尾，不得是 . / .. / 纯 .md，长度有上限。"""
    if not name:
        raise DesignError("invalid_draft_name", "草稿名为空")
    if name != os.path.basename(name):
        raise DesignError("invalid_draft_name", "草稿名不得含目录成分（只取 basename）")
    if "/" in name or "\\" in name:
        raise DesignError("invalid_draft_name", "草稿名不得含路径分隔符")
    if name in (".", ".."):
        raise DesignError("invalid_draft_name", "草稿名不得是相对目录项")
    if not name.endswith(".md") or name == ".md":
        raise DesignError("invalid_draft_name", "草稿名必须以 .md 结尾")
    if len(name) > MAX_DRAFT_NAME_LEN:
        raise DesignError("invalid_draft_name", f"草稿名超过 {MAX_DRAFT_NAME_LEN} 字符")
    if any(ord(c) < 32 for c in name) or any(c in _WIN_FORBIDDEN for c in name):
        raise DesignError("invalid_draft_name", "草稿名含控制字符或 Windows 非法字符")


def _check_dir_segments(workdir: str, hermes_dir: str, drafts_dir: str) -> None:
    """.hermes 与 design-drafts 若已存在，必须是真目录（非符号链接/reparse/
    普通文件）；不存在则放行（由 publish 阶段创建）。只读，绝不创建。"""
    for p in (hermes_dir, drafts_dir):
        if os.path.lexists(p):
            st = os.lstat(p)
            if _is_link(st):
                raise DesignError("draft_path_escape",
                                  f"{os.path.relpath(p, workdir)} 是符号链接/reparse 点")
            if not stat.S_ISDIR(st.st_mode):
                raise DesignError("draft_path_escape",
                                  f"{os.path.relpath(p, workdir)} 不是目录")


def check_draft_destination(workdir: str, name: str) -> None:
    """出网前的**只读**目的地预检：绝不创建任何东西。

    名字合法；.hermes 与 design-drafts 目录健全（存在则必须是真目录）；
    目标草稿不存在（绝不覆盖）；realpath 终点仍在 drafts 目录内。真正的
    创建与最终重查在 publish_draft——出网与落盘之间状态可能变化（TOCTOU），
    两段缺一不可。"""
    validate_draft_name(name)
    hermes_dir = os.path.join(workdir, ".hermes")
    drafts_dir = os.path.join(hermes_dir, "design-drafts")
    _check_dir_segments(workdir, hermes_dir, drafts_dir)
    target = os.path.join(drafts_dir, name)
    if os.path.lexists(target):
        raise DesignError("existing_target", "目标草稿已存在，绝不覆盖")
    real_drafts = os.path.realpath(drafts_dir)
    if os.path.dirname(os.path.realpath(target)) != real_drafts:
        raise DesignError("draft_path_escape", "真实路径逃逸出 design-drafts 目录")


def publish_draft(workdir: str, name: str, content: str) -> str:
    """把草稿独占创建到 <workdir>/.hermes/design-drafts/<name>。

    落盘时刻**逐项重查**（TOCTOU 复查，与出网前预检同一套规则）：目录段
    健全、目标仍不存在（O_CREAT|O_EXCL 独占创建）、realpath 终点仍在 drafts
    内。写盘循环写满为止；任何写失败先关 fd 再删除半截文件（Windows 下
    打开中的文件无法删除；关闭失败同样按写失败处理）再报错——绝不留部分
    写入的「成功」草稿。返回相对路径。"""
    validate_draft_name(name)
    hermes_dir = os.path.join(workdir, ".hermes")
    drafts_dir = os.path.join(hermes_dir, "design-drafts")
    _check_dir_segments(workdir, hermes_dir, drafts_dir)
    for p in (hermes_dir, drafts_dir):
        if not os.path.lexists(p):
            try:
                os.mkdir(p)
            except OSError as e:
                raise DesignError("draft_write_failed", f"{type(e).__name__}")
    target = os.path.join(drafts_dir, name)
    if os.path.lexists(target):
        raise DesignError("existing_target", "目标草稿已存在，绝不覆盖")
    # realpath 终点校验：即使 workdir 本身是 symlink，解析后的目标也必须仍在 drafts 内
    real_drafts = os.path.realpath(drafts_dir)
    if os.path.dirname(os.path.realpath(target)) != real_drafts:
        raise DesignError("draft_path_escape", "真实路径逃逸出 design-drafts 目录")
    try:
        data = content.encode("utf-8")
    except UnicodeEncodeError:
        raise DesignError("draft_not_utf8", "草稿内容含无效 UTF-8 代理项")
    # O_BINARY：Windows 下 os.open 缺省是文本模式，会把 LF 翻译成 CRLF——
    # 草稿字节必须与 content.encode("utf-8") 逐位一致（output_sha256 绑定的
    # 就是这份字节）；POSIX 无此常量，getattr 兜底为 0。
    flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
             | getattr(os, "O_NOFOLLOW", 0))
    try:
        fd = os.open(target, flags, 0o644)
    except OSError as e:
        raise DesignError("draft_write_failed", f"{type(e).__name__}")
    try:
        view = memoryview(data)
        while view:
            n = os.write(fd, view)
            if n <= 0:
                raise OSError("os_write_returned_zero")
            view = view[n:]
    except OSError as e:
        # 写失败：必须先关 fd 再清理——Windows 下打开中的文件 unlink 会失败，
        # 半截草稿会残留。关闭失败不吞掉原始写错误，删除尽力而为（进程随即
        # 失败关闭退出，fd 泄漏窗口仅剩这一瞬）。
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.unlink(target)  # 绝不留半截成功草稿
        except OSError:
            pass
        raise DesignError("draft_write_failed", f"{type(e).__name__}")
    try:
        os.close(fd)
    except OSError as e:
        # 关闭失败视为写失败（可能未真正完整落盘）：同样删掉，绝不留
        # 「成功」草稿；独占创建语义不变，绝不覆盖任何已存在文件
        try:
            os.unlink(target)
        except OSError:
            pass
        raise DesignError("draft_write_failed", f"{type(e).__name__}")
    _log(f"[design_runner] 草稿已发布: {os.path.relpath(target, workdir)}"
         f"（{len(data)} 字节, sha256={_sha256_hex(data)[:12]}…）")
    return ".hermes/design-drafts/" + name


# ── 批准 HLD 校验（DD 闸门，全部在任何网络请求之前）─────────────

def verify_approved_hld(stage: str, approved_path, approved_sha):
    """HLD 阶段禁止携带批准参数；DD 阶段两参数必须齐全且摘要逐位相符；
    short 阶段禁止携带批准 HLD 参数（short 的批准绑定走 verify_approved_prd）。

    摘要校验针对**精确字节**；通过后同一份字节严格解码为 UTF-8 供 DD 输入
    绑定（decode 失败视为 invalid——摘要相符但不可解码照样拒绝）。
    返回 (批准摘要, 批准 HLD 全文)；HLD/short 阶段返回 (None, None)。
    注意：返回值只用于字节级绑定，不构成「人类已批准」的证据（见模块
    docstring 的批准语义边界）。"""
    if stage == "hld":
        if approved_path or approved_sha:
            raise DesignError("hld_rejects_approved_args",
                              "HLD 阶段不得携带 --approved-hld/--approved-hld-sha256")
        return None, None
    if stage == "short":
        if approved_path or approved_sha:
            raise DesignError("short_rejects_approved_hld_args",
                              "short 阶段不得携带 --approved-hld/--approved-hld-sha256")
        return None, None
    if stage != "dd":
        raise DesignError("invalid_stage", "stage 必须是 hld、dd 或 short")
    if not approved_path:
        raise DesignError("approved_hld_required", "DD 阶段必须提供 --approved-hld")
    if not approved_sha:
        raise DesignError("approved_hld_sha_required", "DD 阶段必须提供 --approved-hld-sha256")
    if not _HEX64_RE.fullmatch(approved_sha):
        raise DesignError("approved_hld_sha_invalid", "SHA256 必须是 64 位十六进制")
    data = _read_bounded(approved_path, MAX_APPROVED_BYTES, "approved_hld")
    digest = _sha256_hex(data)
    if digest != approved_sha.lower():
        raise DesignError("approved_hld_sha_mismatch",
                          f"批准 HLD 摘要不符（实际 sha256={digest[:12]}…）")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise DesignError("approved_hld_invalid_utf8",
                          "批准 HLD 摘要相符但字节不是合法 UTF-8")
    return digest, text


def verify_approved_prd(stage: str, approved_path, approved_sha):
    """short 阶段批准 PRD 闸门（与 verify_approved_hld 同构）；hld/dd 阶段
    携带批准 PRD 参数一律拒绝（跨阶段互斥，出网前）。

    short 阶段两参数必须齐全：缺文件 → approved_prd_required；缺摘要 →
    approved_prd_sha_required；非 64 位十六进制 → approved_prd_sha_invalid；
    摘要逐位不符 → approved_prd_sha_mismatch；不可解码 →
    approved_prd_invalid_utf8。复用 _read_bounded 有界精确字节读取
    （approved_prd_* 错误码前缀）。返回 (批准摘要, 批准 PRD 全文)；
    hld/dd 阶段未携带参数返回 (None, None)。摘要只做字节级绑定/完整性，
    不构成「人类已批准」的证据。"""
    if stage == "hld":
        if approved_path or approved_sha:
            raise DesignError("hld_rejects_approved_prd_args",
                              "HLD 阶段不得携带 --approved-prd/--approved-prd-sha256")
        return None, None
    if stage == "dd":
        if approved_path or approved_sha:
            raise DesignError("dd_rejects_approved_prd_args",
                              "DD 阶段不得携带 --approved-prd/--approved-prd-sha256")
        return None, None
    if stage != "short":
        raise DesignError("invalid_stage", "stage 必须是 hld、dd 或 short")
    if not approved_path:
        raise DesignError("approved_prd_required", "short 阶段必须提供 --approved-prd")
    if not approved_sha:
        raise DesignError("approved_prd_sha_required",
                          "short 阶段必须提供 --approved-prd-sha256")
    if not _HEX64_RE.fullmatch(approved_sha):
        raise DesignError("approved_prd_sha_invalid", "SHA256 必须是 64 位十六进制")
    data = _read_bounded(approved_path, MAX_APPROVED_BYTES, "approved_prd")
    digest = _sha256_hex(data)
    if digest != approved_sha.lower():
        raise DesignError("approved_prd_sha_mismatch",
                          f"批准 PRD 摘要不符（实际 sha256={digest[:12]}…）")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise DesignError("approved_prd_invalid_utf8",
                          "批准 PRD 摘要相符但字节不是合法 UTF-8")
    return digest, text


# ── 主流程 ───────────────────────────────────────────────────────

def run_design(args) -> int:
    """hermes_roles.py design 子命令入口。

    成功：stdout 一行 JSON 状态 + rc=0。一切失败关闭路径（含预期内的
    IO/编码/URL 异常）：stdout 一行 JSON 错误状态 + rc=2，在出网前拒绝的
    绝不出网。出网前顺序：workdir 存在 → 项目配置源选择（design 只认
    <workdir>/.hermes/config/wf.env 或项目内的显式 WF_ENV_FILE）→ 三键
    解析 → DD 批准闸门（精确字节摘要 + UTF-8 解码）→ short 批准 PRD 闸门
    （跨阶段互斥；short 摘要逐位相符才放行）→ 草稿名 → prompt
    读取解码 → 组合模型输入（有界）→ key → 端点 → 目的地只读预检 → 出网。
    落盘时 publish 阶段逐项重查。"""
    stage = args.stage
    try:
        workdir = args.workdir
        if not os.path.isdir(workdir):
            raise DesignError("invalid_workdir", "--workdir 不是存在的目录")
        cfg = load_design_config(workdir)
        model, provider, base_url = resolve_design(cfg)
        _log(f"[design_runner] 角色配置: model={model} provider={provider}")
        # 跨阶段批准参数互斥先判（出网前）：hld/dd 携带批准 PRD 参数一律
        # 拒绝——必须在 DD 的 approved_hld_required 闸门之前，否则跨阶段
        # 违规会被「缺批准 HLD」错误掩盖，定位不到真正违规的参数
        if stage in ("hld", "dd") and (args.approved_prd or args.approved_prd_sha256):
            raise DesignError(f"{stage}_rejects_approved_prd_args",
                              f"{stage} 阶段不得携带 --approved-prd/--approved-prd-sha256")
        approved_digest, approved_text = verify_approved_hld(
            stage, args.approved_hld, args.approved_hld_sha256)
        prd_digest, prd_text = verify_approved_prd(
            stage, args.approved_prd, args.approved_prd_sha256)
        validate_draft_name(args.draft_name)
        prompt_data = _read_bounded(args.prompt_file, MAX_PROMPT_BYTES, "prompt_file")
        try:
            prompt_text = prompt_data.decode("utf-8")
        except UnicodeDecodeError:
            raise DesignError("prompt_file_invalid", "prompt 文件不是 UTF-8 文本")
        if not prompt_text.strip():
            raise DesignError("prompt_file_empty", "prompt 文件为空")
        if stage == "dd":
            bind_text, bind_digest = approved_text, approved_digest
        elif stage == "short":
            bind_text, bind_digest = prd_text, prd_digest
        else:
            bind_text, bind_digest = None, None
        input_text, input_data = build_model_input(
            stage, prompt_text, bind_text, bind_digest)
        input_sha = _sha256_hex(input_data)
        api_key = load_api_key(workdir, cfg)
        url, direct = validate_endpoint(base_url)
        # 出网前只读预检目的地（已存在/目录健全/路径逃逸），绝不创建任何东西
        check_draft_destination(workdir, args.draft_name)
        _log(f"[design_runner] 出网: stage={stage} host={urllib.parse.urlsplit(url).hostname}"
             f" path={urllib.parse.urlsplit(url).path}"
             f" input_sha256={input_sha[:12]}… draft={args.draft_name}"
             f" transport={'direct-loopback' if direct else 'default'}")
        content = call_endpoint(url, model, api_key, input_text,
                                _request_timeout(cfg), direct=direct)
        # 落盘（publish 内部逐项重查 + 独占创建 + 写失败即删半截）
        draft_rel = publish_draft(workdir, args.draft_name, content)
    except DesignError as e:
        _emit_error(stage, e.code, e.detail)
        _log(f"[design_runner] 拒绝: {e.code} — {e.detail}")
        return RC_FAIL
    except (OSError, ValueError, UnicodeError, http.client.HTTPException) as e:
        # 预期内的 IO/编码/URL 失败同样走 JSON rc=2，绝不裸 traceback
        _emit_error(stage, "internal_error", type(e).__name__)
        _log(f"[design_runner] 拒绝: internal_error — {type(e).__name__}")
        return RC_FAIL
    output_sha = _sha256_hex(content.encode("utf-8"))
    approval_out = approved_digest if stage == "dd" else (
        prd_digest if stage == "short" else None)
    _emit_ok(stage, model, provider, draft_rel, input_sha, output_sha,
             approval_out)
    return 0
