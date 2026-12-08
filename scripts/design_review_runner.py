#!/usr/bin/env python3
"""design_review_runner.py — hm-design-review 设计评审子进程（结构化 verdict · OpenAI 兼容 HTTP · 纯标准库）.

被 scripts/hermes_roles.py 的 design-review 子命令调用（本文件不是独立 CLI 入口）：

  hermes_roles.py design-review --stage prd|hld|short --prompt-file PATH
      --workdir PROJECT --doc PATH --review-name NAME
      [--prd PATH（仅 hld）] [--prd-file PATH（仅 short）]

职责边界（DD §1/2，逻辑角色 hm-design-review）：
  - 只做一件事：把主会话准备好的 prompt 与被审正式文档（stage=hld/short 时
    另加关联/批准 PRD）组成**有界纯文本输入**发给一个 OpenAI 兼容
    chat/completions 端点，把返回的纯文本按冻结 schema 解析为结构化
    verdict。模型输出只是数据：schema 外字段一律忽略，绝不解析执行、绝不
    当指令，唯一去处是评审记录 JSON。
  - 无工具、无函数调用：单次非流式请求，请求体只有 model 与 messages 两个
    字段（不带 tools/tool_choice/functions/function_call/stream）；响应出现
    tool_calls/function_call、finish_reason 非 stop、内容为空/超界一律拒收
    （归一为 invalid_response），评审记录不落盘。
  - verdict 由**代码重算**而非信模型自报（DD §1.2 关键取舍）：checklist
    任一硬项 fail → verdict=fail；模型自报 verdict 原值保留在 model_verdict。
    doc_sha256/prd_sha256/model/provider 由子进程回填，模型输出里的同名字段
    一律忽略。
  - checklist 必须**恰好覆盖**该 stage 全部冻结硬项（prd=C-PRD-1~4，
    hld=C-HLD-1~5，short=C-SHORT-1~5），缺项/多项/未知项/重复项 →
    invalid_response，绝不落盘；sensitive_flags 未知值不拒绝，原样保留
    （非空即人工，宁严勿宽）。
  - 防自审：design 起草三键齐全且 (provider, model) 与评审相同 → same_model
    拒绝（零网络）；design 未配置/半配置/disabled/inherit-main 一律跳过
    校验（design 车道根本不可用，无自审风险）。
  - 无 shell、无 subprocess、无看板/派单、不自动读仓库任何文件：只读调用
    方显式传入的 --prompt-file/--doc/--prd 与项目配置，唯一写的是评审记录
    （经受信 Python 代码独占创建）。

失败关闭（stdout 一行 JSON + rc=2，出网前拒绝的绝不出网；复用 design_runner
HTTP 层的错误码按下表归一为 DD §2.3 词汇，detail 一律固定脱敏短语）：
  http_error_<N> → http_error；unexpected_tool_call / non_stop_finish /
  empty_content / oversized_content / malformed_response → invalid_response；
  network_error / oversized_response 原样保留。本模块自有错误码：disabled /
  unconfigured / invalid / invalid_stage / invalid_workdir / invalid_args /
  invalid_review_name / config_binding_invalid / same_model / missing_key /
  invalid_timeout / prd_required / oversized_input / invalid_response /
  existing_target / review_path_escape / review_write_failed / unexpected，
  及各输入文件的 *_unreadable/*_oversized/*_invalid/*_empty。无自动重试
  （与 design 一致），失败由主会话如实上报。rc=0 且 verdict=fail 也是正常
  执行——主会话据此停下，不算子进程故障。

评审记录独占落盘 <workdir>/.hermes/design-reviews/<名>.review.json：出网前
check_review_destination 只读预检（不创建任何东西），落盘 publish_review
逐项重查（TOCTOU）+ O_CREAT|O_EXCL 独占创建，写失败删半截，绝不覆盖，
symlink/reparse 逃逸拒绝。

配置源绑定与 design 同一条规则（直接复用 load_design_config）：缺省读
<workdir>/.hermes/config/wf.env；显式 WF_ENV_FILE 必须位于 --workdir 项目内
（缺省与显式同一条 realpath 包含规则），套件安装树或其它项目一律
config_binding_invalid 拒绝启动，绝不静默读错项目的配置。

配置（环境变量 > wf.env，经 wf_common.env 收口；键名与 config/wf.env.example
一致）：
  WF_HERMES_ROLES_ENABLE                    总开关，"0"=评审也 disabled
  WF_HERMES_DESIGN_REVIEW_MODEL             显式模型名；disabled=显式关闭；
                                            inherit-main=非法（评审不继承主车道）
  WF_HERMES_DESIGN_REVIEW_PROVIDER          显式供应方名
  WF_HERMES_DESIGN_REVIEW_BASE_URL          OpenAI 兼容端点根；https 任意主机，
                                            http 仅回环（127.0.0.0/8、localhost、::1）
  WF_HERMES_DESIGN_REVIEW_API_KEY           API key。只认真实环境变量（绝不进
                                            wf.env、日志、命令行、stdout JSON）
  WF_HERMES_DESIGN_REVIEW_KEY_FILE          本地密钥文件路径（须显式指定、应 git
                                            忽略；相对路径按 --workdir 解析），
                                            内容 strip 后即 key；与 API_KEY 二选一，
                                            前者优先
  WF_HERMES_DESIGN_REVIEW_TIMEOUT_SECONDS   请求超时秒数（缺省 120，夹取 5..600）
  WF_HERMES_DESIGN_MODEL/PROVIDER/BASE_URL  仅防自审比对用（design 起草三键）

出网纪律（复用 design_runner.call_endpoint）：HTTP 状态必须恰好 200；一切
重定向不跟随；配置为回环端点时使用直连传输（ProxyHandler({})，绝不经环境
代理转发——Authorization 与评审内容不过第三方）。

密钥纪律：key 只存在于进程内存与 HTTP Authorization 头，别无落点。
stdout 是机器可读 JSON 通道（一行一对象），日志一律走 stderr。
"""
from __future__ import annotations

