#!/usr/bin/env python
"""进度快照指纹器 — Hermes Workflow Kit（T-KIT-GATE-DEV-2）

hm-progress 的 monitor 依赖件：在 kanban-watchdog.py 之外补充「板限定的卡级稳定
指纹 + QA 结案证据指纹」。由 progress-tracker.sh 在 exec watchdog 之前调用
（同目录存在才跑；缺文件 = 旧部署/测试夹具，静默跳过），stdout 与 watchdog
指纹合并成 cron monitor 的变化探测输入。

设计约束（与 kanban-watchdog.py 同一 monitor 契约）：
  - 只读：只调 hermes kanban 的 list/show 只读子命令（--json），绝不写板。
    hm-progress 的唯一写路径是「卡上评论」，由 prompt 约束，本脚本不提供。
  - 输出确定性：不含时间戳；同快照逐字节稳定 → cron 指纹不变不唤醒（零 token）。
    卡上评论（show.comments）不参与指纹 → 评论不扰动。
  - 排序稳定：卡按 id 升序输出；QA 证据取该卡最近 run（kanban_db.list_runs 为
    ORDER BY started_at ASC, id ASC，本机源码核实 → 最近 run = 末元素），不依赖
    CLI 返回顺序。同计数但卡状态互换 → 指纹必变；同快照 → 指纹不变。
  - 退出码恒 0；自身异常输出 PROG_ERROR 行（沿用 watchdog 异常约定：下个 tick
    修复后该行自动消失）。

指纹行（全部板限定）：
  PROG_BOARD <board> cards=<活跃卡数> qa=<hm-verify 卡数>
  CARD <卡id> <status> <assignee>          —— 每张非终态卡一行；archived/cancelled 不出
  QA_EVIDENCE <QA卡id> <run_id> verdict=<v> dev=<dev卡> commit=<c> profile=<p> evidence=<e>
  QA_EVIDENCE <QA卡id> none                —— 该卡全部 run 都没有可认的 wf_qa_v1
  PROG_ERROR <上下文>                       —— 查询/解析/超时故障信号

QA 证据判别（TASK 实测契约，不能混为 QA；只看该卡最近一条 run = runs[-1]）：
  全部判据须同时成立：status=done、outcome=completed、profile=hm-verify、
  ended_at 非空、metadata.wf_qa_v1 为 dict 且 verdict=pass、dev_task_id 在
  卡 parents 内、commit 为 40/64 位小写 hex、evidence 为非空字符串。
  任一不成立（含没有 run）→ QA_EVIDENCE <卡id> none，绝不下翻旧 run。
  fixture DEV 卡从 ready 无 claim 强制结案的合成 run（status=completed、
  无 wf_qa_v1）绝不当 QA 证据报。

单文件部署件：bootstrap 只把它拷到项目 .hermes/scripts/，与 kanban-watchdog.py
同理不 import wf_common —— 宁可重复 _loads_tolerant 这十几行。

用法：python progress_snapshot.py --board <slug>  （--board 必填非空；缺失/空串
输出 PROG_ERROR，绝不跟随全局 current 指针）
"""
import json
import os
import re
import shutil
import subprocess
import sys

# hermes CLI 冷启动本机实测下限 ~21s，负载下可到 130s+；与 watchdog 同默认 240s。
CLI_TIMEOUT = int(os.environ.get("WF_CLI_TIMEOUT", 240))

# 终态卡不出指纹行（归档/取消后不再变化，留着只会让行集无限增长）。
# done 特意保留：DEV done ≠ QA pass，done 卡的待验收状态本身就是进度信号。
TERMINAL_STATUSES = {"archived", "cancelled"}

# QA 卡判据：assignee 精确等于 hm-verify（模板 12 口径；hm-* 是逻辑角色非真实 profile）。
QA_ASSIGNEE = "hm-verify"

# commit 指纹：git 完整 sha1(40) 或 sha256(64)，仅小写 hex。
_COMMIT_HEX = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


