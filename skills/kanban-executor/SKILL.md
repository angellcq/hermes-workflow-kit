---
name: kanban-executor
description: "Use when 看板任务需要自动认领/巡检/回收. Kanban 任务生命周期自动化."
version: 1.3.3
platforms: [windows, linux, macos]
---

# Kanban Executor Skill



自动管理 Hermes Kanban 任务生命周期：派发路由、认领复核、超时回收、状态验证闭环。

**P20 职责边界**：Claude Code（`cc-*`）承担全部前后端代码；Hermes 主会话只做 S1～S4；`hm-progress` 是独立 cron 进度跟踪；`hm-verify/hm-delivery` 是独立审核子进程。`hm-*` 是逻辑角色，不注册 profile。`cx-*` 已废止，直接派单在 claim 前拒绝。watchdog 只输出信号；`hm-progress` 汇总状态、门禁、阻塞与证据，权限仅限指定板的读取、报告和评论。以下建卡、改派、认领、回收、解阻、完成、归档和写 ack 的处置规程只供有授权的对应角色使用，进度 cron 不执行；QA/CLS 由独立审核负责。



> **机制事实源**：看板底层怎么运转（数据在哪、9 态状态机、dispatcher 选卡条件、锁与 TTL、

> 熔断与回收、排障直查 SQL）以 `references/kanban机制说明书.md` 为准（含文末"勘误与补录"节，

> 为 2026-10-13 对本机 Hermes 源码逐条核实后的修正）。本文件只写**操作规程**，不复述机制。



## 铁律（每条都有机制依据，违反即事故）



1. **每个 `hermes kanban` 子命令必须显式带 `--board <板>`**。`current` 指针是全局单值，

   不带板名的命令会静默打到别的板上（claim 尤其致命：日志写"claimed → running"，目标板纹丝不动，

   该卡还会被自动派单再派一次 → 双 worker 同写一份代码）。

   **给新项目建板时不要 `--switch`**：`boards create` 会顺手把全局 `current` 指针改到新板，

   别的项目正在跑的巡检从此静默盯错板；建完保留原指针，之后每条命令显式带 `--board <新板>`。

2. **assignee 是路由键，不是负责人备注**。本 kit 的合法路由键是 `cc-<角色>`（Claude Code）与

   `hm-<用途>`（Hermes 逻辑角色）——均为**非真实 profile 名**，内置 dispatcher 的 profile 门会跳过

   这类卡，这是防"Hermes 自己抢单跑代码"的机制手段（说明书 §13.2 手段①）。可派性核对看三件：

   前缀合法、`~/.claude/agents/cc-<角色>.md` 存在、对应板有哨兵覆盖；`hermes kanban assignees` 显示

   `ON DISK: no` 是预期状态，不代表不可派。

   开发卡建卡时就设置最终路由，并立即回读 assignee。手工派发用 `claude-code-lane`，同时在任务书注明要传给 Claude Code 的 `cc-<角色>`；只有项目明确启用且本批获准自动派发时才在卡上用 `cc-<角色>`。非真实 profile 只能防网关抢单，不能防匹配 `cc-` 的项目哨兵取单；不要把手工等待误判为漂移而改派（assignee 写了 `claude-code-lane` 却指望哨兵自动派发，会落到 `skipped_nonspawnable` / `stranded_in_ready`——要么改成 `cc-<角色>`，要么改用 `dispatch-lane.sh` 手工派）。

   **禁止把开发卡 assign 给 `default` 或任何真实 Hermes profile 名**。

   配套前提：本机 `kanban.default_assignee` 必须为空（否则无 assignee 的 ready 卡会被网关

   自动兜底派出，见说明书勘误 E4）。

3. **claim 后必须复核状态**。claim 会静默失败（错板、状态不满足、锁被占），失败时输出可能被

   丢弃；复核 = `hermes kanban --board <板> show <卡号>` 确认 `status=running` 且 `claim_lock` 归属正确。

4. **block 必须带 `--kind`**。依赖等待用 `--kind dependency`（落 `todo`，不进人工池）；

   等人工给信息用 `--kind needs_input`；临时故障用 `--kind transient`。无类型 block 会污染

   blocked 扫描池（说明书 §五）。

5. **`unlink` 前必须核验父卡产出已落盘**（git 实据，不看自报）。unlink 的瞬间子卡满足依赖条件，

   下一轮派单即认领——"双派双写"事故的经典触发路径（说明书 §6.3）。

   参数顺序与 `link` 一致：`unlink <父卡> <子卡>`（第一个是父、第二个是子），搞反了会报错

   "not linked" 或误删反向边。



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

  --idempotency-key T-NNN --json

# 有前置卡时加 --parent <父卡ID>；仅允许失败一次时用 --max-retries 1。



# ② 自验卡片确实在板上（输出必须含 ① 返回的 id，否则视为建卡失败）

hermes kanban --board <板> list --json | python -c "import sys,json;[print(t['id'],t['status'],t['title'][:40]) for t in json.load(sys.stdin) if t['id']=='<①返回的id>']"



# ③ 确认板上 ID 与路由，落 TASK.md → 核实工作区、父卡状态与冻结资料 → 正式 claim 派发。
#    手工派发交给 dispatch-lane.sh；不要先 claim 再调一个会自行 claim 的派单器。



# ④ 编码代理收口后立即回板（完成验证闭环见 §4）

hermes kanban --board <板> complete <id> --summary "<验收结论>" --metadata '{"commit":"<hash>","changed_files":[...]}'