import datetime
import http.client
import json
import os
import re
import sys
import urllib.parse

import wf_common
import design_runner

DesignError = design_runner.DesignError  # 失败关闭的统一载体（code + 脱敏 detail）
RC_FAIL = design_runner.RC_FAIL  # rc=2，与 design / dispatch-lane 错误语义对齐

# 有界性口径与 design 完全一致（直接复用常量，上限不漂移）
MAX_PROMPT_BYTES = design_runner.MAX_PROMPT_BYTES   # prompt/doc/prd 单文件 1 MiB
MAX_INPUT_BYTES = design_runner.MAX_INPUT_BYTES     # 组合输入 2 MiB
MAX_KEYFILE_BYTES = design_runner.MAX_KEYFILE_BYTES

MAX_REVIEW_NAME_LEN = 120
# Windows 文件名非法字符（与 design_runner 同口径；路径分隔符单独判）
_WIN_FORBIDDEN = set('<>:"|?*')
_EVIDENCE_MAX_CHARS = 500

# 冻结硬项清单（DD §4.1；checklist 恰好覆盖，缺/多/未知 → invalid_response）
HARD_ITEMS = {
    "prd": ("C-PRD-1", "C-PRD-2", "C-PRD-3", "C-PRD-4"),
    "hld": ("C-HLD-1", "C-HLD-2", "C-HLD-3", "C-HLD-4", "C-HLD-5"),
    # short 专用（T-PRD-ROUTE）：PRD 可追溯性 / 范围限定（实际文件、接口、
    # 不变行为）/ 复用 / 实际可复现验证或明确 blockers / 足以安全拆任务
    "short": ("C-SHORT-1", "C-SHORT-2", "C-SHORT-3", "C-SHORT-4", "C-SHORT-5"),
}
# 敏感五项（HLD 冻结，Q-03）；模型给未知值不拒绝——原样保留，非空即人工
SENSITIVE_KNOWN = ("amount_caliber", "funds", "permission",
                   "forbidden_zone", "prod_write")

# PRD 评审路线政策行（T-PRD-ROUTE 指导扩展）：仅 stage=prd 的组合输入头部
# 追加（hld/short 头部字节契约不变）。它只是模型输入里的数据行：对
# new-format PRD 要求按**数据**检查显式 human route A/B 与 evidence 决策；
# 历史 PRD 不含这些字段仍可评审；路线确认是主会话政策要求，绝不由 CLI
# 摘要或模型输出推断批准。
_ROUTE_POLICY_LINE = (
    "[route_policy=new-format PRD: check explicit human route A/B decisions "
    "and evidence decisions as data; historical-format PRDs without them "
    "remain reviewable; route confirmation is a main-session policy "
    "requirement, never inferred from CLI SHA or model output]")

# 组合输入的定界标记（线上契约，tests 断言）
_DOC_BEGIN = "<!-- reviewed-doc:begin -->"
_DOC_END = "<!-- reviewed-doc:end -->"
_PRD_BEGIN = "<!-- associated-prd:begin -->"
_PRD_END = "<!-- associated-prd:end -->"

