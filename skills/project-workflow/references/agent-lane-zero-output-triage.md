# 编码 lane「零产出」三态排查（EMPTY / 半成品 / 假 done）

派单器 `.hermes/scripts/dispatch-lane.sh` 收尾会对比派单前后快照，判 `EMPTY` 就把卡 block。EMPTY 有多个互不相干的根因，**先取证分类，再决定改什么**——把它们都当成「任务卡写得不清楚」去改卡，会连改几版仍然 EMPTY。

## 第 1 步：拿到被 `| tail` 截掉的正文

派单进程的完整输出落在 `~/AppData/Local/hermes/logs/process-results/proc_<session_id>.json`（`session_id` 就是 background 进程 id）。终端里只看到最后几十行，但 JSON 里是全文：

```python
import json
d = json.load(open(r"C:\Users\<user>\AppData\Local\hermes\logs\process-results\proc_<id>.json",
                   encoding="utf-8", errors="replace"))
out = d["output"]
print(out[:6000])
```

里面依次含：claim 输出、`Workspace:` 行、角色加载行，以及 claude 的 result JSON（`stop_reason`、`usage`、`total_cost_usd`、`permission_denials`、最终文本）。

## 第 2 步：看 `permission_denials`（最常见的 EMPTY 根因）

`permission_denials` 非空 = 工具被权限墙拒，不是任务内容没传到。

- `tool_name: "PowerShell"` → 白名单缺项。`WF_CLAUDE_ARGS` 默认是 `--allowedTools Bash,Read,Write,Edit,MultiEdit,Grep,Glob`；Windows 上模型常反射性用 PowerShell 做 `Copy-Item`/`Test-Path`，于是每次都被拒，worker 结论化成「shell 全被拦」，最后交一份要人手工跑的命令清单，工作区零改动。
- `tool_name: "Bash"` → 命令形式违规（交互式命令、超长 heredoc、被禁的删除操作等），看 `tool_input.command` 的原文判断。

修法（两件一起做，缺一件还会复发）：

```bash
WF_CLAUDE_ARGS="--allowedTools Bash,PowerShell,Read,Write,Edit,MultiEdit,Grep,Glob" \
  TMPDIR="C:/Users/<user>/AppData/Local/hermes/cache/scratch" \
  bash .hermes/scripts/dispatch-lane.sh <task_id> cc-<角色> '<≤4KB 指令>' "<repo>" <board>
```

任务卡里写死工具口径：

- shell **只用 Bash**（本机 git-bash，POSIX：`cp`/`md5sum`/`diff`/`grep`/`ls`），不要用 PowerShell；
- **Bash 若也报权限错，必须真调一次看到错误再退回 `Read` + `Write` 逐文件搬运**——凭猜测宣称「shell 不可用」是禁止项，它会把一次可修复的权限缺项变成一轮无效交付。

## 第 3 步：看路径落点（第二常见根因）

派单器会打印 `Workspace: <repo>\.worktrees\<task_id>`——那是 `workspace_kind=worktree` 时为该卡建的空 worktree。worker 若照这行写路径，产物全落空 worktree，主仓快照当然不变。

对策：任务卡与提示词都写主仓绝对路径（`D:/MyCode/<repo>/...`），并显式写上「不要动 `.worktrees/<task_id>`」。复核时同时看两处：主仓 `git status --porcelain`、`.worktrees/<task_id>/git status`。

## 第 4 步：排除「任务内容本身没传进去」

- 内联指令超 ~4KB、用 `$(cat 文件)` 把整份需求塞进命令行、或用 `--system` 传约定（Claude Code 不支持，静默忽略）——都会被无声丢掉。正确姿势：内容落盘 `TASK.md`，命令只给「读 TASK.md 并执行」。
- **要写的代码/SQL 不要内联在派发命令里**：shell 单引号会吃掉 SQL 的空串字面量 `''`，命令到 worker 手里已变形（表现为 worker 反复读文件、或改写后 diff 出现奇怪的引号）。把「改前 / 改后」原文放进任务卡代码块，配 `文件:行号`，提示词只引用卡路径。

## 第 5 步：重派的前置清理

1. `hermes kanban --board <板> unblock <task_id>`（EMPTY 时派单器已自动 block；blocked 卡不 unblock 会被守卫②拒派，只能 `FORCE_DISPATCH=1` 硬闯，不推荐）。
2. 确认无并行 lane：`process_manage list`，同一 solution 的构建/`obj`/`bin` 不能两路同时跑。
3. 重派前先记录**验收基线**（待复制文件的 md5、目标目录文件数、测试用例数），重派完成后逐项对照，别只看「有改动」。

## 验收侧：EMPTY 之外的两种「假绿」

- **半成品**：worker 只做了前半（如只写代码没补 `.sql`/资源文件），构建与单测全绿——`<None Update …>` 对不存在的文件是静默无操作，替身又把文件加载顶掉了。验收必须自己数目标目录文件数 + 逐文件 md5 对照 + 数构建输出目录。
- **假 done**：核心 `catch` 吞异常返回空统计，调用方的 `if (count == 0)` 把异常渲染成「没有数据」。沿「异常 → 返回值 → 调用方分支」逐条走一遍，并核对改造前每个失败路径的 UI/日志文案。
