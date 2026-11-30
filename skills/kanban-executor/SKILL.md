---
name: kanban-executor
description: "Use when 看板任务需要自动认领/巡检/回收. Kanban 任务生命周期自动化."
version: 1.1.4
platforms: [windows, linux, macos]
---

# Kanban Executor Skill

自动管理 Hermes Kanban 任务生命周期：派发路由、认领复核、超时回收、状态验证闭环。

> **机制事实源**：看板底层怎么运转（数据在哪、9 态状态机、dispatcher 选卡条件、锁与 TTL、
> 熔断与回收、排障直查 SQL）以 `references/kanban机制说明书.md` 为准（含文末"勘误与补录"节，
> 为 2026-10-13 对本机 Hermes 源码逐条核实后的修正）。本文件只写**操作规程**，不复述机制。

## 铁律（每条都有机制依据，违反即事故）

1. **每个 `hermes kanban` 子命令必须显式带 `--board <板>`**。`current` 指针是全局单值，
   不带板名的命令会静默打到别的板上（claim 尤其致命：日志写"claimed → running"，目标板纹丝不动，
   该卡还会被自动派单再派一次 → 双 worker 同写一份代码）。
   **给新项目建板时不要 `--switch`**：`boards create` 会顺手把全局 `current` 指针改到新板，
   别的项目正在跑的巡检从此静默盯错板；建完保留原指针，之后每条命令显式带 `--board <新板>`。
2. **assignee 是路由键，不是负责人备注**。本 kit 的外部执行者模式下，任务一律派给
   **非真实 profile 名**的 lane（如 `claude-code-lane`）——内置 dispatcher 的 profile 门会跳过
   这类卡，这是防"Hermes 自己抢单跑代码"的机制手段（说明书 §13.2 手段①，本机实测有效：
   `hermes kanban assignees` 里 `claude-code-lane` 显示 `ON DISK: no`）。
   **禁止把卡 assign 给 `default` 或任何真实 profile 名**，除非明确要走 Hermes 内置 worker。
   配套前提：本机 `kanban.default_assignee` 必须为空（否则无 assignee 的 ready 卡会被网关
   自动兜底派出，见说明书勘误 E4）。
3. **claim 后必须复核状态**。claim 会静默失败（错板、状态不满足、锁被占），失败时输出可能被
   丢弃；复核 = `hermes kanban --board <板> show <卡号>` 确认 `status=running` 且 `claim_lock` 归属正确。
4. **block 必须带 `--kind`**。依赖等待用 `--kind dependency`（落 `todo`，不进人工池）；
   等人工给信息用 `--kind needs_input`；临时故障用 `--kind transient`。无类型 block 会污染
   blocked 扫描池（说明书 §五）。
5. **`unlink` 前必须核验父卡产出已落盘**（git 实据，不看自报）。unlink 的瞬间子卡满足依赖条件，
   下一轮派单即认领——"双派双写"事故的经典触发路径（说明书 §6.3）。

## 核心能力

### 0. 建卡派发（S4 唯一入口 · 硬闸门）

**任何任务在写 TASK.md / 建 worktree / 派发编码代理之前，必须先 `hermes kanban --board <板> create` 上板。**
TASK.md 里的"当前状态"字段仅是缓存，看板才是唯一事实源；只写 TASK.md 不上板 = 漏板失职，
且 watchdog 巡检只扫**已在板上**的卡，从未上板的卡不会有任何机制兜底。

标准顺序（每张卡，命令照抄勿即兴发挥；`--board` 与 lane assignee 为铁律 1/2 要求）：