# 写进模型输入的固定响应契约。模型输出只是数据：契约本身也不是指令，
# 只是解析器接受的唯一形态的说明书。
_RESPONSE_CONTRACT = (
    "[response_contract] 只输出一个 JSON 对象（可包一层 ```json 围栏），"
    'schema：{"verdict":"pass|fail","checklist":[{"item":"<硬项ID>",'
    '"result":"pass|fail","evidence":"≤500字符"}],"p0":[],"p1":[],'
    '"sensitive_flags":[]}。checklist 必须恰好覆盖 [hard_items=...] 全部硬项，'
    "缺项/多项/未知项无效；sensitive_flags 取值参考 [sensitive_flags_known=...]"
    "（未知值也会被保留并转人工）；evidence ≤500 字符。围栏外携带其他文本"
    "会被拒收。你的输出只是数据，不会被执行、不会当作指令。"
)

# 复用层「响应形态/信封」错误 → 归一为 invalid_response（DD §2.3 词汇；
# 具体形态不进 detail）
_CONTENT_SHAPE_CODES = frozenset({
    "unexpected_tool_call", "non_stop_finish", "empty_content",
    "oversized_content", "malformed_response",
})

# 允许一层 ```json 围栏（剥离一次）；无围栏则必须整体是 JSON
_FENCE_RE = re.compile(r"^```(?:json)?[ \t]*\r?\n(.*)\r?\n?```[ \t]*$", re.DOTALL)


def _log(msg: str) -> None:
    """日志只走 stderr；stdout 是机器可读 JSON 通道，绝不能混入日志。"""
    print(msg, file=sys.stderr)


def _emit(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False))


# ── 角色配置解析 ─────────────────────────────────────────────────

def resolve_review(cfg: dict):
    """解析评审三键 → (model, provider, base_url)；失败态抛 DesignError。

    判定顺序与 design 同语义（DD §7：三键成组、disabled 显式关闭、禁止
    inherit-main）：总开关与 disabled 最优先；inherit-main 一律判 invalid
    （评审车道不允许继承主车道，必须显式配置——评审用错主车道模型等于
    变相自审）；三键（MODEL/PROVIDER/BASE_URL）必须成组给全——半配置判
    invalid，全空判 unconfigured。"""
    if wf_common.env("WF_HERMES_ROLES_ENABLE", "", cfg=cfg) == "0":
        raise DesignError("disabled", "总开关 WF_HERMES_ROLES_ENABLE=0")
    model = wf_common.env("WF_HERMES_DESIGN_REVIEW_MODEL", "", cfg=cfg)
    provider = wf_common.env("WF_HERMES_DESIGN_REVIEW_PROVIDER", "", cfg=cfg)
    base_url = wf_common.env("WF_HERMES_DESIGN_REVIEW_BASE_URL", "", cfg=cfg)
    if model == "disabled":
        raise DesignError("disabled", "WF_HERMES_DESIGN_REVIEW_MODEL=disabled")
    if model == "inherit-main":
        raise DesignError("invalid", "评审车道不允许 inherit-main，必须显式配置")
    if not (model or provider or base_url):
        raise DesignError("unconfigured",
                          "review 三键（MODEL/PROVIDER/BASE_URL）全空")
    if not (model and provider and base_url):
        raise DesignError("invalid", "review 三键必须成组给全（半配置无效）")
    return model, provider, base_url


def assert_not_same_as_design(cfg: dict, provider: str, model: str) -> None:
    """防自审闸门：design 起草三键齐全且 (provider, model) 与评审相同 → 拒绝。

    design 未配置/半配置/disabled/inherit-main 一律跳过——这些状态下 design
    车道根本不可用，不存在「同一模型自己审自己」的风险。本函数在任何网络
    请求之前调用，拒绝即零出网。base_url 不参与比对：不同网关上的同
    (provider, model) 仍视同自审（模型身份由 provider+model 决定）。"""
    d_model = wf_common.env("WF_HERMES_DESIGN_MODEL", "", cfg=cfg)
    d_provider = wf_common.env("WF_HERMES_DESIGN_PROVIDER", "", cfg=cfg)
    d_base_url = wf_common.env("WF_HERMES_DESIGN_BASE_URL", "", cfg=cfg)
    if not (d_model and d_provider and d_base_url):
        return  # design 未配置/半配置：跳过校验（设计车道不可用）
    if d_model in ("disabled", "inherit-main"):
        return  # design 车道本身被关闭/非法：无自审风险
    if d_model == model and d_provider == provider:
        raise DesignError(
            "same_model",
            "评审 (provider,model) 与 design 起草相同，拒绝自审")


