#!/usr/bin/env python3
"""card-sentinel.py — 看板哨兵判定器（T-KIT-P3A 任务卡 §2.1，纯标准库）

定时扫板，把符合条件、assignee 属于车道前缀（cc- = Claude 车道；cx-* 路由已废止，
v5.0-P20 单车道）的 ready 卡交给派单器（scripts/dispatch-lane.sh，T-KIT-P2 交付）。判定流程顺序不可换：

    1. hermes kanban list --json 取卡（find_hermes() 已处理 MSYS/.exe 归一）
    2. 只要 status == "ready"；claimed（= running）打印 SKIP claimed 后跳过
    3. 只碰 assignee 以 WF_AGENT_PREFIX（默认 cc-，逗号可配）开头的卡，其余一律不动
    4. 冷却：cooldown[tid] 未到期 → SKIP cooldown
    5. 熔断：fails[tid] >= WF_FAIL_FUSE → block(needs_input) + SKIP fused
    6. 并发：全局 running >= WF_MAX_CONCURRENT → SKIP global-limit；
       同 agent running >= WF_MAX_PER_AGENT → SKIP agent-busy
    7. 通过 → 本批候选；候选集在循环结束后**并行**交给 dispatch-lane.sh
       （同一块板同时只允许一个哨兵实例：板级文件锁，见 _acquire_tick_lock）

为什么派单要并行：WF_MAX_CONCURRENT=2 + WF_MAX_PER_AGENT=1 的语义就是
"上限内多个 worker 可以同时跑"。原实现串行 subprocess.run，第二张卡必须等
第一张 worker 跑完（实测 75s + 100s 串成 4 分钟），并发上限形同虚设。
并行后同一轮就能把不同 assignee 的卡同时派出去。

为什么必须有板级锁：两个哨兵实例同时 list 时都会看到同一张 ready 卡，
claim 前的状态检查也都是 ready，于是同一张卡被派两次（实测 verify-dual 板：
cc 卡 1 秒内被两条哨兵各派一次，两个 claude 并在同一个仓库里写）。
`hermes kanban claim` 不保证"只有一个人 claim 成功"，互斥只能加在哨兵之间。

两条铁律的落点：

- 为什么必须落盘（state 用 os.replace 原子写）：cron 每轮都是新进程，
  内存计数必清零——不落盘就会无限重派同一张失败卡。
- 为什么只碰 cc- 前缀：网关内置 dispatcher 只会 spawn Hermes profile
  （profile_exists 硬闸门），真 profile 名（hm-*）的卡它自己会派，哨兵再碰
  就是双写；cc-* 路由键网关永远派不出去，只有哨兵会派。cx-* 路由已废止
  （v5.0-P20 Claude 单车道），哨兵不再派（派单器也在 claim 前 rc=2 拒收）。

CLI：
    python scripts/card-sentinel.py [--board B] [--dry-run] [--state PATH]
                                   [--max-concurrent N] [--max-per-agent N]

--dry-run 只打印计划（WOULD_DISPATCH / SKIP），不写 state、不调派单器、不动卡。

退出码：0 正常（含 0 张可派）/ 2 环境错误（找不到 board、hermes 不可执行、
state 目录不可写）。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from wf_common import env, find_hermes, load_config, loads_tolerant
# 审计标记只有一处定义（card_check.AUDIT_MARKER），哨兵与判定器不许各写一份。
from card_check import AUDIT_MARKER

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPT_DIR)

DEFAULT_AGENT_PREFIX = "cc-"
DEFAULT_FAIL_FUSE = 3
DEFAULT_MAX_CONCURRENT = 2
DEFAULT_MAX_PER_AGENT = 1
DEFAULT_COOLDOWN_SECONDS = 300

DISPATCH_PROMPT = "请按任务卡 {tid} 的 TASK.md 执行；完成后提交并打印改动清单。"

# 正文内联上限：卡正文要经 bash 参数传给 dispatch-lane 再写进 TASK.md，
# Windows CreateProcess 命令行上限 32767 字符，留足余量取 6000。
MAX_PROMPT_CHARS = 6000

EXIT_OK = 0
EXIT_ENV = 2


def build_prompt(card: dict, tid: str) -> str:
    """把卡标题 + 正文编成派单提示词。

    【实测缺陷 T-KIT-P5A】原实现恒用 DISPATCH_PROMPT —— worker 拿到的
    唯一指令是"请按任务卡 {tid} 的 TASK.md 执行"，而 dispatch-lane 写出的
    TASK.md 里也只有这一句，正文从未到过 worker。claude 只能到处翻 DB/
    翻 .hermes/tasks 找需求，几百秒零产出被守卫⑥判 EMPTY 反复熔断。
    worker 无法访问看板（-p 非交互下 hermes CLI 会撞审批墙），正文必须内联。
    """
    title = str(card.get("title") or "").strip()
    body = str(card.get("body") or "").strip()
    if not body:
        return DISPATCH_PROMPT.format(tid=tid)
    if len(body) > MAX_PROMPT_CHARS:
        body = body[:MAX_PROMPT_CHARS] + "\n\n…（正文过长已截断，完整内容见看板卡）"
    head = f"任务卡 {tid}：{title}" if title else f"任务卡 {tid}"
    # 审计卡（D6=B）：零改动是被允许的，必须提前说清——否则 worker 会硬造一个
    # 改动来"证明自己干了活"，把只读审计变成改代码。判定侧靠 card_check 的
    # AUDIT_MARKER，这里只负责把规则告诉工人。
    audit_note = ""
    if AUDIT_MARKER in title.lower():
        audit_note = (
            f"（本卡带审计标记 {AUDIT_MARKER}：允许零改动完成，不要为了凑产出而改文件；"
            "结论与证据直接打印在最终输出里。）\n\n"
        )
    return f"{head}\n\n{audit_note}{body}\n\n完成后提交并打印改动清单。"


def resolve_workdir(card: dict) -> str:
    """派单工作目录：卡上的 workspace dir 优先，否则套件仓根。

    【实测缺陷】原实现恒传 REPO_ROOT，卡上 `--workspace dir:...` 被忽略，
    worker 在自己仓库里改文件、卡要求的目标文件在工作目录外 → 干不出来
    还被判零产出。kanban list --json 已返回 workspace_kind/workspace_path，
    无需额外查库。
    """
    kind = str(card.get("workspace_kind") or "").strip()
    path = str(card.get("workspace_path") or "").strip()
    if kind == "dir" and path and os.path.isdir(path):
        return path
    return REPO_ROOT


class EnvError(Exception):
    """环境错误（找不到 board / hermes 不可执行 / state 目录不可写）→ exit 2。"""


def iso_now() -> str:
    """ISO 时间戳带本地时区偏移（schema 要求 +08:00 形态）。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def state_path() -> str:
    """state 落盘路径：WF_STATE_FILE 优先，缺省 <repo>/logs/sentinel_state.json。"""
    custom = env("WF_STATE_FILE", "")
    if custom:
        return custom
    return os.path.join(REPO_ROOT, "logs", "sentinel_state.json")