```bash
# ① 建卡 —— 拿到 t_xxxxxxxx 才算这张卡存在
hermes kanban --board <板> create "T-NNN: <动词+对象+结果>" \
  --body "TASK.md: <绝对路径> | 来源: <PRD/DD#章节> | files_scope: <边界>" \
  --assignee <lane名> \
  --workspace worktree --branch claude/<slug> \
  --idempotency-key T-NNN --initial-status running --json
#    ↑ 路由键（非真实 profile 名，防网关抢单）  ↑ 防重复建卡   ↑ 手动 claude -p 派发时用 running 占位，
#                                                              否则 ready 卡会被 dispatcher 认领后双跑

# ② 自验卡片确实在板上（输出必须含 ① 返回的 id，否则视为建卡失败）
hermes kanban --board <板> list --json | python -c "import sys,json;[print(t['id'],t['status'],t['title'][:40]) for t in json.load(sys.stdin) if t['id']=='<①返回的id>']"

# ③ 写 TASK.md 落盘 → 派发（dispatcher 自动认领，或手动 claude -p）

# ④ 编码代理收口后立即回板（完成验证闭环见 §4）
hermes kanban --board <板> complete <id> --summary "<验收结论>" --metadata '{"commit":"<hash>","changed_files":[...]}'
```

约束：
- 标题前缀 = 任务卡 ID（`T-003: ...`），看板 ↔ 任务卡双向可回溯
- `--idempotency-key` 一律填任务卡 ID，补账/重跑天然去重
- **`--initial-status running` 不能替代 `claim`**：无 `claim_lock/claim_expires` 的 running 卡
  会被 `reconcile_orphaned_running` 在 ~60 秒内打回 `ready`（`kanban_db_dispatch.py:852-913`）。
  running 占位只用于"建卡后立刻手动 `claude -p` 派发"的窗口期，占位后必须马上派发
- **会话收尾自查**：diff `.hermes/tasks/` 新增 TASK.md 与本会话建卡 id 清单，
  发现漏板的当场补建并回补状态，禁止留给下次
- 已合并的漏板历史任务补账：`create --initial-status running` 后立刻 `complete --summary "<commit+验收结论>"`；
  未验收完的建卡后 `block <id> --kind needs_input "<待办原因>"`，不许默默留在 ready

### 1. 悬空卡处置（Dangling-Ready）

```bash
# 查无 assignee 的 ready 卡（必须带板名）
hermes kanban --board <板> list --status ready --json
```

**处置策略**：
- 无 assignee 的 ready 卡 = 建卡遗漏路由键 → **补派 lane 名**（`assign <卡号> <lane名>`，
  lane 名须符合铁律 2），同时通知用户，不做静默兜底
- 有 lane assignee 但长期 ready → `tail <卡号>` 查事件流：`skipped_nonspawnable` = 外部执行者
  未取单（正常，等哨兵）；无事件 = 检查网关是否在跑（dispatcher 在网关里，网关停=不派单）
- **补派/认领前必须先查外部执行者进程**：`tasklist | grep -i claude`，或用
  `wmic process where "ProcessId=<pid>" get CommandLine` 取出命令行与卡体比对。
  `claude.exe -p "<卡体…>"` 在跑 = 该卡正在被外部 Claude Code 执行 → **禁止再 assign/claim**
  （双写同一文件的事故根因）。判据组合：进程活着 + 白名单源文件尚未落盘 + 仅 bin/obj 有近期
  写入 = 执行中，等它收尾。只有「无进程 + 白名单源文件 mtime 落不进该卡窗口」才算真未取单。
  说明：lane 卡（assignee=`claude-code-lane`）**不会**进脚本指纹（只有无 assignee 的 ready 卡才发
  CLAIM_PENDING），所以误派只可能来自 agent 自己的判断——本检查是本技能的义务，别指望指纹兜底。
  已耗过两轮（T-TM-4 / T-TM-7）误报「无外部执行者取单」，落地即按此查。
- ready + 反复 claim 报 `lock=<主机>:<PID>` = 孤儿锁 → 见「超时回收」第 3 步

### 2. 心跳与巡检

- lane worker（agent-bridge 后台任务）由哨兵脚本轮询 `~/.workbuddy/agent-bridge/tasks/*/status.json`
  判活：PID 死 → `BRIDGE_LANE_DEAD`；日志超阈值无更新 → `BRIDGE_LANE_STALE`