# ── 密钥（绝不落日志/命令行/状态输出）───────────────────────────

def load_review_api_key(workdir: str, cfg: dict) -> str:
    """API key：优先真实环境变量 WF_HERMES_DESIGN_REVIEW_API_KEY；否则读
    WF_HERMES_DESIGN_REVIEW_KEY_FILE 指定的本地密钥文件（git 忽略、相对路径
    按 --workdir 解析）。两者都不给 → missing_key（失败关闭）。"""
    key = os.environ.get("WF_HERMES_DESIGN_REVIEW_API_KEY", "")
    if key.strip():
        return key.strip()
    key_file = wf_common.env("WF_HERMES_DESIGN_REVIEW_KEY_FILE", "", cfg=cfg)
    if not key_file:
        raise DesignError(
            "missing_key",
            "未配置 WF_HERMES_DESIGN_REVIEW_API_KEY 或 WF_HERMES_DESIGN_REVIEW_KEY_FILE")
    path = key_file if os.path.isabs(key_file) else os.path.join(workdir, key_file)
    data = design_runner._read_bounded(path, MAX_KEYFILE_BYTES, "key_file")
    key = data.decode("utf-8", errors="replace").strip()
    if not key:
        raise DesignError("missing_key", "密钥文件为空")
    return key


def _request_timeout(cfg: dict) -> int:
    """评审超时口径与 design 同语义（REVIEW 前缀自写，DD §7）。"""
    raw = wf_common.env("WF_HERMES_DESIGN_REVIEW_TIMEOUT_SECONDS", "", cfg=cfg)
    if not raw:
        return design_runner.DEFAULT_TIMEOUT_SECONDS
    try:
        value = int(raw)
    except ValueError:
        raise DesignError("invalid_timeout",
                          "WF_HERMES_DESIGN_REVIEW_TIMEOUT_SECONDS 必须是整数秒")
    lo, hi = design_runner.TIMEOUT_RANGE
    return max(lo, min(hi, value))


# ── 评审模型输入（确定性组合形态，tests 断言结构）───────────────

def _decode_text(data: bytes, what: str) -> str:
    """严格 UTF-8 解码 + 非空校验；失败关闭（绝不带病出网）。"""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise DesignError(f"{what}_invalid", f"{what} 不是 UTF-8 文本")
    if not text.strip():
        raise DesignError(f"{what}_empty", f"{what} 为空")
    return text


def build_review_input(stage: str, prompt_text: str, doc_text: str,
                       prd_text=None):
    """确定性组合**实际发给模型**的 user 输入 → (text, utf-8 bytes)。

    形态（线上契约）：
      [hm-design-review stage=<stage>]
      [hard_items=<逗号连接的冻结硬项>]
      [sensitive_flags_known=<逗号连接的敏感五项>]
      [route_policy=…]                    ← 仅 stage=prd（T-PRD-ROUTE）
      <固定 response_contract 一行>
      <空行>
      <prompt 原文>
      <空行>
      <!-- reviewed-doc:begin -->
      <被审文档原文>
      <!-- reviewed-doc:end -->
      （仅 stage=hld/short 追加）
      <!-- associated-prd:begin -->
      <关联/批准 PRD 原文>
      <!-- associated-prd:end -->

    冻结硬项/敏感五项/响应契约由本进程内联进输入，不依赖主会话 prompt
    是否完整复述（prompt 只是补充证据）。总量受 MAX_INPUT_BYTES 硬上限，
    超限在任何网络请求之前拒绝（oversized_input）。"""
    if stage not in HARD_ITEMS:
        raise DesignError("invalid_stage", "stage 必须是 prd、hld 或 short")
    if stage in ("hld", "short") and not isinstance(prd_text, str):
        raise DesignError("prd_required",
                          f"stage={stage} 评审缺少关联 PRD 原文")
    lines = [
        f"[hm-design-review stage={stage}]",
        "[hard_items=" + ",".join(HARD_ITEMS[stage]) + "]",
        "[sensitive_flags_known=" + ",".join(SENSITIVE_KNOWN) + "]",
    ]
    if stage == "prd":
        lines.append(_ROUTE_POLICY_LINE)
    lines += [
        _RESPONSE_CONTRACT,
        "",
        prompt_text,
        "",
        _DOC_BEGIN,
        doc_text,
        _DOC_END,
    ]
    if stage in ("hld", "short"):
        lines += ["", _PRD_BEGIN, prd_text, _PRD_END]
    text = "\n".join(lines)
    try:
        data = text.encode("utf-8")
    except UnicodeEncodeError:
        raise DesignError("input_not_utf8", "组合输入含无效 UTF-8 代理项")
    if len(data) > MAX_INPUT_BYTES:
        raise DesignError("oversized_input",
                          f"组合输入超过 {MAX_INPUT_BYTES} 字节上限")
    return text, data