def _loads_tolerant(text: str):
    """解析 hermes CLI 的 JSON 输出，容忍前后夹带的非 JSON 噪音。

    本机 hermes 每次调用都往 stdout 打 "hermes: a source update could not be
    finished automatically ..." 一类提示（陈旧 update 锁残留），直接
    json.loads(stdout) 会被第一行噪音打崩。先试整体 json.loads（纯 JSON
    快路径不变）；失败后在「行首是 [ 或 {」处对从该字符起到文本末尾的
    后缀 raw_decode —— 后缀跨行，pretty-printed 的多行 JSON 也能整段解出
    （旧实现只喂单行，多行 JSON 必失败）。噪音里可能夹 [1m] 一类片段，
    从任意 [ 起会误得 [1]，故仍限定行首。只接受 list/dict。（单文件部署
    约束：与 kanban-watchdog.py 各持内联副本，不 import wf_common。）
    """
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    decoder = json.JSONDecoder()
    offset = 0
    for line in text.splitlines(keepends=True):
        stripped = line.lstrip()
        start = offset + (len(line) - len(stripped))
        offset += len(line)
        if not stripped or stripped[0] not in "[{":
            continue
        try:
            obj, _end = decoder.raw_decode(text[start:])
        except json.JSONDecodeError:
            continue
        if isinstance(obj, (list, dict)):
            return obj
    raise json.JSONDecodeError(
        f"输出里找不到合法 JSON（前 200 字：{text[:200]!r}）", text[:200], 0
    )