def load_state(path: str) -> dict:
    """读 state；不存在/损坏 → 空骨架（沿用固定 schema 键位）。"""
    st: dict = {"cooldown": {}, "fails": {}, "dispatched_total": 0}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            st.update(data)
    except (OSError, json.JSONDecodeError):
        pass
    if not isinstance(st.get("cooldown"), dict):
        st["cooldown"] = {}
    if not isinstance(st.get("fails"), dict):
        st["fails"] = {}
    if not isinstance(st.get("dispatched_total"), int):
        st["dispatched_total"] = 0
    return st


def save_state(path: str, state: dict) -> None:
    """state 原子落盘（os.replace）。

    【铁律】cron 每轮都是新进程，内存计数必清零——不落盘就会无限重派
    同一张失败卡。所以每轮结束必写，且必须原子替换（半截 state 比没有
    state 更危险：fails 丢失等于熔断清零）。
    """
    directory = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load_cards(board: str, cfg: dict) -> list[dict]:
    """hermes kanban list --json 取卡。hermes 不可执行/输出非 JSON → EnvError。"""
    hermes = find_hermes(cfg=cfg)
    try:
        proc = subprocess.run(
            [hermes, "kanban", "--board", board, "list", "--json"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise EnvError(f"hermes 不可执行：{exc}")
    if proc.returncode != 0:
        raise EnvError(
            f"hermes kanban list 失败 rc={proc.returncode}："
            f"{proc.stderr.decode('utf-8', errors='replace').strip()[:200]}"
        )
    try:
        # 容忍 hermes 往 stdout 夹带的 update 提示行（见 wf_common.loads_tolerant）
        data = loads_tolerant(proc.stdout.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        raise EnvError(f"hermes kanban list --json 输出不是合法 JSON：{exc}")
    if isinstance(data, dict):
        # 防御性兼容：万一未来包装成 {"tasks": [...]}
        data = data.get("tasks") or data.get("cards") or []
    return [c for c in data if isinstance(c, dict)]


def block_fused(board: str, tid: str, fail_n: int, cfg: dict) -> None:
    """熔断落卡：block --kind needs_input（blocked 态等人工介入）。

    用法核对（实测 `hermes kanban block --help`）：签名是
        block [--ids ...] [--kind {...}] task_id [reason ...]
    `reason` 是 nargs='*' 的位置参数，**必须写在任何选项之前**——写成
    `block <tid> --kind needs_input <reason>` 时 argparse 报
    `unrecognized arguments: <reason>`，卡留在 ready（本轮 S5 实测：
    SKIP fused 打出来了、block 失败、status 仍 ready）。

    历史坑（同一行代码两次踩）：曾传 `-m <reason>` 被 argparse 拒收，而
    DEVNULL 把错误吞掉 → 熔断打印了 fused 却没 block。所以：位置参数在前、
    选项在后；错误必须可见（捕获 stderr 末行打印），block 失败不致命
    （卡还在 ready，下轮熔断判定会再试），但不许静默。
    """
    hermes = find_hermes(cfg=cfg)
    try:
        proc = subprocess.run(
            [hermes, "kanban", "--board", board, "block", tid,
             f"哨兵熔断：连续 {fail_n} 次派单失败，需人工介入",
             "--kind", "needs_input"],
            capture_output=True, text=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"ERROR block {tid}: {exc}")
        return
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()
        print(f"ERROR block {tid}: "
              f"{tail[-1] if tail else f'rc={proc.returncode}, 无输出'}")


def dispatch_card(tid: str, assignee: str, board: str, prompt: str,
                  workdir: str, ws_kind: str = "") -> int:
    """调派单器。返回 dispatch-lane.sh 退出码（0/1/3/其他，语义见其文件头）。

    不设 timeout：worker（claude -p）可能跑很久，串行等待是设计行为。
    路径铁律：dispatch-lane.sh 与 repo 都过原生归一（SCRIPT_DIR 由
    __file__ 派生，已是原生形态；REPO_ROOT 同理）。
    stdin=DEVNULL 是硬要求：cron 以关闭句柄启动本脚本时，子进程继承无效
    stdin 会让 CreateProcess 报 [WinError 6] 句柄无效（实测 682 行 tick.log
    里 359 行 rc=1 全是这个）。
    ws_kind 经环境变量传给派单器：派单器要用 claim 解析出的工作目录覆盖
    caller 传的仓库根，但必须知道卡是 dir/worktree 还是 legacy scratch
    （scratch 的 claim 目录是现建的空目录，不能当工作目录）。
    """
    bash = shutil.which("bash") or "bash"
    script = os.path.join(SCRIPT_DIR, "dispatch-lane.sh")
    child_env = dict(os.environ)
    if ws_kind:
        child_env["WF_CARD_WORKSPACE_KIND"] = ws_kind
    try:
        proc = subprocess.run(
            [bash, script, tid, assignee, prompt, workdir, board],
            stdin=subprocess.DEVNULL,
            stdout=None,
            stderr=None,
            env=child_env,
        )
        return proc.returncode
    except OSError as exc:
        print(f"ERROR {tid} dispatch-lane 启动失败：{exc}")
        return 2


def _acquire_tick_lock(lock_path: str):
    """板级互斥：同一块板同一时刻只允许一个哨兵实例派单。

    返回持有中的文件句柄（须活到进程结束，关闭即释放），抢不到返回 None。
    用操作系统文件锁而不是 PID 探活：进程崩溃时内核自动释放；而
    os.kill(pid, 0) 在 Windows 上不是探活，是直接杀进程，绝不能用。
    """
    fh = open(lock_path, "a+", encoding="utf-8")
    try:
        # 内容仅供排错（谁持锁），互斥靠锁本身
        fh.seek(0, os.SEEK_END)
        if fh.tell() == 0:
            fh.write(" ")
            fh.flush()
        fh.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    try:
        fh.seek(0)
        fh.truncate()
        fh.write(f"{os.getpid()} {iso_now()}\n")
        fh.flush()
    except OSError:
        pass
    return fh


def _int_env(name: str, default: int, cfg: dict) -> int:
    raw = env(name, str(default), cfg=cfg)
    try:
        return int(raw)
    except ValueError:
        print(f"ERROR 配置 {name}={raw!r} 不是整数，用缺省 {default}")
        return default


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        description="看板哨兵：扫板把 cc- 前缀 ready 卡交给派单器（T-KIT-P3A）")
    ap.add_argument("--board", default=None, help="板名（缺省取 WF_BOARD）")
    ap.add_argument("--dry-run", action="store_true",
                    help="只打印计划，不写 state、不调派单器、不动卡")
    ap.add_argument("--state", default=None, help="state 落盘路径")
    ap.add_argument("--max-concurrent", type=int, default=None,
                    help="全局最大并发（缺省取 WF_MAX_CONCURRENT，默认 2）")
    ap.add_argument("--max-per-agent", type=int, default=None,
                    help="单 agent 最大并发（缺省取 WF_MAX_PER_AGENT，默认 1）")
    args = ap.parse_args(argv)

    cfg = load_config()

    board = args.board or env("WF_BOARD", "", cfg=cfg)
    if not board:
        print("ERROR 环境错误：板名必填（--board 或 WF_BOARD；"
              "kanban/current 是全局指针会漂移，不许缺省）")
        return EXIT_ENV

    sp = args.state or state_path()
    max_concurrent = args.max_concurrent
    if max_concurrent is None:
        max_concurrent = _int_env("WF_MAX_CONCURRENT", DEFAULT_MAX_CONCURRENT, cfg)
    max_per_agent = args.max_per_agent
    if max_per_agent is None:
        max_per_agent = _int_env("WF_MAX_PER_AGENT", DEFAULT_MAX_PER_AGENT, cfg)
    # 车道前缀（逗号分隔）：cc- → Claude 车道（v5.0-P20 单车道，cx- 已废止）。
    # 空/全空项兜底用 DEFAULT_AGENT_PREFIX，避免 startswith(()) 恒 False 把
    # 所有卡静默判成 assignee-not-lane。
    prefix_raw = env("WF_AGENT_PREFIX", DEFAULT_AGENT_PREFIX, cfg=cfg) or ""
    prefixes = tuple(p.strip() for p in prefix_raw.split(",") if p.strip())
    if not prefixes:
        prefixes = tuple(p.strip() for p in DEFAULT_AGENT_PREFIX.split(",") if p.strip())
    fuse = _int_env("WF_FAIL_FUSE", DEFAULT_FAIL_FUSE, cfg)
    cooldown_s = _int_env("WF_COOLDOWN_SECONDS", DEFAULT_COOLDOWN_SECONDS, cfg)

    if not args.dry_run:
        # state 目录不可写 → 环境错误（dry-run 不落盘，不做此检查）
        try:
            os.makedirs(os.path.dirname(sp) or ".", exist_ok=True)
        except OSError as exc:
            print(f"ERROR 环境错误：state 目录不可写 {sp}：{exc}")
            return EXIT_ENV
        # 板级互斥：两个哨兵同时扫同一块板 → 同一张 ready 卡被派两次
        # （claim 不保证唯一成功，实测 verify-dual 板双派）。抢不到锁直接
        # 退出，不是错误——另一实例正在干这轮的活。
        tick_lock = _acquire_tick_lock(sp + ".lock")
        if tick_lock is None:
            print(f"SKIP tick-lock（另一哨兵实例正在派这块板：{sp}.lock）")
            print("TICK_SUMMARY dispatched=0 skipped=0 total_ready=0")
            return EXIT_OK
    else:
        tick_lock = None

    state = load_state(sp)
    cards = load_cards(board, cfg)  # EnvError → exit 2

    now = int(time.time())
    running = [c for c in cards if c.get("status") == "running"]

    dispatched = 0
    skipped = 0
    total_ready = 0
    # 本轮并发预算：已在跑的占用名额，剩下的是本批可派张数。
    slots = max(0, max_concurrent - len(running))
    picked_per_agent: dict[str, int] = {}
    candidates: list[tuple[str, str, str, str, str, int]] = []

    for card in cards:
        tid = str(card.get("id") or "")
        status = str(card.get("status") or "")
        # 非 ready 一律不碰，但 claimed（= running）必须打印——这是实测盲区：
        # claim_lock 未随 block 释放时，下轮哨兵命中"已 claim"却一行不打印，
        # 排错时只见无关卡输出，看不出"这张为什么没派"。（list --json 不返回
        # claim_lock 字段，claimed 的唯一可见形态就是 status == running，实测
        # 验证；claim_lock 分支保留为 schema 前向兼容，未来补字段时无需改码。）
        if status != "ready":
            if status == "running":
                print(f"SKIP {tid} claimed")
                skipped += 1
            continue
        total_ready += 1

        # ── 判定 2：已 claim 的跳过（打印见上，这里是字段级兼容）──
        if card.get("claim_lock"):
            print(f"SKIP {tid} claimed")
            skipped += 1
            continue

        # ── 判定 3：只碰车道前缀（cc-，逗号可配）──
        # 空 assignee / hm-* / 真 profile 名 / cx-* 一律不碰——真 profile 名的卡网关
        # dispatcher 自己会派，哨兵再派就是双写；cx-* 路由已废止（派单器同样
        # rc=2 拒收），所以这里是路由判定，不只是过滤。
        assignee = str(card.get("assignee") or "").strip()
        if not assignee.startswith(prefixes):
            print(f"SKIP {tid} assignee-not-lane")
            skipped += 1
            continue

        # ── 判定 4：冷却 ──
        if now < int(state["cooldown"].get(tid, 0)):
            print(f"SKIP {tid} cooldown")
            skipped += 1
            continue

        # ── 判定 5：熔断 ──
        # 熔断后不再派，除非 state 里该 tid 被清掉；同时落 block（needs_input）
        # 让卡离开 ready，等人工介入。
        fail_n = int(state["fails"].get(tid, 0))
        if fail_n >= fuse:
            print(f"SKIP {tid} fused (fails={fail_n} >= WF_FAIL_FUSE={fuse})")
            skipped += 1
            if not args.dry_run:
                block_fused(board, tid, fail_n, cfg)
            continue

        # ── 判定 6：并发上限（预算制）──
        # 名额 = 全局上限 - 已在跑的；本批每选中一张就扣一个名额，否则并行
        # 之后一轮会把超过上限的卡全派出去。per-agent 同理：running 里的 +
        # 本批已选中的一起算。
        if slots <= 0:
            print("SKIP global-limit")
            skipped += 1
            continue
        agent_running = sum(
            1 for c in running
            if str(c.get("assignee") or "").strip() == assignee)
        picked_agent = picked_per_agent.get(assignee, 0)
        if agent_running + picked_agent >= max_per_agent:
            print(f"SKIP {tid} agent-busy")
            skipped += 1
            continue

        # ── 判定 7：入选本批（dry-run 只打印，真跑先收集，循环后并行派）──
        slots -= 1
        picked_per_agent[assignee] = picked_agent + 1
        if args.dry_run:
            print(f"WOULD_DISPATCH {tid} {assignee}")
            dispatched += 1
            continue
        candidates.append((tid, assignee, build_prompt(card, tid),
                           resolve_workdir(card),
                           str(card.get("workspace_kind") or ""), fail_n))

    # ── 并行派单：块内每张卡的 dispatch-lane 各占一个线程 ──
    if candidates:
        print(f"PARALLEL {len(candidates)} 张卡同时派单"
              f"（max_concurrent={max_concurrent}, max_per_agent={max_per_agent}）")

        def _run(item):
            tid, assignee, prompt, workdir, ws_kind, _fail_n = item
            return dispatch_card(tid, assignee, board, prompt, workdir,
                                 ws_kind=ws_kind)

        with ThreadPoolExecutor(max_workers=len(candidates)) as pool:
            results = list(pool.map(_run, candidates))

        for (tid, _assignee, _prompt, _workdir, _ws_kind, fail_n), rc in zip(
                candidates, results):
            dispatched += 1
            if rc == 0:
                # 成功：清失败计数与冷却（连续失败才熔断，成功即归零）
                state["fails"].pop(tid, None)
                state["cooldown"].pop(tid, None)
                state["dispatched_total"] += 1
            else:
                # 1/3 = 产出校验未通过 / 守卫拒绝；其他（含 2）= 参数或环境错误
                # —— 都计一次失败并进冷却，防止下轮立即重派打转。
                if rc not in (1, 3):
                    print(f"ERROR {tid} dispatch-lane rc={rc} (unexpected), counted as fail")
                state["fails"][tid] = fail_n + 1
                state["cooldown"][tid] = now + cooldown_s

    if tick_lock is not None:
        try:
            tick_lock.close()
        except OSError:
            pass

    if not args.dry_run:
        state["board"] = board
        state["pid"] = os.getpid()
        state["updated_at"] = iso_now()
        state["last_tick"] = iso_now()
        try:
            save_state(sp, state)
        except OSError as exc:
            print(f"ERROR 环境错误：state 落盘失败 {sp}：{exc}")
            return EXIT_ENV

    # 机器可读汇总行：sentinel_tick.py 解析它写 tick.log
    print(f"TICK_SUMMARY dispatched={dispatched} skipped={skipped} "
          f"total_ready={total_ready}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