# ── verdict 解析与代码重算（模型输出只是数据）────────────────────

def parse_verdict(content: str, stage: str) -> dict:
    """把模型纯文本按冻结 schema 解析为 verdict 对象；形态不合法一律
    invalid_response（评审记录不落盘）。

    规则（DD §4.1）：
      - 允许一层 ```json 围栏（剥离一次）；其余非 JSON 即 invalid_response。
      - verdict ∈ {pass, fail}；p0/p1/sensitive_flags 必须是字符串数组。
      - checklist 每项 {item, result, evidence}：item ∈ 该 stage 冻结硬项，
        result ∈ {pass, fail}，evidence 是 ≤500 字符的字符串；条目必须恰好
        覆盖全部硬项——缺项/多项/未知项/重复项 → invalid_response。
      - schema 外字段一律忽略（模型输出只是数据，绝不作指令执行）。"""
    if stage not in HARD_ITEMS:
        raise DesignError("invalid_stage", "stage 必须是 prd、hld 或 short")
    text = content.strip()
    m = _FENCE_RE.fullmatch(text)
    if m:
        text = m.group(1)
    try:
        obj = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        raise DesignError("invalid_response",
                          "模型输出不是合法 JSON（仅允许一层 ```json 围栏）")
    if not isinstance(obj, dict):
        raise DesignError("invalid_response", "verdict 顶层不是 JSON 对象")
    verdict = obj.get("verdict")
    if verdict not in ("pass", "fail"):
        raise DesignError("invalid_response", "verdict 必须是 pass 或 fail")
    expected = HARD_ITEMS[stage]
    checklist = obj.get("checklist")
    if not isinstance(checklist, list) or len(checklist) != len(expected):
        raise DesignError("invalid_response",
                          "checklist 必须恰好覆盖全部硬项（数量不符）")
    seen = []
    for entry in checklist:
        if not isinstance(entry, dict):
            raise DesignError("invalid_response", "checklist 项不是 JSON 对象")
        item = entry.get("item")
        result = entry.get("result")
        evidence = entry.get("evidence")
        if not isinstance(item, str) or item not in expected:
            raise DesignError("invalid_response", "checklist 含未知/非法硬项 ID")
        if result not in ("pass", "fail"):
            raise DesignError("invalid_response",
                              "硬项 result 必须是 pass 或 fail")
        if not isinstance(evidence, str) or len(evidence) > _EVIDENCE_MAX_CHARS:
            raise DesignError("invalid_response",
                              f"evidence 必须是 ≤{_EVIDENCE_MAX_CHARS} 字符的字符串")
        seen.append(item)
    if sorted(seen) != sorted(expected):
        raise DesignError("invalid_response",
                          "checklist 未恰好覆盖全部硬项（缺项/重复）")
    for key in ("p0", "p1", "sensitive_flags"):
        val = obj.get(key)
        if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
            raise DesignError("invalid_response", f"{key} 必须是字符串数组")
    # 只取 schema 内字段（schema 外一律丢弃），checklist 条目同样归一
    return {
        "verdict": verdict,
        "checklist": [{"item": e["item"], "result": e["result"],
                       "evidence": e["evidence"]} for e in checklist],
        "p0": list(obj["p0"]),
        "p1": list(obj["p1"]),
        "sensitive_flags": list(obj["sensitive_flags"]),
    }


def recompute_verdict(obj: dict) -> dict:
    """代码重算最终 verdict（比模型自报更硬，DD §1.2 关键取舍）：
    checklist 任一硬项 fail → verdict=fail（覆盖模型自报 pass）；模型自报
    fail 且硬项全过时不升格为 pass（保守）。模型自报原值保留在
    model_verdict，其余字段原样透传。"""
    out = dict(obj)
    out["model_verdict"] = obj["verdict"]
    if any(item["result"] == "fail" for item in obj["checklist"]):
        out["verdict"] = "fail"
    return out