def _spawn(cmd, timeout):
    # UTF-8 显式解码：hermes CLI 输出 UTF-8；Windows 上 text=True 缺省用本地编码
    # （GBK），中文卡标题/证据路径会乱码甚至解码崩溃。errors=replace 保底不炸。
    return subprocess.run(cmd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


def find_hermes() -> str:
    """解析 hermes 入口：PATH → HERMES_HOME/bin → 本机默认安装位（同 watchdog）。"""
    for name in ("hermes", "hermes.exe"):
        p = shutil.which(name)
        if p:
            return p
    home = os.environ.get("HERMES_HOME") or str(
        Path_home())
    for cand in (
        _hermes_home_bin(home, "hermes.exe"),
        _hermes_home_bin(home, "hermes"),
    ):
        if cand:
            return cand
    return "hermes"


def _hermes_home_bin(home, name):
    from pathlib import Path
    if not home:
        return None
    p = Path(home) / "bin" / name
    return str(p) if p.exists() else None


def Path_home():
    from pathlib import Path
    return Path.home()


def _cli(board, sub_args):
    """跑一条只读 kanban CLI 子命令；返回 (data, err)。err 非 None 时 data 为 None。"""
    cmd = [find_hermes(), "kanban"]
    if board:
        cmd += ["--board", board]
    cmd += list(sub_args) + ["--json"]
    try:
        out = _spawn(cmd, CLI_TIMEOUT)
    except subprocess.TimeoutExpired:
        return None, f"cli_timeout={CLI_TIMEOUT}s"
    except OSError as e:
        return None, f"cli_{type(e).__name__}"
    if out.returncode != 0:
        return None, f"cli_exit={out.returncode}"
    try:
        return _loads_tolerant(out.stdout), None
    except json.JSONDecodeError:
        return None, "bad_json"


def _flat(v) -> str:
    """指纹值单行化：None→'-'，空白折叠成单空格（确定性；长 evidence 不截断）。"""
    if v is None:
        return "-"
    return " ".join(str(v).split()) or "-"


def card_lines(board):
    """卡级指纹行 + 本轮要查证据的 QA 卡 id 列表。

    US-01 验收对应：同计数但卡状态互换 → CARD 行必变（状态在行内）；
    同快照 → 逐字节稳定；查询异常 → PROG_ERROR 行（指纹里有信号）。
    """
    tasks, err = _cli(board, ["list"])
    if err:
        return [f"PROG_ERROR kanban_list {err}"], []
    if not isinstance(tasks, list):
        return ["PROG_ERROR kanban_list bad_shape"], []
    lines = []
    qa_cards = []
    for t in tasks:
        if not isinstance(t, dict):
            continue
        status = t.get("status") or "unknown"
        tid = t.get("id") or "?"
        if status in TERMINAL_STATUSES:
            continue
        assignee = t.get("assignee") or "-"
        lines.append(f"CARD {tid} {status} {assignee}")
        if assignee == QA_ASSIGNEE:
            qa_cards.append(tid)
    lines.sort()
    lines.insert(0, f"PROG_BOARD {board or '-'} cards={len(lines)} qa={len(qa_cards)}")
    return lines, sorted(qa_cards)


def qa_evidence_lines(board, qa_cards):
    """QA 结案证据指纹：每个 QA 卡一行。

    只看「最近一条 run」= runs[-1]（list_runs 按 started_at,id 升序 → 末元素
    即最近），不倒扫：末条 run 不满足全部判据（见模块头「QA 证据判别」）
    即报 none，绝不下翻旧 run。评论、事件、summary 等其余 show 字段一律
    不参与 → 评论不扰动。
    """
    lines = []
    for tid in qa_cards:
        data, err = _cli(board, ["show", tid])
        if err:
            lines.append(f"PROG_ERROR qa_show {tid} {err}")
            continue
        if not isinstance(data, dict):
            lines.append(f"PROG_ERROR qa_show {tid} bad_shape")
            continue
        runs = data.get("runs") or []
        r = runs[-1] if isinstance(runs, list) and runs else None
        md = r.get("metadata") if isinstance(r, dict) else None
        w = md.get("wf_qa_v1") if isinstance(md, dict) else None
        dev = w.get("dev_task_id") if isinstance(w, dict) else None
        commit = w.get("commit") if isinstance(w, dict) else None
        evidence = w.get("evidence") if isinstance(w, dict) else None
        parents = data.get("parents")
        if not (isinstance(r, dict)
                and r.get("status") == "done"
                and r.get("outcome") == "completed"
                and r.get("profile") == "hm-verify"
                and type(r.get("ended_at")) is int
                and r["ended_at"] > 0
                and isinstance(w, dict)
                and w.get("verdict") == "pass"
                and dev is not None
                and isinstance(parents, list) and dev in parents
                and isinstance(commit, str) and _COMMIT_HEX.fullmatch(commit)
                and isinstance(evidence, str) and evidence.strip()):
            lines.append(f"QA_EVIDENCE {tid} none")
            continue
        lines.append(
            f"QA_EVIDENCE {tid} {r.get('id', '?')}"
            f" verdict={_flat(w.get('verdict'))}"
            f" dev={_flat(dev)}"
            f" commit={_flat(commit)}"
            f" profile={_flat(r.get('profile'))}"
            f" evidence={_flat(evidence)}"
        )
    return lines


def snapshot_lines(board):
    lines, qa_cards = card_lines(board)
    if qa_cards:
        lines += qa_evidence_lines(board, qa_cards)
    return lines


def main() -> int:
    args = sys.argv[1:]
    board = None
    if "--board" in args:
        i = args.index("--board")
        if i + 1 < len(args):
            board = args[i + 1]
    # 板限定硬约束：--board 必须显式给且非空；绝不跟随全局 current 指针
    # （board=None 会令 _cli 省略 --board，CLI 侧退回 current，指纹跨板漂移）。
    if not board or not board.strip():
        out = ["PROG_ERROR missing_board_arg"]
    else:
        try:
            out = snapshot_lines(board)
        except Exception as e:  # noqa: BLE001 — 快照永不崩，异常即信号（watchdog 同款约定）
            out = [f"PROG_ERROR {type(e).__name__}"]
    print("\n".join(sorted(set(out))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