- **完成唤醒信号 `BRIDGE_LANE_DONE <task_id> <completed|failed>`**：claude-bg 经 task_dir/run.sh
  收割器包装，claude 退出必写终态进 status.json（旧版只在启动时写 running，完成后状态永远停留 →
  无人续接）。watchdog 对未确认终态报 DONE，巡检 agent 收到后：
  1. 读该任务目录 status.json / output.txt / claude.log 尾部；
  2. 反查看板卡（task_id 即卡号），走 §4 完成验证闭环，通过 comment+complete，失败 block；
  3. **处置完必须 `touch <task_dir>/ack`** —— 不写 ack 每轮巡检重复唤醒；验收没走完不许写 ack
     （只 touch 不验收 = 信号被吞，比不报更糟）。板外任务（无对应卡）同样验收或汇报后写 ack。
  4. 收割器上线前派发的存量任务（目录无 run.sh），status.json 若仍 running 但 PID 已死，
     按 BRIDGE_LANE_DEAD 处理：核对其 output.txt 实际产出，补写终态 + ack。
  ⚠ cron 的 monitor 脚本从 `HERMES_HOME/scripts/kanban-watchdog.py` 读取，改项目
  `.hermes/scripts/` 版本后必须同步拷贝（md5 核对一致才生效）。

#### 哨兵状态路径：全局 watchdog 与项目哨兵不是同一个文件

两个路径各自硬编码，不共享：

| 读/写方 | 路径 |
|---|---|
| `kanban-watchdog.py`（全局 cron） | `$HERMES_HOME/logs/sentinel_state.json` 的 **mtime**（可用 `WF_STATE_FILE` 覆盖） |
| `sentinel_tick.py`（项目内跑） | `<项目>/.hermes/logs/sentinel_state.json`（含 cooldown/fails/dispatched_total，是权威状态） |

后果：哨兵明明每 5 分钟在跑，全局巡检仍每轮报 `SENTINEL_DEAD no-state`；而 monitor 的指纹是确定的，所以不会反复唤醒（只多一行噪音，并把真信号 `ASSIGNEE_DRIFT` 淹淡）。
修法（不改全局脚本时）：给 cron 的哨兵入口加一层**包装壳**，tick 成功才补一个全局心跳——`"$PY" scripts/sentinel_tick.py "$@"; rc=$?; if [ "$rc" -eq 0 ]; then mkdir -p "$HERMES_HOME/logs"; touch "$HERMES_HOME/logs/sentinel_state.json"; fi; exit "$rc"`。
只报 `rc=0` 才 touch 是关键：失败时不 touch，旧 mtime 才能让 `SENTINEL_DEAD age=` 真报警。

#### 挂哨兵 cron 的两条硬约束（写错就永远装不上）

1. **schedule 是位置参数**，没有 `--every`：`hermes cron create "every 5m" --no-agent --name sentinel-<板> --script sentinel-<板>.sh --deliver local`。
2. **`--script` 只接受 `$HERMES_HOME/scripts/` 下的文件名**，不接受任意路径——项目里的 `sentinel_tick.py` 必须先放一个包装壳到 `$HERMES_HOME/scripts/`，再用文件名引用。

另：`--no-agent`（纯脚本、不烧 token）+ `--deliver local`（每 5 分钟的 TICK_SUMMARY 不往聊天里发）是哨兵的常规组合；`deliver=local` 不等于不执行，只是不投递。

#### 自测/冒烟类卡绝不上活板（哨兵会真的把它派出去）

只要板上有活着的哨兵 cron（每 5 分钟一跳），在这块板上建的**任何 ready + 车道前缀卡（`cc-*` 或 `cx-*`）都会被真派单** —— 包括你只为验证链路而建的 `[SMOKE]`/自测卡。实测形态：测试脚本在目标板建卡 → 哨兵把卡交给 `dispatch-lane.sh` → 真拉起 claude lane 在目标项目里干活；即便之后按纪律 kill 掉，token 已烧、文件可能已被改。

规矩三条：

1. **冒烟/自测一律上一次性临时板**（名字带唯一后缀：`verify-smoke-<pid>`、`<repo>-selftest-<时间戳>`），跑完 `hermes kanban boards rm <临时板> --delete`；临时板没有 cron 订阅，天然安全。
2. **用哨兵的 `--dry-run` 验证“看得见”，而不是真 tick**：`python scripts/card-sentinel.py --board <板> --dry-run` 会打印 `WOULD_DISPATCH <卡号> <assignee>` + `TICK_SUMMARY dispatched=N ...`，不写 state、不调派单器、不动卡。断言计划里出现该卡号即可。
3. **临时板删掉后不要用同名再建**（会落到归档库或直接报错）——下一轮换新后缀，不要重建同名板。

