#!/usr/bin/env python3
"""hermes_roles.py — hermes 双车道角色解析器（progress=推进车道 / review=审查车道）+ 可选 design 草稿子进程入口.

把「该车道用什么模型参数」的解析与「真正调 hermes 跑审查」收敛进一个脚本，
契约由 tests/test_hermes_roles.py 固定（TDD：先落测试后实现）。

子命令：
  resolve --role progress|review
      纯解析：不调 hermes 可执行、不出网。stdout 打一行 JSON 单对象
      （日志一律走 stderr，保证 stdout 可被机器 json.loads）：
          {"status": ..., "args": [...], "role": ...}
      status 与退出码：
          explicit      rc=0  args=["--model", <M>, "--provider", <P>]
          inherit-main  rc=0  args=[]（两角色通用：继承主车道，不传模型参数）
          disabled      rc=2  总开关 WF_HERMES_ROLES_ENABLE=0，或 model 值本身
                              为 "disabled"（车道显式关闭）——压过一切配置
          unconfigured  rc=2  model/provider 全空
          invalid       rc=2  半配置：model/provider 只配一边
      失败态 stdout 也必须给出 JSON 状态——「clear status」的落点。

  review --prompt-file <文件> --workdir <目录>
      以 [WF_HERMES, "chat", "--oneshot", "--query-file", <文件>, "--in", <目录>,
      *resolve_args] 调 hermes 可执行（resolve_args 即 review 车道的 resolve 产出；
      inherit-main 时为空）。--prompt-file 落为 --query-file，--workdir 落为 --in，
      两者原样透传不做归一。退出码**原样透传**，stdout/stderr 透传 hermes 输出。
      先 resolve，失败态（disabled/unconfigured/invalid）同样打 JSON 退出 2，
      不碰 hermes。API key（HERMES_API_KEY 等）绝不落命令行——hermes 从
      环境变量自取密钥。

  design --stage hld|dd --prompt-file <文件> --workdir <项目> --draft-name <名字>
      [--approved-hld <文件> --approved-hld-sha256 <HEX>]
      hm-design 设计草稿子进程（S3 可选，纯文本）。实现收敛在 design_runner.py，
      本脚本只做参数转发（懒加载，resolve/review 既有路径零改动）。配置三键
      WF_HERMES_DESIGN_MODEL / WF_HERMES_DESIGN_PROVIDER / WF_HERMES_DESIGN_BASE_URL
      必须成组显式给出；**不支持 inherit-main**（design 不继承主车道）；
      disabled/unconfigured/invalid（半配置）一律 rc=2 绝不出网。API key 走
      WF_HERMES_DESIGN_API_KEY 或 WF_HERMES_DESIGN_KEY_FILE（相对 --workdir
      解析），绝不落命令行/日志/状态输出。DD 阶段必须提供主会话声明批准的
      HLD 文件与其精确 SHA256，不符在任何网络请求之前拒绝；实际发给模型的
      DD 输入由 design_runner.build_model_input 确定性组合（stage 标记 +
      prompt 原文 + 批准摘要行 + 通过摘要校验的 HLD 字节解码为 UTF-8 的原文），
      input_sha256 是这份组合输入的摘要，组合总量有硬上限。批准语义边界：
      approval_sha256 只做字节级绑定/完整性，**不构成「人类已批准」的证据**
      （调用方主会话是受信主体，批准留痕在主会话流程）。出网纪律：HTTP 状态
      必须恰好 200、重定向一律不跟随、回环端点直连传输；provider/网络错误
      只给固定脱敏短语。草稿目的地两段式校验（出网前只读预检，不创建任何
      东西；落盘时逐项重查 + 独占创建，绝不覆盖既有目标）。配置源绑定：
      design 只认项目自身配置——缺省读 <workdir>/.hermes/config/wf.env；
      显式 WF_ENV_FILE 必须位于 --workdir 项目内（套件安装树或其它项目
      一律 config_binding_invalid 拒绝启动），绝不静默读错项目的配置。
      design 的任何配置都不改写主会话（Claude）自身的模型/供应商——主车道
      没有任何 override 入口。草稿只落项目 .hermes/design-drafts/。

配置键（环境变量，与 wf.env 同名等价；优先级沿用 kit 约定：环境变量 > wf.env，
经 wf_common.env 收口）：
  WF_HERMES_ROLES_ENABLE      总开关，"0"=整体关闭（配置再全也是 disabled）
  WF_HERMES                   hermes 可执行路径（留空探测；见 wf_common.find_hermes）
  WF_HERMES_PROGRESS_MODEL / WF_HERMES_PROGRESS_PROVIDER    progress 显式配置
  WF_HERMES_REVIEW_MODEL / WF_HERMES_REVIEW_PROVIDER        review 显式配置
  两个 MODEL 键都认特殊值（两角色通用）：inherit-main=继承主车道（provider
  无意义，忽略）；disabled=本车道关闭；其余值=显式模型名
  WF_HERMES_DESIGN_MODEL / PROVIDER / BASE_URL   design 显式三键（成组必需，
                                     不支持 inherit-main；详见 design_runner.py）
  design 配置源绑定：缺省读 <workdir>/.hermes/config/wf.env（项目自身），
  显式 WF_ENV_FILE 必须位于 --workdir 项目内，否则 design 拒绝启动
  （config_binding_invalid），绝不静默读套件或其它项目的配置

判定顺序：disabled（总开关或 model 值）最优先；特殊值 inherit-main 短路半配置
检查（此时 provider 无意义，忽略，两角色通用）；其余 explicit > invalid > unconfigured。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys

import wf_common

OK_STATUSES = ("explicit", "inherit-main")
RC_FAIL = 2  # 与 dispatch-lane.sh「参数或环境错误」对齐


def _log(msg: str) -> None:
    """日志只走 stderr：stdout 是机器可读的 JSON 通道，绝不能混入日志。"""
    print(msg, file=sys.stderr)


def _emit(status: str, role: str, model_args: list) -> None:
    """stdout 打一行 JSON 状态对象（失败态也必须给，保证可被 json.loads）。"""
    print(json.dumps({"status": status, "role": role, "args": model_args}))


def _pair_status(model: str, provider: str):
    """model/provider 成对判定：全空=unconfigured，成对=explicit，半配置=invalid。"""
    if model and provider:
        return "explicit", ["--model", model, "--provider", provider]
    if model or provider:
        return "invalid", []
    return "unconfigured", []


def resolve_role(role: str, cfg: dict):
    """解析车道角色 → (status, model_args)。纯读配置，绝不调用 hermes 可执行。"""
    if wf_common.env("WF_HERMES_ROLES_ENABLE", "", cfg=cfg) == "0":
        return "disabled", []
    if role == "progress":
        model = wf_common.env("WF_HERMES_PROGRESS_MODEL", "", cfg=cfg)
        provider_key = "WF_HERMES_PROGRESS_PROVIDER"
    else:
        model = wf_common.env("WF_HERMES_REVIEW_MODEL", "", cfg=cfg)
        provider_key = "WF_HERMES_REVIEW_PROVIDER"
    # 特殊值两角色通用，均先于成对判定短路（inherit-main 时 provider 无意义，忽略）：
    #   disabled      本车道显式关闭 → rc=2（review 子命令据此不调 hermes）
    #   inherit-main  继承主车道 → 不传任何模型参数
    if model == "disabled":
        return "disabled", []
    if model == "inherit-main":
        return "inherit-main", []
    return _pair_status(model, wf_common.env(provider_key, "", cfg=cfg))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hermes_roles.py",
        description="hermes 双车道角色解析器（progress=推进 / review=审查）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_resolve = sub.add_parser(
        "resolve", help="解析车道模型参数（纯解析，不调 hermes 不出网）")
    p_resolve.add_argument("--role", required=True, choices=("progress", "review"))

    p_review = sub.add_parser("review", help="以解析出的参数调 hermes 跑一次审查")
    p_review.add_argument("--prompt-file", required=True)
    p_review.add_argument("--workdir", required=True)

    p_design = sub.add_parser(
        "design", help="hm-design 设计草稿子进程（S3 可选，纯文本，显式配置才可用）")
    p_design.add_argument("--stage", required=True, choices=("hld", "dd"))
    p_design.add_argument("--prompt-file", required=True,
                          help="主会话准备好的 prompt 文件（有界文本，来源证据由主会话内联）")
    p_design.add_argument("--workdir", required=True,
                          help="目标项目根（草稿落 <workdir>/.hermes/design-drafts/）")
    p_design.add_argument("--draft-name", required=True,
                          help="草稿文件名（只取 basename，必须 .md 结尾）")
    p_design.add_argument("--approved-hld",
                          help="仅 DD：主会话声明已批准的 HLD 文件路径")
    p_design.add_argument("--approved-hld-sha256",
                          help="仅 DD：该批准 HLD 文件的精确 SHA256（64 位十六进制；"
                               "绑定进 DD 模型输入，不构成人类批准证明）")
    return parser


def main(argv=None) -> int:
    args = _build_parser().parse_args(argv)

    if args.command == "design":
        # hm-design 设计草稿子进程：实现收敛在 design_runner.py（纯文本、
        # OpenAI 兼容 HTTP、纯标准库；无 SDK、无 shell、无看板、无派单）。
        # 懒加载：resolve/review 既有路径不 import 它，契约零改动。派发
        # 必须先于主流程的套件级 load_config()：design 的配置源由
        # design_runner.load_design_config 按 --workdir 绑定重选（只认项目
        # 自身配置），主流程绝不能先把 WF_ENV_FILE/套件级缺省那份**未绑定**
        # 的配置读一遍再派发——否则外来路径在绑定校验之前已被打开（先读
        # 后拒 = 读错了配置）。失败态（配置源绑定无效/disabled/unconfigured/
        # invalid 半配置/缺 key/DD 缺批准 HLD）由 design_runner 统一 stdout
        # JSON + rc=2，在出网前拒绝的绝不出网。
        import design_runner
        return design_runner.run_design(args)

    cfg = wf_common.load_config()

    if args.command == "resolve":
        status, model_args = resolve_role(args.role, cfg)
        _emit(status, args.role, model_args)
        return 0 if status in OK_STATUSES else RC_FAIL

    # review：先解析，失败态带状态退出，不碰 hermes
    status, model_args = resolve_role("review", cfg)
    if status not in OK_STATUSES:
        _emit(status, "review", model_args)
        return RC_FAIL

    hermes = wf_common.find_hermes(cfg=cfg)
    cmd = [hermes, "chat", "--oneshot",
           "--query-file", args.prompt_file,
           "--in", args.workdir,
           *model_args]
    _log(f"[hermes_roles] review 调用: model_source={status}, {' '.join(cmd)}")
    completed = subprocess.run(cmd)  # stdout/stderr 原样透传，不捕获
    return completed.returncode


if __name__ == "__main__":
    sys.exit(main())