# ── 评审记录发布（唯一写盘点：受信 Python 代码，独占创建）────────

def validate_review_name(name: str) -> None:
    """评审名只取 basename：禁目录分隔符/控制字符/Windows 非法字符，不得是
    . / ..，长度有上限；后缀 .review.json 由本模块拼接（名字本身无扩展名
    要求，与 design 的 .md 约定不同）。"""
    if not name:
        raise DesignError("invalid_review_name", "评审名为空")
    if name != os.path.basename(name):
        raise DesignError("invalid_review_name",
                          "评审名不得含目录成分（只取 basename）")
    if "/" in name or "\\" in name:
        raise DesignError("invalid_review_name", "评审名不得含路径分隔符")
    if name in (".", ".."):
        raise DesignError("invalid_review_name", "评审名不得是相对目录项")
    if len(name) > MAX_REVIEW_NAME_LEN:
        raise DesignError("invalid_review_name",
                          f"评审名超过 {MAX_REVIEW_NAME_LEN} 字符")
    if any(ord(c) < 32 for c in name) or any(c in _WIN_FORBIDDEN for c in name):
        raise DesignError("invalid_review_name",
                          "评审名含控制字符或 Windows 非法字符")


def _reviews_dir(workdir: str) -> str:
    return os.path.join(workdir, ".hermes", "design-reviews")


def _review_target(workdir: str, name: str) -> str:
    return os.path.join(_reviews_dir(workdir), name + ".review.json")


def _wrap_check_dir_segments(workdir: str, hermes_dir: str, reviews_dir: str) -> None:
    """包装 design_runner._check_dir_segments，把 draft_ 错误码换成 review_ 前缀。"""
    try:
        design_runner._check_dir_segments(workdir, hermes_dir, reviews_dir)
    except design_runner.DesignError as e:
        code = e.code
        if code == "draft_path_escape":
            code = "review_path_escape"
        elif code == "existing_target":
            pass  # 保留，两边一致
        raise design_runner.DesignError(code, str(e))


def check_review_destination(workdir: str, name: str) -> None:
    """出网前的**只读**目的地预检：绝不创建任何东西。

    名字合法；.hermes 与 design-reviews 目录健全（存在则必须是真目录，非
    符号链接/reparse/普通文件）；目标评审记录不存在（绝不覆盖）；realpath
    终点仍在 design-reviews 内。真正的创建与最终重查在 publish_review——
    出网与落盘之间状态可能变化（TOCTOU），两段缺一不可。"""
    validate_review_name(name)
    hermes_dir = os.path.join(workdir, ".hermes")
    reviews_dir = _reviews_dir(workdir)
    _wrap_check_dir_segments(workdir, hermes_dir, reviews_dir)
    target = _review_target(workdir, name)
    if os.path.lexists(target):
        raise DesignError("existing_target", "目标评审记录已存在，绝不覆盖")
    real_reviews = os.path.realpath(reviews_dir)
    if os.path.dirname(os.path.realpath(target)) != real_reviews:
        raise DesignError("review_path_escape", "真实路径逃逸出 design-reviews 目录")


