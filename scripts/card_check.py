#!/usr/bin/env python3
"""card_check.py — 派单产出校验判定器（T-KIT-P2 任务卡 §2.2，纯标准库）

两个子命令：

    python card_check.py snapshot <project_dir>
        → stdout 一行：<HEAD sha 或 "none">\t<工作区指纹>
          工作区指纹 = md5("\n".join(sorted(status --porcelain 的行
                                     + 每个脏文件的内容 blob 行 "blob<sha>" )))
          脏文件清单来自 git ls-files -m -o --exclude-standard（已删除路径
          跳过）；内容哈希阶段失败时降级为纯状态行指纹（旧行为）。

    python card_check.py verdict <project_dir> <board> <task_id> <snapshot_before>
        → exit 0 = produced / exit 1 = EMPTY（零产出）/ exit 2 = skip（不适用）
          / exit 3 = 用法错误
        stdout 一行说明（会被写进看板评论）

三条硬约束（缺一不可，都有真实事故背书）：

1. 验证型卡只匹配**标题**，禁止匹配正文。实测：修复卡正文里天然含
   "验收/只读/对照实验"等词，连正文一起匹配会把修复卡误判成验证型卡
   → 放过零产出 → 假 done 直通。所以关键词只对 `Task <id>: <标题>` 行生效。

2. 快照必须由本脚本（Python）统一生成，bash 侧只负责原样带回。
   曾有实现让 bash 用 `git status --porcelain | md5sum` 自己算：
   bash 拿到 CRLF、Python 拿到 LF ⇒ 两侧指纹永不相同 ⇒ 判定恒为"有产出"
   ⇒ 守卫看着在、其实从未生效。所以 snapshot 与 verdict 的指纹算法
   必须是同一段 Python 代码（本文件的 _fingerprint），bash 一律透传字符串。

3. 判定器异常退出（非 0/1/2）必须由调用方显式降级（dispatch-lane.sh 守卫⑥
   的"非 0/1/2 → 视为 skip 但评论写明异常"分支），不许静默 fail-open。

判定顺序（不可换，见 verdict 的实现与任务书的 §2.2 表格）：

    1. SKIP_PRODUCE_CHECK=1                          → skip(2)
    2. 项目目录不是 git 仓库                          → skip(2)
    3. HEAD 变化                                     → produced(0)
    4. 工作区指纹变化                                 → produced(0)
    5. 审计卡（AUDIT_CARD=1 或标题含 [audit]）         → skip(2)（D6=B）
    6. 卡标题命中验证型关键词                          → skip(2)
    7. 取不到卡内容（show 失败/解析不到标题）           → EMPTY(1)（按有风险处理）
    8. 其余                                           → EMPTY(1)
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys

from wf_common import env, find_hermes, native_path

# 验证型关键词默认表（只匹配卡标题！），WF_VERIFY_KEYWORDS（逗号分隔）可覆盖
DEFAULT_VERIFY_KEYWORDS = "验收,巡检,复核,盘点,闭环,演练,审计,只读,排查,对照实验"

# 审计卡标记（D6=B）：标题含它 = 允许零改动完成。为什么还要第二个标记而不只靠
# 上面那组关键词——关键词是"猜卡的性质"，标记是"建卡人明确声明"，审计卡
# 标题未必带得上关键词（如「核对 jtdb 视图口径与 master 是否一致」）。
AUDIT_MARKER = "[audit]"

EXIT_PRODUCED = 0
EXIT_EMPTY = 1
EXIT_SKIP = 2
EXIT_USAGE = 3


def _run_git(project_dir: str, *args: str) -> tuple[int, str, str]:
    """在 project_dir 跑 git 命令，返回 (rc, stdout, stderr)。

    注意：输出不做任何换行翻译（text=True 但保原始字节再手动解码且不
    replace），后续指纹计算依赖 \n 严格分隔。subprocess 在 Windows 下
    默认会把 \r\n 保留原样（universal_newlines 不做 strip），手动 decode
    更可控。
    """
    try:
        proc = subprocess.run(
            ["git", "-C", project_dir, *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
        )
        return (
            proc.returncode,
            proc.stdout.decode("utf-8", errors="replace"),
            proc.stderr.decode("utf-8", errors="replace"),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, "", str(exc)


def _content_hashes(project_dir: str) -> list[str] | None:
    """脏文件内容 blob 行（"blob<sha>" 列表）；取不到时返回 None（调用方降级）。

    为什么必须配 ls-files 而不是 diff HEAD：实测 `git diff HEAD --name-only`
    对纯未跟踪文件返回空，而本指纹要解决的核心场景恰恰是"未跟踪文件被改
    内容"（`??` 状态行同样一字不变）。`git ls-files -m -o --exclude-standard`
    一次性给出「工作区修改过的已跟踪文件 + 未跟踪文件」，实测不含已删除
    文件；这里仍按存在性过滤兜底——hash-object 对已删除路径报
    fatal: could not open 'x' for reading (rc=128)，删除本身会体现在状态行
    （` D ...`），指纹照样变化，不损失检测能力。

    为什么逐个 hash-object 而不用 --stdin-paths 批量：后者对任一缺失文件
    会先输出部分结果再 fatal(rc=128)，半截输出比整体失败更危险。逐个跑
    （_run_git 自带 60s 超时与编码兜底），任一失败即整体降级（返回 None），
    绝不带着残缺数据 fail-open。
    """
    rc, out, _ = _run_git(project_dir, "ls-files", "-m", "-o", "--exclude-standard", "-z")
    if rc != 0:
        return None
    hashes: list[str] = []
    for path in out.split("\0"):
        if not path:
            continue
        if not os.path.isfile(os.path.join(project_dir, path)):
            continue
        rc_h, out_h, _ = _run_git(project_dir, "hash-object", "--", path)
        if rc_h != 0:
            return None
        hashes.append("blob" + out_h.strip())
    return hashes


def _fingerprint(project_dir: str, lines: list[str]) -> tuple[str, bool]:
    """工作区指纹：md5("\n".join(sorted(status 行 + 内容 blob 行)))。

    【硬约束 2 的落点】指纹算法只有这一份，snapshot 与 verdict 都走这里。
    porcelain 行内的 \r（Windows git 可能输出 CRLF）统一剥掉后再 join，
    保证同一次快照无论 bash 如何传递（echo/命令替换会碰行尾），
    Python 侧看到的都是规范的 LF 分隔序列。

    内容维度（T-KIT-D2-CARDCHECK-FP）：纯状态行指纹对「本来就是 ?? / M
    的文件被再改一次内容」完全盲——状态行一字不变 ⇒ 指纹不变 ⇒ 真干活
    的卡被判 EMPTY（真机事故：T-GZWHEADER-DEV-1-R2 返修卡只改两行断言
    被判零产出）。所以指纹掺入每个脏文件的内容 blob hash。内容哈希阶段
    失败时降级为纯状态行（旧行为）并返回 degraded=True，交由 verdict 在
    说明文本里留痕；绝不能因哈希失败就判 produced（fail-open）。
    """
    cleaned = [ln.rstrip("\r\n") for ln in lines if ln.strip()]
    blob_lines = _content_hashes(project_dir)
    degraded = blob_lines is None
    if blob_lines:
        cleaned = cleaned + blob_lines
    joined = "\n".join(sorted(cleaned))
    return hashlib.md5(joined.encode("utf-8")).hexdigest(), degraded


def cmd_snapshot(project_dir: str) -> int:
    """打印 "<HEAD sha 或 none>\t<指纹>"。git 不可用/非 git 仓库 → none\tnone。"""
    project_dir = native_path(project_dir)

    rc, out, _ = _run_git(project_dir, "rev-parse", "HEAD")
    head = out.strip() if rc == 0 else "none"

    rc_p, out_p, _ = _run_git(project_dir, "status", "--porcelain")
    if rc_p != 0:
        fp = "none"
    else:
        # splitlines 会把 CRLF 一起断行；_fingerprint 内部再剥 \r 兜底。
        # 快照行格式不变（bash 侧原样透传 "<HEAD>\t<指纹>"），降级信息
        # 无法进快照行，由 verdict 侧留痕。
        fp, _degraded = _fingerprint(project_dir, out_p.splitlines())

    print(f"{head}\t{fp}")
    return EXIT_PRODUCED


def _task_title(board: str, task_id: str) -> str:
    """取卡标题：`hermes kanban --board <board> show <task_id>` 输出里
    `Task <id>: <标题>` 行，取冒号后内容；取不到返回空串。

    【硬约束 1 的落点】只取这一行的标题部分，正文（Body: 之后）永远
    不参与关键词匹配——修复卡正文天然含"验收/只读"等词，混入正文
    会把修复卡误判成验证型卡。
    """
    hermes = find_hermes()
    try:
        proc = subprocess.run(
            [hermes, "kanban", "--board", board, "show", task_id],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
        )
        if proc.returncode != 0:
            return ""
        out = proc.stdout.decode("utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired):
        return ""

    m = re.search(rf"^Task\s+{re.escape(task_id)}\s*:\s*(.*)$", out, re.MULTILINE)
    if not m:
        return ""
    return m.group(1).strip()


def _verify_keywords() -> list[str]:
    raw = env("WF_VERIFY_KEYWORDS", DEFAULT_VERIFY_KEYWORDS)
    return [k.strip() for k in raw.split(",") if k.strip()]


def _audit_reason(title: str) -> str:
    """审计卡识别（D6=B）：返回非空串 = 本卡允许零改动完成。

    两种标记都是**显式声明**，不做任何自动猜测：
      - 环境变量 AUDIT_CARD=1（dispatch-lane 透传；手工派单可临时加）
      - 卡标题含 [audit]（大小写不敏感，随卡走，不用改环境）

    为什么需要它：只读/审计型卡（读代码写结论、查库出报告、核对口径）天然
    零改动，而守卫⑥唯一的产出信号是「HEAD/工作区有没有变」⇒ 必然判 EMPTY
    ⇒ block ⇒ 连续两次熔断。实测 t_cb5116ee 的两次 EMPTY 熔断就是这个原因，
    而它的三条验收其实早已在 origin/master 满足——卡被 block 与模型干得好
    不好无关，是判定器缺一档语义。

    为什么不直接放宽成"零改动也算完成"：那会让真正的假 done 全部放行。
    只读卡必须由建卡人写明标记，且放行时 verdict 说明会写进卡摘要留痕。
    """
    # 标题标记优先判定：卡标题是最可追溯的声明（会随卡展示给操作员），
    # 环境变量只是"这一轮全批都算审计卡"的临时手段。dispatch-lane 对标题卡
    # 也会把 AUDIT_CARD 置 1，若先看 env，摘要会误报成"环境变量声明"。
    if title and AUDIT_MARKER in title.lower():
        return f"卡标题含审计标记 {AUDIT_MARKER}"
    if os.environ.get("AUDIT_CARD") == "1":
        return "AUDIT_CARD=1 显式声明"
    return ""


def cmd_verdict(project_dir: str, board: str, task_id: str, snapshot_before: str) -> int:
    """三态判定。退出码即判定结果：0 produced / 1 EMPTY / 2 skip / 3 用法错误。"""
    # ---- 参数与快照格式校验（用法错误 → 3）----
    if not project_dir or not board or not task_id:
        print("用法错误：verdict 需要 <project_dir> <board> <task_id> <snapshot_before>")
        return EXIT_USAGE
    if "\t" not in snapshot_before:
        print(f"用法错误：snapshot_before 格式应为 <HEAD>\\t<指纹>，实际收到：{snapshot_before!r}")
        return EXIT_USAGE
    head_before, fp_before = snapshot_before.split("\t", 1)

    # ---- 判定顺序 1：显式跳过 ----
    # 为什么放第一位：操作员显式声明"这卡不用校验"（如跑在非 git 目录的旁路任务），
    # 优先级高于一切自动判定。
    if os.environ.get("SKIP_PRODUCE_CHECK") == "1":
        print("SKIP_PRODUCE_CHECK=1，按任务卡约定跳过产出校验")
        return EXIT_SKIP

    project_dir = native_path(project_dir)

    # ---- 判定顺序 2：非 git 仓库 → skip ----
    # 产出校验的物理前提是 git 快照可算；非 git 目录（如纯文档工作区）
    # 没有可比较的状态，判 EMPTY 只会制造噪音，判 skip 并留下说明。
    rc_is, out_is, _ = _run_git(project_dir, "rev-parse", "--is-inside-work-tree")
    if rc_is != 0 or out_is.strip() != "true":
        print(f"{project_dir} 不是 git 仓库，产出校验不适用")
        return EXIT_SKIP

    # ---- 快照 After ----
    rc_head, out_head, _ = _run_git(project_dir, "rev-parse", "HEAD")
    head_after = out_head.strip() if rc_head == 0 else "none"

    rc_fp, out_fp, _ = _run_git(project_dir, "status", "--porcelain")
    fp_after = "none"
    fp_degraded = False
    if rc_fp == 0:
        fp_after, fp_degraded = _fingerprint(project_dir, out_fp.splitlines())

    head_changed = (head_before != head_after)
    fp_changed = (fp_before != fp_after)

    # 内容哈希阶段失败（ls-files / 任一 hash-object 挂了）→ 指纹降级为纯
    # 状态行。这不影响 produced 判定方向（HEAD/状态行变化仍照常判 produced），
    # 但说明文本必须带降级提示留痕，不许静默降级。
    degraded_note = "（注意：内容哈希阶段失败，本次指纹降级为仅状态行）" if fp_degraded else ""

    # ---- 判定顺序 3/4：HEAD 或工作区指纹变化 → produced ----
    # 顺序 3（HEAD）先于 4（工作区）：提交是更强信号；只改文件未提交也要算
    # 产出（历史事故：改动只躺工作区、被下一个 worker 覆盖——工作区指纹
    # 正是为这种"提交了才算产出"的偏松口径兜底）。
    if head_changed or fp_changed:
        parts = []
        if head_changed:
            parts.append(f"HEAD {head_before} → {head_after}")
        if fp_changed:
            parts.append(f"工作区指纹 {fp_before} → {fp_after}")
        print(f"produced: {'；'.join(parts)}{degraded_note}")
        return EXIT_PRODUCED

    # ---- 判定顺序 5：审计卡（显式声明允许零改动）→ skip ----
    # 放在 produced 之后：真改了东西的审计卡照旧记 produced（更强的产出信号）；
    # 放在验证型关键词之前：标记优先于"猜"，两者都 skip 但说明文本要能区分。
    title = _task_title(board, task_id)
    audit = _audit_reason(title)
    if audit:
        print(f"audit skip：{audit}，允许零改动完成（HEAD/工作区快照已记录，可供人工复核）{degraded_note}")
        return EXIT_SKIP

    # ---- 判定顺序 6：卡标题命中验证型关键词 → skip ----
    if title:
        for kw in _verify_keywords():
            if kw in title:
                print(f"卡标题命中验证型关键词「{kw}」（验证型卡不要求 git 产出）")
                return EXIT_SKIP

    # ---- 判定顺序 7：取不到卡内容 → EMPTY（按有风险处理）----
    # 取不到标题有两种可能：看板命令挂了 / 解析格式漂移。这时没法证明它
    # 是验证型卡或审计卡，宁可按零产出处理（fail-closed），也不能放过假 done。
    if not title:
        print("EMPTY：取不到卡内容，按有风险处理（零产出 + 无法确认是否验证型）" + degraded_note)
        return EXIT_EMPTY

    # ---- 判定顺序 8：其余 → EMPTY ----
    print(f"EMPTY：HEAD 与工作区均无变化，判定零产出（卡标题：{title}）{degraded_note}")
    return EXIT_EMPTY


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return EXIT_USAGE
    cmd = argv[1]
    if cmd == "snapshot" and len(argv) == 3:
        return cmd_snapshot(argv[2])
    if cmd == "verdict" and len(argv) == 6:
        return cmd_verdict(argv[2], argv[3], argv[4], argv[5])
    print(__doc__)
    return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main(sys.argv))