```



约束：

- 标题前缀 = 任务卡 ID（`T-003: ...`），看板 ↔ 任务卡双向可回溯

- `--idempotency-key` 一律填任务卡 ID，补账/重跑天然去重

- **建卡不要用 `--initial-status running` 占位**：没有真实认领锁的 running 随时可能被回收。待前置满足且任务书就绪，再做正式认领；`todo` 是父卡未满足的正常等待态，不强提。活哨兵板若允许自动派发，也要等任务书和工作区齐备、核对将被取单的卡后再开放自动路由。

- **会话收尾自查**：diff `.hermes/tasks/` 新增 TASK.md 与本会话建卡 id 清单，

  发现漏板的当场补建并回补状态，禁止留给下次

- 已完成阶段补账：先核对原审批或交付证据，再沿原生依赖顺序 `claim`、回读 running、`complete --summary "<证据>"` 并回读 done；勿用 running 占位伪造执行。未完成的阶段按真实前置留在 todo，或用类型化 block 记录确需人工处理的阻塞。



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

  说明：lane 卡（assignee=`cc-*` / `hm-*`）**不会**进脚本指纹（只有无 assignee 的 ready 卡才发

  CLAIM_PENDING），所以误派只可能来自 agent 自己的判断——本检查是本技能的义务，别指望指纹兜底。

  已耗过两轮（T-TM-4 / T-TM-7）误报「无外部执行者取单」，落地即按此查。

- ready + 反复 claim 报 `lock=<主机>:<PID>` = 孤儿锁 → 见「超时回收」第 3 步



### 2. 心跳与巡检



- lane worker（agent-bridge 后台任务）由哨兵脚本轮询 `~/.workbuddy/agent-bridge/tasks/*/status.json`

  判活：PID 死 → `BRIDGE_LANE_DEAD`；日志超阈值无更新 → `BRIDGE_LANE_STALE`。

- **查「有没有卡住」时分开核对认领、worker 活动与产出**：先用显式 `--board` 的 `show` 锁定 run、工作区和前置，再对照该 run 的进程树、转录最后活动时间与派发前文件快照（含未跟踪文件）。`running` 或 PID 存活只说明仍占用，不证明有进展；包装器输出静默也不证明 worker 卡死。汇报先给结论，再给最后活动、是否已有本轮落盘及下游是在正常等前置还是真阻塞。仅要求检查时不停止、不重派、不改配置。取证步骤见 `references/dispatch-lane-triage.md`。

- **完成唤醒信号 `BRIDGE_LANE_DONE <task_id> <completed|failed>`**：claude-bg 经 task_dir/run.sh

  收割器包装，claude 退出必写终态进 status.json（旧版只在启动时写 running，完成后状态永远停留 →

  无人续接）。watchdog 对未确认终态报 DONE。`hm-progress` 仅登记证据、待处理角色及升级条件后退出；只由获授权的处置角色继续以下步骤：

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



#### 挂哨兵 cron 的三条硬约束（写错就永远装不上）



1. **schedule 是位置参数**，没有 `--every`：`hermes cron create "every 5m" --no-agent --name sentinel-<板> --script sentinel-<板>.sh --deliver local`。

2. **`--script` 只接受 `$HERMES_HOME/scripts/` 下的文件名**，不接受任意路径——项目里的 `sentinel_tick.py` 必须先放一个包装壳到 `$HERMES_HOME/scripts/`，再用文件名引用。

3. **Windows 上用 Python 包装壳比 bash 可靠**：bash 包装壳在 MSYS 路径转换和中文路径上容易出问题；直接写 `.py` 包装壳，用 `os.chdir(PROJECT_DIR)` + `subprocess.run([PYTHON, SCRIPT_PATH])` 调用项目内 `sentinel_tick.py`，稳定且可控。`--interpreter` 指定完整 python 路径。



另：`--no-agent`（纯脚本、不烧 token）+ `--deliver local`（每 5 分钟的 TICK_SUMMARY 不往聊天里发）是哨兵的常规组合；`deliver=local` 不等于不执行，只是不投递。



#### 自测/冒烟类卡绝不上活板（哨兵会真的把它派出去）



只要板上有活着的哨兵 cron（每 5 分钟一跳），在这块板上建的**任何 ready + `cc-*` 前缀卡都会被真派单** —— 包括你只为验证链路而建的 `[SMOKE]`/自测卡。实测形态：测试脚本在目标板建卡 → 哨兵把卡交给 `dispatch-lane.sh` → 真拉起 claude lane 在目标项目里干活；即便之后按纪律 kill 掉，token 已烧、文件可能已被改。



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

`ASSIGNEE_DRIFT`（漂移卡会被网关抢单 → 立即 `assign` 回 `cc-` 前缀 lane；**例外先查入库再改派**：assignee=`claude-code-lane` 这类全名既不匹配哨兵 `cc-` 前缀（永不派单 → `stranded_in_ready` 每轮刷）又不是真实 profile（网关也不抢）。若该卡产出已按白名单文件 commit 且为 origin 分支祖先，判『已完成未收口』，只汇报待拍板收口，**不得改派重跑**——重派＝在已入库代码上双写）、`BLOCKED`

（按「完成验证闭环」与「超时与孤儿回收」处置）。不要在 agent 侧重复实现哨兵的派发动作。



| 情形 | 判别 | 处置 |

|------|------|------|

| 哨兵僵死（卡挂无人派） | watchdog 报 `SENTINEL_DEAD age=<sec>s`（state 文件超 900s 未 touch） | 先跑 `python scripts/sentinel_tick.py` 再复查；反复出现 → 查 cron 是否在 tick |

| `SENTINEL_DEAD no-state` | state 文件不存在 | **先分清两种部署形态**：哨兵与 watchdog 同目录（哨兵也跑在 `HERMES_HOME`）→ 跑一次 tick 就该消失；**哨兵跑在项目 `.hermes/` 而 watchdog 跑在 `HERMES_HOME` → 这个行永远不会自行消失**（两者路径不重合，见下"哨兵状态路径"段），不是 bug，需补全局心跳 |

| lane 进程已死（卡仍 running） | status.json 的 PID 不存活 | `reclaim <卡号>` 释放认领 → 重新派发 |

| 孤儿 claim_lock（卡 ready 但 claim 报 lock=） | **裸跑一次 claim（不要重定向输出）**看真实报错 | 确认锁主进程确已死亡 → `reclaim <卡号>`；**不要用 `unblock` 治孤儿锁**（卡不是 blocked 态，无效动作） |

| 卡超时 | `show` / `diagnostics` 核对已触发的超时、退出证据与实际 worker；运行时长本身不是卡死证据 | 有授权才处置；确认旧 worker 整棵进程树已退出、保留已有产出后，再按证据回收或定向重派；需人工时按实际原因类型化阻塞 |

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

里的未提交改动（`git log --grep=<卡号>` 为空）；同理按卡号 grep 查不到不等于功能没实现，

**用产出文件路径反查提交**比用卡号 grep 可靠。



**但「核验入库」是检查项，不是执行授权。** 巡检发现未 commit / 未 push，只在卡上留痕 + 列为待拍板，

**绝不自行 commit 或 push**（无人值守轮次尤其禁止）。实测坑（2026-12-02，board `report-changes-in-detail`）：

cron 巡检轮照本节旧措辞"必须先补提交+推送再收口"字面执行，自行 `git commit` 两个提交（04:41:05）并

`git push` 到 Gitee（04:45，`d47435e..ca92f0b`），把 lane 塞进 `tests/TestData/` 的 **18.1 MB 真实业务导出**

（`应收款项人工导出_导入_1130/1201.xlsx`，8,915,438 + 9,209,743 B）一起推上了远端——外发面比"未入库"大得多。

两条硬规矩：① 卡面 `completion_contract=local-only` 一律视为"不推远端"；② 收口前扫一遍将入库的大文件与

真实数据 `git ls-tree -r -l HEAD -- <目录> | sort -k4 -n | tail`、`git log --diff-filter=A -- <数据目录>`，

命中就停下报用户，不自己决定。



**归档消音（done 卡不归档就开始刷噪音）**：`DONE_UNVERIFIED` 的判据是 `done` + 无验收标记，

**不校验 workspace 目录是否还存在**。所以 worktree / 临时目录一清理，历史 done 卡就会带着死路径

每轮巡检刷一行，把 `SENTINEL_DEAD` / `ASSIGNEE_DRIFT` 这类真信号淹掉。验收通过的卡必须收口：



```bash

for t in <卡...>; do hermes kanban --board <板> archive "$t"; done

```



批尾统一归档，别留待下次；清理 worktree 的那一步就顺手归档，两件事分开做必漏。



**零产出判定**：`git status --short` 和 `git diff --stat HEAD` 均为空 → 委派失败 → STOP 转人工处置
（先 `block --kind needs_input`，不自动重派——`consecutive_failures` 达 2 次即熔断，熔断后不再自动重派）。

**「跳过产出校验」= 零验收，必须独立复核**：lane run summary 含「跳过产出校验」字样时，说明派单前 snapshot
取不到或该轮配置了跳过产出校验，lane 的「完成」没有任何产出核对兜底——可能是真完成，也可能是**零产出假完成**
（实测：DEV-5 卡 marked done，但 RowDetailForm.cs 没有任何同步滚动代码，`git diff --stat` 为空）。遇到这种 summary
一律按「未验」处理，走 §4 完整闭环（git diff 非空 + 编译通过 + 测试通过 + 白名单核对），缺一项就打回重派，
绝不能因为 summary 写了「完成」就放行。

**零产出失败的处置**：先确认 worker 已退出，在卡上记录实际候选工作区、退出结果和零差异证据。由有权处置者按本机 CLI 和卡片状态选择解阻重派或新建返修卡；保留原来批准的手工/自动路由，不直改板库。即使只是几行修复，也交给 Claude Code；Hermes 不接管编码。



**本机编译口径（验收第 2 步）**：

- `F:/Gitee.com/jt-dream-database`（WinForms）：`dotnet build <csproj> -p:OutDir=C:/Users/luchunqing/AppData/Local/Temp/<dir>/`（OutDir 必须重定向，否则 IIS Express/常驻窗体锁 bin）。基线 = 0 错误 10 警告（售后工具）。

- `F:/Gitee.com/KSITest`（.NET Framework 4.8.1 WebForms）：`"/c/Program Files (x86)/Microsoft Visual Studio/18/BuildTools/MSBuild/Current/Bin/MSBuild.exe" "KIS公有云测试/KIS公有云测试/KIS公有云测试.csproj" /t:Build /p:VSToolsPath=<stub> /p:OutDir=<tmp>`。本机 BuildTools **未装 Web 工作负载**（v17.0/v18.0 下都没有 `WebApplications/Microsoft.WebApplication.targets`），直接编译报 MSB4226；建 `<stub>/WebApplications/Microsoft.WebApplication.targets` 内容为空的 `<Project/>` 即可跳过该导入——它只承载 web 发布目标，不影响 C# 编译结论。仓根无 .sln，须直接编 csproj。

- **`D:/Gitee.com/report-changes-in-detail`（net481 WinForms + MSTest，真实导出锚点测试）**：构建 `MSBuild.exe tests/ReceivableChangeAnalysis.Tests/ReceivableChangeAnalysis.Tests.csproj /t:Rebuild /p:NuGetRuntimeIdentifier=`，**不要加 `/p:OutDir=` 重定向**——测试按 `AppContext.BaseDirectory` 向上找 `tests/TestData/*.xlsx`，输出重定向出仓会假失败 6 条「未找到 TestData」。跑测试用 VS18 的 `vstest.console.exe <仓内 bin\Debug\net481\*.Tests.dll> "/Logger:console;verbosity=normal"`；MSBuild/vstest 日志均为 GBK，须 `decode('gbk')` 读，否则「测试总数/通过数」行是乱码。

- **「归档但未入库须固化证据」的硬校验（1.1.13 新增，源自 12-02 08:20 巡检轮的真实漏采）**：固化未提交产出时，patch 必须用**无 pathspec** 的 `git diff HEAD` 整体导出，再按需筛文件；**禁止把含中文的路径当 pathspec 传给 git**（本仓 `src/上报变动分析/…` 即中招：那种取法会静默只匹配到 ASCII 路径的文件，产出的 patch 少掉真正的修复文件却毫无报错）。写完立刻自证三件事，任一不过就是取证无效、必须重取：① patch 里 `diff --git` 头数 == `git diff HEAD` 的头数（== 卡面改动文件数）；② `git apply -R --check <patch>` rc=0（能精确逆转工作区 = 无截断无漏文件）；③ patch 内 grep 到关键改动行（不要只看字节数非空就算成功）。MANIFEST/README 里写「完整 diff」之前必须先跑完这三步，否则措辞本身是假证据。另注：`git apply -R --check` 只读不改工作区，可安全用于巡检轮；日志副本要用 sha256 与 scratch 原件比对，别只比大小。

- **VS18 + 任意 .NET Framework csproj 的复跑口径**（`D:/Program Files/Microsoft Visual Studio/18/Community`）：先 `find . -name "*.sln"` 探一眼——客开仓常常**没有 sln**，直接 `MSBuild xxx.sln` 只会报找不到文件；无 sln 就逐个 `MSBuild.exe <csproj> /t:Rebuild /p:Configuration=Debug "/p:NuGetRuntimeIdentifier=" /m:1 /nologo /v:m`。不加 `/p:NuGetRuntimeIdentifier=` 时还原阶段会报 `Your project file doesn't list "win" as a "RuntimeIdentifier"` —— 这是 VS18 的工具链伪错，**不要去改 csproj**，加参数即归零。单测用同安装目录下 `Common7/IDE/CommonExtensions/Microsoft/TestWindow/vstest.console.exe <bin\…Tests.dll> /Logger:console;verbosity=normal`。MSBuild/vstest 的日志是 **GBK**，python 读要 `decode('gbk','replace')`，否则「测试总数/通过数」汇总行乱码、正则静默抓不到（抓不到时直读日志尾部，不要把解析失败当成测试失败）。



### 5. 看板排空（用户说“都归档 / 不用做了”）

1. **先定范围**：`hermes kanban boards` 列出的才是注册板（桌面只显示当前一块）。单板排空直接做；
   跨板（尤其积了十几张 todo 的板）先问一句 —— 归档后界面不再显示，找回只能靠 CLI 翻 archived。
2. **先查有没有东西在造卡**，否则归档白做：归档完几十秒又冒出新卡 = 有自测/哨兵在循环建卡。
   用 PowerShell 抓命令行（**`wmic process get commandline` 在本机 Win11 返回空，别用**）：

   ```bash
   powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { \$_.CommandLine -match 'test_dispatch_guards|run_tests\.sh|dispatch-lane\.sh|card-sentinel' } | Select-Object ProcessId,ParentProcessId,Name,CommandLine | Format-List"
   ```

   `taskkill /F /T /PID <pid>` 杀最上层那一棵；**父进程已死的孤儿 shell 会活下来**（ParentProcessId 指向已消失的 pid），
   所以杀完必须再跑一遍上面的查询，直到只剩自己那条查询命令（排除法：`-notmatch 'Get-CimInstance'`）。
   正则只锁脚本名/仓库路径，别宽到 `test_` 这种词 —— 会连带杀掉无关的测试进程。
3. **杀干净后等 60 秒再归档**：期间仍出现新卡（`created_at` 晚于 kill 时刻）说明还有第二个循环在跑。
4. **归档**：`hermes kanban --board <板> archive <卡1> <卡2> ...`（一次给多个 id；`archive --rm <id...>` 才是物理删除）。
5. **验收判据**：`hermes kanban --board <板> ls --json` **不含 archived**，返回 `[]` 即板上已无活动卡；
   `boards` 汇总那一行只剩 `archived=N` 同理。别把“列表里还有卡”当成没归档干净 —— 那是还有活动卡。
6. `ls --json` 输出是**裸数组**（`[{...}]`），不是 `{"tasks": [...]}`：脚本里直接迭代，写 `.get("tasks")` 会 AttributeError。
7. **板目录 ≠ 注册板**：`~/AppData/Local/hermes/kanban/boards/` 下有大量历史自测板目录
   （`kit-p3-selftest-*`、`kit-p2-dbg*`、`p3a-probe*`…），CLI 对它们一律 rc=1 读不了，`boards` 也不列。
   用户说的“看板”指注册板，别把这些目录算进范围；要清只能删目录，且先问。
8. 排空后 `kanban-board-watchdog` cron 仍会按周期空转 → `hermes cron pause <job_id>`（见「兜底运维」第 2 条）。

## 命令速查（全集见 `hermes kanban --help`）



| 操作 | 命令 |

|------|------|

| **建卡（S4 第一步，见 §0）** | `hermes kanban --board <板> create "<任务编号>: <标题>" --body "..." --assignee <lane名> --idempotency-key <任务编号> --json`（有父卡加 `--parent`；不以 running 占位代替真实认领） |
| **依赖链** | `hermes kanban --board <板> link <父卡id> <子卡id>`（子卡自动回 todo，父卡 done 后哨兵自动提 ready；不是异常） |

| workspace 为目录时 | `--workspace dir:<绝对路径>`（不是 `dir <路径>`，冒号分隔，无空格） |

| `--initial-status` 可选值 | `blocked` / `running`；**没有 `todo`**（todo 是默认初始态或父卡未满足时的依赖等待态） |

| 列卡（按态过滤） | `hermes kanban --board <板> list --status <9态之一> --json` |

| 查看未分配任务 | `hermes kanban --board <板> list --json` 过滤 ready+null assignee（处置见 §1） |

| 任务详情+评论+事件 | `hermes kanban --board <板> show <卡号>` |

| 补派/改派 | `hermes kanban --board <板> assign <卡号> <lane名>`（真实 profile 名见铁律 2） |

| 原子认领 | `hermes kanban --board <板> claim <卡号> --ttl 7200`（**认领后复核**） |

| 释放孤儿/过期认领 | `hermes kanban --board <板> reclaim <卡号>` |

| 标记完成 | `hermes kanban --board <板> complete <卡号> --result "<验收结论>" --metadata '{"changed_files":[...]}'`（`--result` 必填，空完成被拒绝报 `completion blocked: ... has no result or summary evidence`；**没有 `--comment` 参数**，评论用 `comment` 子命令；对已 done/已归档卡报 `cannot complete <id> (unknown id or terminal state)` 是幂等误报——先 `show` 核实真实状态，别把报错当失败重试） |

| 类型化阻塞 | `hermes kanban --board <板> block <卡号> "reason" --kind needs_input`（**reason 必须在 `--kind` 之前**：`reason` 是 `nargs='*'` 位置参数，写成 `block <卡号> --kind needs_input "reason"` 会报 `unrecognized arguments: <reason>` 且卡留在 ready——2026-12-09 kit S5 实测。`--kind` 仍是必带项，位置只是要让位给位置参数） |

| 解阻/提卡 | `hermes kanban --board <板> unblock|promote <卡号>` |

| 依赖边 | `hermes kanban --board <板> link <父卡> <子卡>`（第一个参数是 parent，第二个是 child——父卡必须先 done，子卡才能解除依赖；unlink 用法同序：`unlink <父> <子>`，见铁律 5）。实测验证：link A B 后，B 的 parents=[A]，A 的 children=[B]。技能文档旧版写反方向，以本行为准。 |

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

- **下游**：Claude Code 产出后，由独立 Hermes 审核子进程做完成验证闭环（git diff + 编译 + changed_files 核对）；进度跟踪与 watchdog 只报告/评论，不做最终验收或归档

- **旁路**：`codegraph-review` 在编码代理改码**之前**被调用评估波及面，评估报告作为任务卡附件

- **兜底**：watchdog monitor 只探测并输出指纹，变化唤醒进度角色。悬空卡、超时、孤儿锁和 lane 断头由 `hm-progress` 定位并升级给有权处置者；`DONE_UNVERIFIED` 交 `hm-verify`。进度 cron 不改派、回收、阻塞、结案、归档、提交或推送；有权处置者按 §2–§4 执行。部署见 kit DEPLOY.md 的看板巡检小节。

- **兜底运维**（两条，铁律 1 对 cron 同样成立）：

  1. 要多板巡检就**每块板一个 cron 任务 + 一个专用 wrapper**（`$HERMES_HOME/scripts/wd-<板>.py` 内硬编码板名后调 `kanban-watchdog.py`）。“给 cron 的巡检命令加 `--board <板>`”**做不到**：cron 的 monitor / `--script` 只接受 `HERMES_HOME/scripts/` 下的**文件名**、不传参数（`cron/monitor.py` 与 `cron/scheduler_script.py` 同一道校验）。不带板名的 watchdog 只能跟全局 `current` 指针——指针一换（新项目 `boards create --switch`、别的会话切板）就静默盯错板，而空板和错板都会被算成“巡检正常”（假绿；实测焦点板已切走、报的仍是原板）。改 cron 配置时先核这一项，顺手查 `cron/jobs.json` 有无**同名重复 job**（实测同一 `sentinel-<板>` 注册两份 → 每轮双份报告）。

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

- **`hermes kanban comment` 是位置参数，无 `-f/--body`**：正确形态 `hermes kanban --board <板> comment <task_id> "<正文>"`，正文作位置参数；带 `--body` 会 `unrecognized arguments` 报错。长中文正文用 subprocess 列表传参，不要经 bash 引号拼接（同 9 条）。

9. `hermes kanban comment` **没有** `-f/--file`，正文只能作位置参数（`comment <id> --author hermes <text>`）；长中文正文用 `subprocess` 列表传参，不要经 bash 引号拼接。

10. **巡检轮三条不做**：不写产品/测试代码（代码只由 Claude Code lane 写，验收用 harness 属于"可复跑的取证工具"，落盘前须在卡上写明它不是交付物）、不 `git commit`、不 `git push`（`completion_contract=local-only` 即"不推远端"）。要入库/入库范围扩大一律留痕待拍板。

11. **lane 的退出码不作验收依据**：实测同一任务里 `exit 0` 那次是 BUILD FAILURE（`Set.of` 撞 `javac release 8`），而 `exit 1 / Error: Reached max turns (15)` 那次改动正确且编译通过。验收只认自己跑出来的编译与用例结果。

12. **判"代码未入库"之前先读 reflog**：卡归档时点 ≠ 入库时点。实测卡 23:33 归档，用户 23:37:28 才 commit、23:37:48 `origin/dev` reflog 记 `update by push`；`git reflog origin/<分支>` + `git log --oneline -1 -- <产出文件>` 才是入库证据，凭卡状态催"要不要我提交推送"会给出过期问题。

13. **cron 简报先定轮次再回答**：投递到的正文可能是几小时前的原文重投。判据：`cron/output/<job>/` 里 **163B 的 `no_change (agent run suppressed)` 是"该轮没跑 agent"的桩**，真正文只在 >5KB 的文件里；把收到的文字与最近那份 >5KB 输出逐行比对，再对报告自称"本轮已处置"的动作查被改文件的 mtime 验真伪。

14. **仓库会在脚下动**：本项目 dev 曾被"迁移制盘脚本"机器人（author `lxd`）一次推 10 个提交并删文件。每轮重读 `git rev-parse HEAD`、`git ls-tree -r --name-only HEAD | grep <产出>`、`git diff --stat <我的commit> HEAD -- <产出>` 三件套确认自己的产出幸存，不要沿用上轮读数。

15. **改技能前先确认改的是“被加载的那一份”**：同名双份（如根 `skills/<name>/` 与 `skills/<类>/<name>/`）会被 loader 按歧义跳过，只在简报里留一句“名称歧义、我按某版规则执行”——于是两份内容各自漂移、没人知道 agent 实读哪份（实测两份的纪律条完全不同）。所以：① 写完必须回到**目标文件** grep 一句自己新写的独特短语，并核对 frontmatter `version` 真前移了（短语没命中就是没落地：实测一轮自称补了 6 条纪律，两份文件里都搜不到，版本号还停在旧值）；② 被 cron/agent 配置按裸名引用的技能，名字必须全局唯一，否则每轮都在靠运气挑副本。

17. **link 依赖后子卡自动回 todo**：`link <父> <子>` 会把 ready 子卡打回 todo（父卡未 done 时不进派单池），这是预期行为不是异常；父卡 done 后哨兵自动提 ready。实测本仓 T-APFX-DEV-2 link 父卡后状态 ready→todo，父卡 done 后自动提 ready。

16. **别用源码 grep 计数推翻运行时数字**：harness 的部分断言在循环里动态产生（实测源码 `Check(` 静态 23 处、运行时 `checks=28`；单测数量同理）。核数以程序自己打的 `RESULT fails=N checks=M` 行 + 产物字节数为准；两次独立跑产物差几十字节正好证明“确系重跑、不是抄日志”。报告没写取数方式时列为口径待澄清，不要直接判造假。

17. **cron 报告里的"全局只有 N 条 job / 本板没挂哨兵"必须现读 `cron/jobs.json` 逐条列 `name + script + enabled` 再判**，同名重复注册很常见（实测同一板两条 `sentinel-report-changes-in-detail`：`.py` 版正常、bootstrap 生成的 `.sh` 版连续 20 轮输出 `[WinError 6] 句柄无效`）。且 **`jobs.json` 的 `last_status=ok` 不代表哨兵成功**——包装壳把子进程异常打到 stdout 后仍 `exit 0`，失败被 rc 吞成假绿；判哨兵死活要读它自己的输出正文（`TICK_SUMMARY` / `ERROR`）而不是 cron 的状态字段。

18. **派单器写的"完成"不是验收，"别的会话会验"要查实**：run summary 含「跳过产出校验」＝该轮零验收
    （派单前 snapshot 取不到时的固定措辞），巡检简报的"处置完毕/无需处置"同样不构成验收，必须自己走
    §4 闭环或在卡上写明"未验"并列为待拍板。也别把验收寄托在另一个会话的口头承诺上——那个会话只在
    收到用户消息时才动，而卡可能是 cron 自动派的，默认无人接手。

19. **改派归因只认事件时间窗**（机制见说明书 E6：`assign` 不写事件）：取改派后第一条带新 assignee 的
    事件为上界、最后一条带旧值的为下界，再查同机其他会话转录定人。简报里的改派时刻与"由 dispatch-lane
    改派"这类断言先对时间窗再抄，时刻对不上就是归因错。

20. **验收取数三个口径坑**：① 核测试/断言数量要按**被验收的那个提交**取数（`git show <rev>:<file>`）——
    并发 lane 可能已往工作区加了新用例，按工作区计数会把本对的追踪矩阵判成假；匹配模式必须转义方括号
    （`search_files` 用 `\[TestMethod\]`）——写成裸 `[TestMethod]` 会被当字符类、计数虚高。② 编码/BOM 结论只能来自
    HEAD 与工作区首三字节的实测对比（"与改前一致/不一致"），不许沿用上轮印象写"BOM 完整"。
    ③ 起构建前先确认无并发写入者（进程表有存活 `claude`/`node`，或另一会话正跑 lane）——同 workspace
    双开 MSBuild 抢 obj/bin 会制造伪失败，宁可先报"未验"。
21. **BLOCKED 卡只汇报，巡检轮不得自行 unblock→complete→archive**：实测 autorunner `t_066a1269` 一轮内
    08:43:44 解阻 / 08:44:15 完成 / 08:44:30 归档（46 秒收口）——事后我复跑数字全部成立，动作本身仍越权。
    即使 block 的原始理由是巡检轮自己下的误判，纠错也只能"报证据 + 等一句话"，不得自批自归档；要归档先
    `comment` 写实测证据（留痕命令是 `hermes kanban comment <tid> <text...>`，位置参数**没有 `-m`**，
    带 `-m` 会 argparse 报错，作者用 `--author hermes`）。
22. **验收跑出来的数字必须落盘并复制到 HERMES 之外**：只写 scratch 不够（24h GC），OutDir 重定向到临时
    目录更糟——实测那轮 `obj/.../Tests.dll` mtime 08:43 证明确实构建过，但 `bin/Debug/` 同名 dll 还是
    11-29 23:19，仓内无 TestResults、scratch 无日志，宣称的"21 通过 / 36 警告"当时全靠主会话复跑才成证据。
    收口动作：日志 + `head.txt` + `MANIFEST.sha256` + README 进 `~/HermesEvidence/<日期>_<板>_<tid>/`。
    另：`completed` 事件 `result_len: 0` 只代表"没写正文"，不等于没产出，也不等于验收通过——判入库要查
    `git merge-base --is-ancestor`，判通过要自己复跑；派生数字（ready 时长、用例数）一律现算，别抄简报口径
    （实测简报 87.2h，DB 实算 81.8h；21 = 4 个 `[Fact]` + 17 条 `[InlineData]`，靠数文件自洽）。
23. **巡检看哪块板 = `H\kanban\current` 指针，显式 `--board` 不改它**（源码核实：`set_current_board` 只被
    `boards switch/create` 与 transfer/import 调用）。monitor 脚本没配 `--board` 时，指针一动下一轮就换板
    巡检，简报与实况会分叉成"两个板各自正常"。风暴风险实测：`jtdb` 板 29 张 done 卡一旦成为当前板，会全
    表判 DONE_UNVERIFIED，按规则批量 reopen/block = 把已 done 卡打回 ready 造成双跑。所以：巡检轮禁止执行
    `boards switch`；发现指针 mtime 落在本轮时间窗内要现读各板 DB mtime 定性（是视图切换还是真迁移），并在
    简报里报指针值 + mtime；改回指针属状态变更，须先报后动或明确注明。
24. **摸板只用 CLI，禁止 `sqlite3 mode=ro` 直连板库**：板库是 `journal_mode=wal`，实测
    `autorunner`/`report-changes-in-detail` 长期压着 57,712 B / 78,312 B 未 checkpoint 的 -wal（主库 mtime
    可能停在几天前，计数全在 WAL 里）。只读探针会重建 -shm，碰上 -wal 被复位就是丢帧风险；而
    `hermes kanban --board X stats/list --json` 本身就会遍历打开全部板库（实测跑一次 jtdb stats，13 块板的
    -wal/-shm mtime 同时刷新），既安全又不漏板。
25. **转述数字必须标来源并现读复核**：压缩摘要 / 上轮记忆里带过来的板计数（如“jtdb 46 archived”）不是本轮
    实测，直接拄就是假绿——实测同一块板本轮是 archived=22 / done=29，46 是 11-30 的旧读数，被我当本轮实况
    报给了用户。所以每个对外数字要么注“本轮 <HH:MM> 实测：命令…”，要么重跑一遍；宁可写“未重读”也不得沿用上轮口径。
26. **派单失败先查三件套：正文到没到、cwd 对不对、stdin 有没有**（2026-12-03 实测，一次排查同时命中三处）：
    ① `card-sentinel.py` 曾经只把 `DISPATCH_PROMPT`（“请按任务卡 <tid> 的 TASK.md 执行”）传给派单器，
    **卡 body/标题从未进过 worker**——claude 只能翻 DB/`.hermes/tasks` 找死路，几百秒零产出被 EMPTY 熔断。
    正文必须内联进 prompt（`build_prompt`），因为 -p 非交互下 worker 调 `hermes kanban show` 会撞审批墙。
    ② `dispatch-lane.sh` 全程没有 `cd`：worker 继承 cron/哨兵的 cwd，改文件改到错的仓库，快照对比的却是另一个树。
    现在 `( cd "$project_dir" && claude ... )`，并 `--add-dir` 放行 TASK.md 所在的临时目录（cwd 一换，
    “只允许访问会话工作目录”就把 %TEMP% 里的 TASK.md 挡在外面）。③ cron 以**关闭的 stdin** 启脚本时，
`subprocess.run` 继承无效句柄 → `[WinError 6] 句柄无效`，`sentinel_tick.py:114` 缺 `stdin=subprocess.DEVNULL` 必中；
实测 tick.log 682 行里 359 行 rc=1 全是这个。三件都修完再谈“模型不行”。

34a. **同一 WinError 6 缺陷在监控件里没修全（2026-12-07 实测）**：`sentinel_tick.py` 已带 `stdin=DEVNULL`，
但 `kanban-watchdog.py`（L160/L175/L266）和 `progress_snapshot.py`（`_spawn` L100）三处 `subprocess.run`
仍裸继承 stdin。网关重启后（gateway-exit-diag 记 `console_window_attached: true` 的新形态）cron 起的
包装壳拿到无效 stdin → 指纹整行塌成 `PROG_ERROR kanban_list cli_OSError` + `WATCHDOG_ERROR OSError`，
**一次命中 6/9 块板**（jtdb、hljjt-hcgccloud、hermes-update、jt-business-partner-mcp、tunnel-management、ys-beichun）。
判据与坑：① 这是**监控失明**不是板上有事——别把 error 指纹当进度变化汇报；② 板上真状态要自己带
`stdin=DEVNULL` 复跑 `progress_snapshot.py --board <板>` 才拿得到（实测复跑即出完整 32 卡指纹）；
③ 修复优先级：包装壳层 `exec ... </dev/null` 是零改码的立即止血（本机唯一没中招的 `progress-xhhk.sh`
就是这么写的），脚本层 `stdin=subprocess.DEVNULL` 是根治，两处都要落，且 kit 源
`D:/MyCode/hermes-workflow-kit/scripts/` 与项目 `.hermes/scripts/` 两份副本一起改，否则重跑 bootstrap 回退；
④ 潜伏态：`monitor_last_output.txt` mtime 早于网关重启时刻的板（north-pure-sync-web、
report-changes-in-detail 停在 12-06 20:50）不是健康，是还没跳下一轮，下个 tick 同样崩。
⑤ 12-07 复核：本机 9 个 `progress-*.sh` 只有 `progress-xhhk.sh` 带 `</dev/null`，其余 8 个全瞎
（report-changes-in-detail 已崩，与预测一致）。**判失明用可复现的对照实验**，不要靠猜：
`python progress_snapshot.py --board <板> </dev/null` 出完整指纹、`... <&-`（关闭 stdin）复现
`PROG_ERROR kanban_list cli_OSError` + `WATCHDOG_ERROR OSError`，即坐实是监控件而非板上有事。
⑥ **脚本自己吞了 OSError 会造 rc=0 假绿**：`progress_snapshot.py` 捕获异常后打 `PROG_ERROR` 行仍
exit 0 ⇒ `progress-tracker.sh` 的 `PROG_ERROR progress_snapshot_invocation_failed` 分支永不触发、
cron `jobs.json` 恒记 `last_status=ok`。所以失明只能靠读指纹正文发现，读 rc/last_status 一律无效
（印证第 17 条）。
27. **`claim` 会改写工作目录，但只在 dir/worktree 卡上可信**：`hermes kanban claim` 内部
    `resolve_workspace` 后打印 `Workspace: <path>` 并落库；`dir`/`worktree` 卡要拿它覆盖 caller 传的仓库根
    （worktree 卡在这一步才创建工作树，用仓库根派发＝改错仓；卡的 worktree 被清掉后更是必错）。
    但 legacy 卡 `workspace_kind` 为空＝`scratch`，claim 给它**现建一个空目录**——照搬就把 worker 扔进空目录零产出。
    判据：`WF_CARD_WORKSPACE_KIND`（哨兵从 `list --json` 透传）为 `dir`/`worktree`，或该路径带 `.git` 才采纳；
    工作目录不存在则 block+reclaim 拒派，不许硬跑。
28. **`hermes` CLI 的 stdout 噪音会毒死 JSON 解析，必须容忍式解析**：本机每次调用都往 stdout 打
    `hermes: a source update could not be finished automatically ...`（陈旧 update 锁），
    `json.loads(stdout)` 直接崩 ⇒ 哨兵整轮 EnvError、watchdog 只输出 `WATCHDOG_ERROR bad_json`、测试里
    `awk '{print $2}'` 取卡号取到噪音词。修法：`wf_common.loads_tolerant()` 逐行只从**行首** `[`/`{` 起
    `raw_decode`（从任意 `[` 起会把模型名 `group/glm5.3-flash[1m]` 误读成 `[1]`），且只接受 list/dict；
    `kanban-watchdog.py` 是单文件部署件（bootstrap 只拷这一个文件），必须内联同一函数，不能 import wf_common。
    测试脚本取卡号一律 `grep -oE 't_[0-9a-f]{8}' | head -1`。
28b. **同一道关闭 stdin 的坑也打死了 progress 监控（2026-12-07 实测）**：网关在 11:43:21 被桌面端重启后（`gateway-exit-diag.log` 记 `gateway.start`，`console_window_attached: true`），cron 子进程的 stdin 变成无效句柄，`progress_snapshot.py:_spawn()` 与 `kanban-watchdog.py` 的 `subprocess.run` 都没带 `stdin=subprocess.DEVNULL` → 起 `hermes.exe` 抛 `OSError(9,'句柄无效。',None,6,None)` → 指纹恒为 `PROG_ERROR kanban_list cli_OSError` + `WATCHDOG_ERROR OSError`。**指纹恒定 = 只唤醒一次，之后监控全盲**（板上真变化不再改指纹）。判据/修法：`exec 0<&-; python progress_snapshot.py --board X` 复现，加 `< /dev/null` 即正常；两种修法任选其一——① 包装壳 exec 行加 `</dev/null`（本机唯一还正常的 `progress-xhhk.sh` 就是这么写的），② 脚本里补 `stdin=subprocess.DEVNULL`（已实测有效）。排查顺序：先比各板包装壳有无 `</dev/null`，再比 `monitor_last_output.txt` mtime，别先怀疑看板。

29. **哨兵包装壳的 rc 必须如实透传，`return 0` 是假绿制造机**：`sentinel_tick.py` 曾注释“内部异常也返回 0，
    避免 cron 报警噪音”，结果 cron 每轮 ok、包装壳 `rc==0 才 touch` 的全局心跳照样刷新，而该板哨兵早已
    WinError 6 死掉——巡检假绿。现在 `return rc`：坏了就让 cron 报红，宁可吵也不要假绿。
30. **写 TASK.md 绝不能用未加引号的 heredoc**：`cat > "$task_md" <<EOF` 里正文与静态约束的反引号会被
    bash 当命令替换**执行**——实测每轮派单都次生一次 `hermes`（无子命令 → 起 TUI →
    `NoConsoleScreenBufferError` 整段 traceback）和 `A: command not found`（来自「`A && B`」示例），
    而且卡正文只要带反引号就等于**任意命令注入**。写法：`{ printf '...%s...' "$prompt" ...;
    cat <<'EOF' ... EOF; } > "$task_md"`——动态值走 printf、静态段用引号 heredoc。
    静态守卫见 `tests/test_dispatch_guards.sh` B0（禁止 `<<EOF` 写 TASK.md）。
31. **claude 侧 `API Error: 400 ... has no enabled models` 是网关侧瞬时缺模型，不是派单链路故障**：
    实测同一分钟内 `claude -p "只回复 OK"` 成功、而 lane 里那次 400（`Profile 'glm' has no enabled
    models`）→ `terminal_reason: api_error`、worker exit=1、卡被 block。遇到这类 400 先直接重跑一次
    `claude -p` 判定，别去改 dispatch-lane 逻辑；卡 block 后按 §3 处置重派即可。
32. **只读/审计卡必须先声明，否则零改动必被熔断**：守卫⑥的产出信号只有「HEAD / 工作区指纹有没有变」，
    读代码写结论、查库出报告、核对口径这类卡天然零改动 ⇒ 判 EMPTY ⇒ block ⇒ 两次熔断（实测
    `t_cb5116ee`，而它的三条验收早已在 origin/master 满足）。**建只读/审计卡时把 `[audit]` 写进标题**
    （`card_check.AUDIT_MARKER`，大小写不敏感），手工临时派单用 `AUDIT_CARD=1`。放行时 verdict 写
    `audit skip：…` 进卡摘要留痕；dispatch-lane 还会在 TASK.md 加「## 审计卡模式」段明确
    「不要为了凑产出而改文件」——不写这段 worker 会硬造一个改动，把只读卡变成修改卡。
    绝不允许把「零改动也算完成」整体放宽（那会放过所有假 done）：无标记的普通卡零产出仍判 EMPTY（B4）。
33. **P20 起不存在 Codex 全流程车道**：不要再按旧 P11/P18/P19 的沙箱与代提交方案新增 Codex 分支。全部代码由 `cc-*` 承担；`cx-*` 在 claim 前拒绝。历史事故记录只在 CHANGELOG 中保留。
34. **哨兵派单是并行的（预算制），并发参数才有意义**：`WF_MAX_CONCURRENT=2` + `WF_MAX_PER_AGENT=1`
    的语义是"预算内多个 worker 同时跑"，串行实现会让第二张卡等第一张 worker 跑完（实测 75s+100s 串成
    4 分钟）。现在判定循环只收集候选（名额 = 上限 − 已在跑，per-agent 名额含本批已选中），
    循环后 `ThreadPoolExecutor` 并行派，日志有 `PARALLEL N 张卡同时派单`。
    别把"派单返回慢"当成故障：并行派单本来就要等最慢的那张卡收尾。
35. **同一块板只许一个哨兵实例派单（板级文件锁）**：两个实例同时 `list` 都看到同一张 ready 卡，
    `hermes kanban claim` 又不保证唯一成功 ⇒ 同一张卡被派两次、两个 worker 并在同一仓库写
    （实测 verify-dual 板：cc 卡 1 秒内双派）。`card-sentinel.py` 现用 `<state>.lock` 操作系统
    文件锁（Windows `msvcrt.locking` / POSIX `fcntl.flock`），抢不到打印 `SKIP tick-lock` 退出 0
    ——**这不是错误**，别当故障排。**绝不能用 `os.kill(pid, 0)` 探活**：Windows 上它会直接杀进程。
36. **看板测试卫生三条（都实测造成过假红/真副作用）**：① 测试板名必须带 `$$`——`boards rm` 是归档，
    归档板同名无法再 `create`（`board … is archived; refusing to recreate its database`，曾连锁
    29 条断言全红假回归）；② 只做 dry-run 断言的卡（S1/S2b）要立即 `complete` 收掉——它们留在
    ready 会占掉后续真派轮次的 `max_per_agent=1` 名额；③ 数"派了几次"
    要按 fake 执行器的 `START` 行计数，别按 tid 出现次数（TASK.md 内容里也有 tid，一次派单会命中两行）。
37. **单车道下不要恢复 Codex 专属沙箱/代提交逻辑**：P20 已删除这些分支；Claude 的 TASK.md 原生路径修复与既有产出守卫仍必须保留。部署若需进度 cron，只在 `--with-cron` 且用户已明确模型选择时创建。
38. **测试/冒烟的清理动作必须先证明进程已死**：前台 `timeout` 打断不了已经起飞的测试（每条 hermes CLI ~8s，
    guards 全程 8–10 分钟），残留进程会继续跑；此时 `boards rm --delete` 会把测试自己的板删掉（后续断言全假红），
    `rm -rf .test-tmp` 报 `Device or resource busy`。规矩：长测试一律 `background=true, notify=true`；
    清理前 `ps -W | grep /usr/bin/bash` 确认无存活，看到 busy 就先杀进程再删，不要把 busy 报错当"删掉了"。
39. **lane 的产物边界要自己核，别信"它在仓库里干活"**：`Write`/`Edit` 会**自动补齐父目录**，
    派单 prompt 里路径写错一个字就在仓外长出一整棵空树，而 lane 自删会被沙箱（工作目录白名单 /
    `..` 穿越检测 / 需审批的 `cmd rmdir`）全部挡住，随后带着残留静默结束。发现仓外可疑目录时：
    `stat -c '%n | birth=%w'` 取**创建时刻**（mtime 会被后续写覆盖）→ 换算成本地时区后到
    `~/.claude/projects/*/*.jsonl`（UTC 时间戳）按秒对齐 → 打印该时间窗的 `tool_use` 定到具体那次调用 →
    `git show <commit>:<path>` 比对内容确认可丢弃 → 报"何时/谁/为什么/能否删"等用户拍板。
    完整取证与预防清单见 `references/lane-artifact-forensics.md`。

## 参考资料

- `references/dispatch-lane-triage.md` — 派单异常、运行中静默及收尾状态的分层取证。

- `references/lane-artifact-forensics.md` — 仓外游离目录/文件的归因取证（Birth 取创建时刻 ·
  UTC 对齐 claude 转录 · 自动建父目录残留的判据 · lane 自删被沙箱挡住的三种形态 · 派单路径预防），
  怀疑 lane 写错地方或发现"没人建过"的目录时读它
- `references/lifecycle-card-system.md` — 全生命周期卡体系设计（六段卡 · assignee 是路由键 /

  负责人由前缀派生 · 三态↔9 态映射 · 派发失败矩阵），要把卡从"只覆盖开发"扩到

  "分析→概设→详设→开发→验收→收尾"时读它，不要即兴设计

- `references/kanban机制说明书.md` — 机制唯一事实源（13 章 + 附录，含 2026-10-13 本机源码核实的

  "勘误与补录"节 E1–E6：附录 A 命令不全、§8.4 静默不派已改为记 `skipped_nonspawnable` 事件、

  配置键全表缺漏、`default_assignee` 兜底派出行为、`list --json` 无 claim_lock 字段）