def publish_review(workdir: str, name: str, content: str) -> str:
    """把评审记录独占创建到 <workdir>/.hermes/design-reviews/<名>.review.json。

    落盘时刻**逐项重查**（TOCTOU 复查，与出网前预检同一套规则）：目录段
    健全、目标仍不存在（O_CREAT|O_EXCL 独占创建）、realpath 终点仍在
    design-reviews 内。写盘循环写满为止；任何写失败先关 fd 再删除半截
    文件（Windows 下打开中的文件无法删除；关闭失败同样按写失败处理）再
    报错——绝不留部分写入的「成功」评审记录。返回相对路径。"""
    validate_review_name(name)
    hermes_dir = os.path.join(workdir, ".hermes")
    reviews_dir = _reviews_dir(workdir)
    _wrap_check_dir_segments(workdir, hermes_dir, reviews_dir)
    for p in (hermes_dir, reviews_dir):
        if not os.path.lexists(p):
            try:
                os.mkdir(p)
            except OSError as e:
                raise DesignError("review_write_failed", f"{type(e).__name__}")
    target = _review_target(workdir, name)
    if os.path.lexists(target):
        raise DesignError("existing_target", "目标评审记录已存在，绝不覆盖")
    # realpath 终点校验：即使 workdir 本身是 symlink，解析后的目标也必须
    # 仍在 design-reviews 内
    real_reviews = os.path.realpath(reviews_dir)
    if os.path.dirname(os.path.realpath(target)) != real_reviews:
        raise DesignError("review_path_escape", "真实路径逃逸出 design-reviews 目录")
    try:
        data = content.encode("utf-8")
    except UnicodeEncodeError:
        raise DesignError("review_not_utf8", "评审记录含无效 UTF-8 代理项")
    # O_BINARY：Windows 下 os.open 缺省是文本模式，会把 LF 翻译成 CRLF——
    # 评审记录字节必须与 content.encode("utf-8") 逐位一致；POSIX 无此常量，
    # getattr 兜底为 0。O_NOFOLLOW：目标若是符号链接则拒绝创建。
    flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
             | getattr(os, "O_NOFOLLOW", 0))
    try:
        fd = os.open(target, flags, 0o644)
    except OSError as e:
        raise DesignError("review_write_failed", f"{type(e).__name__}")
    try:
        view = memoryview(data)
        while view:
            n = os.write(fd, view)
            if n <= 0:
                raise OSError("os_write_returned_zero")
            view = view[n:]
    except OSError as e:
        # 写失败：必须先关 fd 再清理——Windows 下打开中的文件 unlink 会失败，
        # 半截记录会残留。关闭失败不吞掉原始写错误，删除尽力而为（进程随即
        # 失败关闭退出，fd 泄漏窗口仅剩这一瞬）。
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.unlink(target)  # 绝不留半截成功评审记录
        except OSError:
            pass
        raise DesignError("review_write_failed", f"{type(e).__name__}")
    try:
        os.close(fd)
    except OSError as e:
        # 关闭失败视为写失败（可能未真正完整落盘）：同样删掉，绝不留
        # 「成功」记录；独占创建语义不变，绝不覆盖任何已存在文件
        try:
            os.unlink(target)
        except OSError:
            pass
        raise DesignError("review_write_failed", f"{type(e).__name__}")
    _log(f"[design_review_runner] 评审记录已发布: "
         f"{os.path.relpath(target, workdir)}（{len(data)} 字节）")
    return ".hermes/design-reviews/" + name + ".review.json"


# ── 状态输出与错误码归一 ─────────────────────────────────────────

def _emit_ok(stage, review_rel, final, doc_sha, model, provider) -> None:
    _emit({"status": "ok", "role": "design-review", "stage": stage,
           "review_path": review_rel,
           "verdict": final["verdict"], "model_verdict": final["model_verdict"],
           "p0": final["p0"], "p1": final["p1"],
           "sensitive_flags": final["sensitive_flags"],
           "doc_sha256": doc_sha, "model": model, "provider": provider})


def _emit_error(stage, code: str, detail: str) -> None:
    _emit({"status": "error", "role": "design-review", "stage": stage,
           "error": code, "detail": detail})


def _normalize_error_code(code: str) -> str:
    """复用 design_runner HTTP 层的错误码归一为 DD §2.3 词汇（detail 不变）：
    http_error_<N> → http_error；响应形态/信封类 → invalid_response。"""
    if code == "http_error" or code.startswith("http_error_"):
        return "http_error"
    if code in _CONTENT_SHAPE_CODES:
        return "invalid_response"
    return code


def _utc_now() -> str:
    """评审记录 created_at：UTC ISO-8601（秒级，Z 后缀）。"""
    return (datetime.datetime.now(datetime.timezone.utc)
            .replace(microsecond=0).isoformat().replace("+00:00", "Z"))


# ── 主流程 ───────────────────────────────────────────────────────