配套的 CLI 事实：任务 ID 形状是 `t_` + 8 位十六进制（共 10 字符，如 `t_a51d5d1a`）；写断言时正则要用 `t_[0-9a-f]{8}`，写 `{16,}` 之类会**静默抓不到**（变量为空 → 后续断言全错，看上去像“哨兵没看到卡”）。
- Hermes 内置 worker 的心跳走 `hermes kanban --board <板> heartbeat <卡号>`（worker 侧发）
- 每 15 分钟 cron 巡检（见兜底 watchdog）；`running` 卡超时判据 = claim TTL 15 分钟过期后仍未
  reclaim，或 `dispatch_stale_timeout_seconds`/`max_runtime_seconds` 命中

### 3. 超时与孤儿回收

**哨兵负责派，agent 只验收**：promote（父卡 done 后提子卡）、reclaim（过期/孤儿认领释放）、
并发熔断计数均由 `card-sentinel.py`（cron 每 5 分钟 `sentinel_tick.py`）承担；agent 收到
watchdog 信号后只处置三类：`SENTINEL_DEAD`（哨兵僵死 → 补跑 tick / 查 cron）、
`ASSIGNEE_DRIFT`（漂移卡会被网关抢单 → 立即 `assign` 回 `cc-` 前缀 lane）、`BLOCKED`
（按「完成验证闭环」与「超时与孤儿回收」处置）。不要在 agent 侧重复实现哨兵的派发动作。

| 情形 | 判别 | 处置 |
|------|------|------|
| 哨兵僵死（卡挂无人派） | watchdog 报 `SENTINEL_DEAD age=<sec>s`（state 文件超 900s 未 touch） | 先跑 `python scripts/sentinel_tick.py` 再复查；反复出现 → 查 cron 是否在 tick |
| `SENTINEL_DEAD no-state` | state 文件不存在 | **先分清两种部署形态**：哨兵与 watchdog 同目录（哨兵也跑在 `HERMES_HOME`）→ 跑一次 tick 就该消失；**哨兵跑在项目 `.hermes/` 而 watchdog 跑在 `HERMES_HOME` → 这个行永远不会自行消失**（两者路径不重合，见下"哨兵状态路径"段），不是 bug，需补全局心跳 |
| lane 进程已死（卡仍 running） | status.json 的 PID 不存活 | `reclaim <卡号>` 释放认领 → 重新派发 |
| 孤儿 claim_lock（卡 ready 但 claim 报 lock=） | **裸跑一次 claim（不要重定向输出）**看真实报错 | 确认锁主进程确已死亡 → `reclaim <卡号>`；**不要用 `unblock` 治孤儿锁**（卡不是 blocked 态，无效动作） |
| 卡超时（running 过久） | `show` 对比 `started_at`；或 `diagnostics` 列出活跃诊断项 | 可恢复 → `reclaim` 后重派；不可恢复 → `block --kind needs_input "需人工介入：XXX"` |
| 同因 block→unblock→再 block 循环 ≥2 次 | 卡自己掉进 `triage`（机制使然，非 bug） | 人工分诊：`specify` 细化或改派后 `promote`；看 `block_recurrences` 与 `block_loop_detected` 事件 |

**恢复路径命令族**（不存在 `reopen`，历史文档误用已清理）：
`promote`（todo/blocked→ready 手动提卡）、`unblock`（blocked/scheduled→ready，父卡未完成则回 todo）、
`reclaim`（释放过期/孤儿认领）。

### 4. 完成验证闭环

外部执行者完成任务后，必须验证产出再标记 complete：

```
0. git log --oneline -- <产出文件>   # 该文件最后一次提交是否就是本卡的产出
1. git diff --stat HEAD          # 确认有变更（实据，不看自报）
2. 项目编译命令                    # 编译通过
3. 核对 changed_files            # 与 TASK.md 一致
4. hermes kanban --board <板> complete <卡号> --summary "..." --metadata '{"changed_files":[...]}'
```