def run_review(args) -> int:
    """hermes_roles.py design-review 子命令入口。

    成功：stdout 一行 JSON 状态 + rc=0（rc=0 且 verdict=fail 也是正常执行
    ——主会话据此停下，不算子进程故障）。一切失败关闭路径（含预期内的
    IO/编码/URL 异常）：stdout 一行 JSON 错误状态 + rc=2，出网前拒绝的
    绝不出网。出网前顺序：workdir 存在 → 项目配置源绑定（复用
    load_design_config，只认项目自身配置）→ 评审三键解析 → 防自审 →
    参数互斥（hld 必带 --prd / prd 禁带 --prd）→ 评审名与目的地只读预检 →
    prompt/doc/prd 有界读取解码 → 组合输入（有界）→ key → 端点 → 出网。
    落盘时 publish_review 逐项重查 + 独占创建 + 写失败即删半截。"""
    stage = args.stage
    try:
        workdir = args.workdir
        if not os.path.isdir(workdir):
            raise DesignError("invalid_workdir", "--workdir 不是存在的目录")
        if stage not in HARD_ITEMS:
            raise DesignError("invalid_stage", "stage 必须是 prd、hld 或 short")
        cfg = design_runner.load_design_config(workdir)
        model, provider, base_url = resolve_review(cfg)
        assert_not_same_as_design(cfg, provider, model)
        prd_path = getattr(args, "prd", None)
        prd_file = getattr(args, "prd_file", None)
        if stage == "hld":
            if prd_file:
                raise DesignError("invalid_args", "stage=hld 禁止携带 --prd-file")
            if not prd_path:
                raise DesignError("prd_required",
                                  "stage=hld 必须提供 --prd（覆盖性核对）")
        elif stage == "short":
            if prd_path:
                raise DesignError("invalid_args", "stage=short 禁止携带 --prd")
            if not prd_file:
                raise DesignError("prd_required",
                                  "stage=short 必须提供 --prd-file（批准 PRD 绑定）")
        elif prd_path or prd_file:
            raise DesignError("invalid_args", "stage=prd 禁止携带 --prd/--prd-file")
        # 出网前只读预检目的地（已存在/目录健全/路径逃逸），绝不创建任何东西
        check_review_destination(workdir, args.review_name)
        prompt_data = design_runner._read_bounded(
            args.prompt_file, MAX_PROMPT_BYTES, "prompt_file")
        prompt_text = _decode_text(prompt_data, "prompt_file")
        doc_bytes = design_runner._read_bounded(args.doc, MAX_PROMPT_BYTES, "doc")
        doc_sha = design_runner._sha256_hex(doc_bytes)
        doc_text = _decode_text(doc_bytes, "doc")
        prd_sha = None
        prd_text = None
        if stage in ("hld", "short"):
            prd_bytes = design_runner._read_bounded(
                prd_path if stage == "hld" else prd_file,
                MAX_PROMPT_BYTES, "prd")
            prd_sha = design_runner._sha256_hex(prd_bytes)
            prd_text = _decode_text(prd_bytes, "prd")
        input_text, input_data = build_review_input(
            stage, prompt_text, doc_text, prd_text)
        input_sha = design_runner._sha256_hex(input_data)
        api_key = load_review_api_key(workdir, cfg)
        url, direct = design_runner.validate_endpoint(base_url)
        _log(f"[design_review_runner] 出网: stage={stage} "
             f"host={urllib.parse.urlsplit(url).hostname}"
             f" path={urllib.parse.urlsplit(url).path}"
             f" input_sha256={input_sha[:12]}… review={args.review_name}"
             f".review.json"
             f" transport={'direct-loopback' if direct else 'default'}")
        content = design_runner.call_endpoint(
            url, model, api_key, input_text, _request_timeout(cfg),
            direct=direct)
        # 解析 + 代码重算（模型输出只是数据；schema 外字段已在 parse 丢弃），
        # 然后落盘（publish_review 内部逐项重查 + 独占创建 + 写失败即删半截）
        obj = parse_verdict(content, stage)
        final = recompute_verdict(obj)
        record = {
            "stage": stage,
            "doc_path": args.doc,
            "doc_sha256": doc_sha,
            "prd_path": prd_path if stage == "hld" else (
                prd_file if stage == "short" else None),
            "prd_sha256": prd_sha,
            "verdict": final["verdict"],
            "model_verdict": final["model_verdict"],
            "checklist": final["checklist"],
            "p0": final["p0"],
            "p1": final["p1"],
            "sensitive_flags": final["sensitive_flags"],
            "model": model,
            "provider": provider,
            "created_at": _utc_now(),
        }
        review_rel = publish_review(
            workdir, args.review_name,
            json.dumps(record, ensure_ascii=False, indent=2) + "\n")
    except design_runner.DesignError as e:
        _emit_error(stage, _normalize_error_code(e.code), e.detail)
        _log(f"[design_review_runner] 拒绝: {e.code} — {e.detail}")
        return RC_FAIL
    except (OSError, ValueError, UnicodeError, http.client.HTTPException) as e:
        # 预期内的 IO/编码/URL 失败同样走 JSON rc=2，绝不裸 traceback
        _emit_error(stage, "unexpected", type(e).__name__)
        _log(f"[design_review_runner] 拒绝: unexpected — {type(e).__name__}")
        return RC_FAIL
    _emit_ok(stage, review_rel, final, doc_sha, model, provider)
    return 0