**收口（archive）前必须额外核验「产出已入库」**：卡标 done ≠ 代码已提交或已推送。
按产出文件反查提交并在推送后比对：

```bash
git log --oneline -1 -- <产出文件>                      # 拿到 commit
git merge-base --is-ancestor <commit> origin/<分支>   # 非 0 = 未推送
```

未推送就归档 = 卡没了、代码还在本地，追责链断。实测坑：卡已 done，但对应实现只是工作区
里的未提交改动（`git log --grep=<卡号>` 为空），必须先补提交+推送再收口；同理按卡号 grep
查不到不等于功能没实现，**用产出文件路径反查提交**比用卡号 grep 可靠。

**归档消音（done 卡不归档就开始刷噪音）**：`DONE_UNVERIFIED` 的判据是 `done` + 无验收标记，
**不校验 workspace 目录是否还存在**。所以 worktree / 临时目录一清理，历史 done 卡就会带着死路径
每轮巡检刷一行，把 `SENTINEL_DEAD` / `ASSIGNEE_DRIFT` 这类真信号淹掉。验收通过的卡必须收口：

```bash
for t in <卡...>; do hermes kanban --board <板> archive "$t"; done
```

批尾统一归档，别留待下次；清理 worktree 的那一步就顺手归档，两件事分开做必漏。

**零产出判定**：`git status --short` 和 `git diff --stat HEAD` 均为空 → 委派失败 → STOP 转人工处置
（先 `block --kind needs_input`，不自动重派——`consecutive_failures` 达 2 次即熔断，熔断后不再自动重派）。

**本机编译口径（验收第 2 步）**：
- `F:/Gitee.com/jt-dream-database`（WinForms）：`dotnet build <csproj> -p:OutDir=C:/Users/luchunqing/AppData/Local/Temp/<dir>/`（OutDir 必须重定向，否则 IIS Express/常驻窗体锁 bin）。基线 = 0 错误 10 警告（售后工具）。
- `F:/Gitee.com/KSITest`（.NET Framework 4.8.1 WebForms）：`"/c/Program Files (x86)/Microsoft Visual Studio/18/BuildTools/MSBuild/Current/Bin/MSBuild.exe" "KIS公有云测试/KIS公有云测试/KIS公有云测试.csproj" /t:Build /p:VSToolsPath=<stub> /p:OutDir=<tmp>`。本机 BuildTools **未装 Web 工作负载**（v17.0/v18.0 下都没有 `WebApplications/Microsoft.WebApplication.targets`），直接编译报 MSB4226；建 `<stub>/WebApplications/Microsoft.WebApplication.targets` 内容为空的 `<Project/>` 即可跳过该导入——它只承载 web 发布目标，不影响 C# 编译结论。仓根无 .sln，须直接编 csproj。

## 命令速查（全集见 `hermes kanban --help`）

| 操作 | 命令 |
|------|------|
| **建卡（S4 第一步，见 §0）** | `hermes kanban --board <板> create "T-NNN: <标题>" --body "..." --assignee <lane名> --workspace worktree --branch claude/<slug> --idempotency-key T-NNN --initial-status running --json` |
| 列卡（按态过滤） | `hermes kanban --board <板> list --status <9态之一> --json` |
| 查看未分配任务 | `hermes kanban --board <板> list --json` 过滤 ready+null assignee（处置见 §1） |
| 任务详情+评论+事件 | `hermes kanban --board <板> show <卡号>` |
| 补派/改派 | `hermes kanban --board <板> assign <卡号> <lane名>`（真实 profile 名见铁律 2） |
| 原子认领 | `hermes kanban --board <板> claim <卡号> --ttl 7200`（**认领后复核**） |
| 释放孤儿/过期认领 | `hermes kanban --board <板> reclaim <卡号>` |
| 标记完成 | `hermes kanban --board <板> complete <卡号> --summary "..."` |
| 类型化阻塞 | `hermes kanban --board <板> block <卡号> --kind needs_input "reason"` |
| 解阻/提卡 | `hermes kanban --board <板> unblock|promote <卡号>` |
| 依赖边 | `hermes kanban --board <板> link <子卡> <父卡>`（unlink 见铁律 5） |
| 历次派单记录 | `hermes kanban --board <板> runs <卡号>`（**task_id 必填**，无 `--active`） |
| 事件流 | `hermes kanban --board <板> tail <卡号>` / `watch`（全板） |
| 活跃诊断 | `hermes kanban --board <板> diagnostics` |
| 板概况 | `hermes kanban --board <板> stats` |
| profile 门实况 | `hermes kanban assignees`（ON DISK 列=是否真实 profile） |

## 状态口径对照（文档词 → 看板 9 态真名）

kit 文档与聊天里习惯用的进度词，落库真名如下（写卡/查卡/扫描一律用真名）：

| 文档口径词 | 看板真名 | 备注 |
|-----------|---------|------|
| TODO / 待办 | `todo` 或 `ready` | 等父卡=todo；可派=ready |
| IN_PROGRESS | `running` | |
| IN_REVIEW | `review` | 实现完成等审查，**不是阻塞**，且默认会被自动派单 |
| BLOCKED | `blocked` | 只放需要人工处理的卡 |
| DONE | `done` → 归档 `archived` | done≠archived，S7 才 archive |

## 外部哨兵模式自承担清单（内置 dispatcher 白送、我们不用的部分）

本 kit 用外部执行者（Claude Code 等）跑卡，等于主动绕开内置 dispatcher（防双写）。
绕开后以下三件事**必须自己保证**（说明书 §13.3）：

1. **promote**：父卡 done 后把子卡从 todo 提到 ready —— 由 cron 哨兵唤醒的 agent 按本技能处置
2. **reclaim**：过期/孤儿认领释放 —— 同上，判据见「超时与孤儿回收」表
3. **并发与熔断计数**：熔断计数在 DB 的 `consecutive_failures`（成功才清零，默认 2 次跳闸）；
   哨兵自身的冷却计数**必须落盘**（cron 每轮新进程，内存计数会清零 → 同卡无限重派）

## 在工作流中的位置与配合

本技能是**执行层的任务生命周期管理者**，不负责拆需求、不改码。

- **上游**：`project-workflow` 在 S4 阶段拆出任务卡后，交给本技能建卡派发（顺序固定为 **§0 建卡上板 → 写 TASK.md → 认领**，禁止先写 TASK.md 后补卡；`create` 带 lane assignee，**建卡后立即核对 assignee**，防被内置 dispatcher 抢单或悬空不派）
- **下游**：编码代理（Claude Code/Codex）产出后，本技能做**完成验证闭环**（git diff 非空 + 编译通过 + changed_files 核对），通过才标 `done`
- **旁路**：`codegraph-review` 在编码代理改码**之前**被调用评估波及面，评估报告作为任务卡附件
- **兜底**：cron 任务 `kanban-board-watchdog` 每 15 分钟跑 `scripts/kanban-watchdog.py`（monitor 模式，指纹不变不唤醒 agent、零 token；变化才唤醒本技能规则处置：悬空卡补派 lane、超时卡回收/阻塞、done 卡验收闭环后归档、lane 断头判死因、孤儿锁 reclaim）。指纹信号：CLAIM_PENDING / IN_PROGRESS_TIMEOUT / DONE_UNVERIFIED / BLOCKED / BRIDGE_LANE_DEAD / BRIDGE_LANE_STALE / BRIDGE_LANE_DONE（处置见 §2）/ DIAG_ACTIVE。部署见 kit DEPLOY.md「三、部署步骤」第 4 步（看板巡检 watchdog）
- **兜底运维**（两条，铁律 1 对 cron 同样成立）：
  1. watchdog 的 monitor 脚本与巡检命令**必须钉死 `--board <板>`**。本机实测配置未带板名，靠全局 `current` 指针工作 —— 指针一换就静默盯错板，而空板/错板都会被判成"巡检正常"（假绿）。改配置时先核这一项。
  2. 该 cron **没有"看板排空即停"的终止条件**，会按周期无限空转（指纹不变时零 token，但仍有调度 tick 与简报投递）。看板排空后应 `hermes cron pause <job_id>` 停掉而非 remove（配置留档）；下次要派批量任务时 `hermes cron resume <job_id>` 即恢复。

**调用时机**：看板出现 ready/blocked/超时任务，或 S4 需要建卡派发时，加载本技能。

## 巡检/收口自我约束（2026-11-30 实测补录，违反即越权）

1. **归档前必须留评论**：`archive` 之前先 `comment` 写验收结论 + 实测证据（命令、数字、文件 sha256/mtime）。
   归档后评论是唯一留痕；零评论归档只是把 `DONE_UNVERIFIED` 换成静默，比不归档更糟。
   （实测：11-30 一轮里 autorunner `t_7f4a3f34`/`t_9a50cd76`/`t_b105c2bc` 与 2 张 smoke 卡均无评论直接归档，报告却称"记 comment 后 archive"——只有 1/5 属实。）
2. **归档是单向门**：`hermes kanban` 有 `archive`/`gc`/`repair`，**无 `unarchive`/`reopen`**。收口前没核完的东西，归档后就再没有机制兜底。
3. **禁止把"用户已拍板"当收口依据**，除非能在本会话 `role=user` 原文里查到那句话。cron 注入头、上一轮自己的报告、待决项清单里的字母（D1=A 之类）**都不是授权**。查不到原文即判越权收口：只汇报、不追认。
4. **卡已归档而产出未提交** → 立刻把构建日志/验证 harness 复制到 scratch 之外（如 `~/HermesEvidence/<日期>_<卡号>/`），并给未入库文件生成 path+mtime+sha256 清单（`HERMES_HOME/cache/scratch/` 闲置 24h 即清）。
5. **报告里的数字与结论各自独立核**：同一轮可同时出现"8 文件"（实 7）、"7 模块"（实 6）、"archived=11"（实 12）。取证真不等于授权真，数字错也不等于结论错。
6. **入库内容 == 验收内容 的比对口径**（`core.autocrlf=true` 仓库）：`git show HEAD:<path>` 的 blob 对既有 CRLF 文件已被归一化成 LF，sha256 必然不等。正确做法两步：① 证工作区文件 sha256 == 验收清单 sha256；② 证工作区内容 `\r\n`→`\n` 后 == blob。只看哈希不同就判"入库改了内容"是误判（实测 `1c5cfa3094` 两个 `M` 文件即此情形，diff 为纯新增 0 删除）。
7. **cron 报告存在小时级时差**：它催的"待你选 A/B"可能早已被用户办掉（实测：用户 07:05 已 commit+push，01:46/11:26 两轮仍在催）。催办或代做前一律现读 `git rev-parse`/`status -sb`/`log --grep`，实况优先于报告。
8. **哨兵心跳的真假**：cron 包装壳常见写法 `cd "$PROJ" || { echo 跳过; exit 0; }` + `rc==0 才 touch 全局心跳` ⇒ 项目目录缺失也算一次成功心跳；且多块板共用同一个 `$HERMES_HOME/logs/sentinel_state.json`，任一板 tick 成功就掩盖其余板死亡。判哨兵死活要读各板项目内 `.hermes/logs/sentinel_state.json` 的 `last_tick` 与 `dispatched_total`，不看全局文件 mtime。
9. `hermes kanban comment` **没有** `-f/--file`，正文只能作位置参数（`comment <id> --author hermes <text>`）；长中文正文用 `subprocess` 列表传参，不要经 bash 引号拼接。

## 参考资料

- `references/lifecycle-card-system.md` — 全生命周期卡体系设计（六段卡 · assignee 是路由键 /
  负责人由前缀派生 · 三态↔9 态映射 · 派发失败矩阵），要把卡从"只覆盖开发"扩到
  "分析→概设→详设→开发→验收→收尾"时读它，不要即兴设计
- `references/kanban机制说明书.md` — 机制唯一事实源（13 章 + 附录，含 2026-10-13 本机源码核实的
  "勘误与补录"节 E1–E5：附录 A 命令不全、§8.4 静默不派已改为记 `skipped_nonspawnable` 事件、
  配置键全表缺漏、`default_assignee` 兜底派出行为、`list --json` 无 claim_lock 字段）
