# HLD/DD：Hermes 三职责与 Claude 单车道 v1.0

## 1. 总体设计

### M1 职责与路由
- `hm-analysis` / `hm-design`：主会话负责 AN/HLD/DD。
- `hm-progress`：进度跟踪 cron 的逻辑标签，不注册 Hermes profile。
- `hm-verify` / `hm-delivery`：独立审核子进程负责 QA/CLS。
- `cc-<角色>`：Claude Code 承担全部代码；`cx-` 不再是合法全流程路由。

### M2 单车道派单
- `card-sentinel.py` 默认 `WF_AGENT_PREFIX=cc-`，只向派单器提交 `cc-*`。
- `dispatch-lane.sh` 在参数检查后立即拒绝 `cx-*`，退出码 2，发生在 unblock/claim 之前。
- 其余输入统一为 Claude 车道；裸角色名仍补 `cc-`。
- TASK.md 只保留“全代码域”边界，由卡面 files_scope 控制文件，不按前后端禁改。
- 删除 Codex 专属分支、配置、沙箱约束及 worktree 代提交逻辑；保留守卫⑥、审计卡、原生 TASK.md 路径修复、角色加载与权限模式。

### M3 模型配置与执行器
新增 `scripts/hermes_roles.py`，纯标准库，提供：
- `resolve --role progress|review`：从环境变量/wf.env 解析配置。
- `command --role progress|review`：输出供 shell 安全读取的模型参数；不输出凭据。
- `summary`：输出两角色配置来源与状态。
- `review --prompt-file <path> --workdir <dir>`：启动独立 `hermes chat` 子进程。

每个角色支持两种显式形态：
1. 独立配置：`<ROLE>_PROVIDER` + `<ROLE>_MODEL`，同时传递；缺 model 视为未配置，不能只有 provider 就猜测。
2. 继承配置：`<ROLE>_MODEL=inherit-main`；不传 `--model/--provider`，由 Hermes 当前主会话配置解析。`<ROLE>_PROVIDER` 必须为空。
3. 停用：`<ROLE>_MODEL=disabled`；返回明确不可用状态，不启动 Agent。
4. 未配置：空值；返回 `unconfigured`，由部署器提示选择，绝不自动当 inherit-main。

模型实际来源写入运行报告：explicit / inherit-main / disabled / unconfigured。命令执行失败原样返回非零，禁止换模型重试。

### M4 进度跟踪
新增 `scripts/progress-tracker.sh`：
- 由 cron 以 Agent 模式调用，脚本只收集显式板的只读指纹。
- cron 自身用 `--model/--provider` 固定独立模型；inherit-main 不传模型参数。
- disabled/unconfigured 不创建或启用进度 cron，输出待配置状态。
- cron prompt 只允许核对、报告、评论和升级异常，不允许 complete/archive/commit/push。
- 默认每 15 分钟，只有 `--with-cron` 才创建，保持部署 opt-in。

### M5 审核
- `hermes_roles.py review` 每次启动新的 `hermes chat --oneshot --in <项目>` 子进程。
- 审核 prompt 文件由 Hermes 主会话按 QA 卡生成，包含证据路径、验收项、禁止改码和模型留痕要求。
- 审核模型配置缺失/停用时不启动，返回明确错误；审核失败不自动继承主会话。
- 审核报告由审核子进程输出，主会话只核对实际命令、退出码、报告与看板证据，不自报替代审核。

### M6 部署提示
`bootstrap-machine.sh` 增量支持：
- `--progress-model`、`--progress-provider`、`--review-model`、`--review-provider` 显式参数；值可为 `inherit-main` 或 `disabled`（model 字段）。
- 已有 wf.env 配置优先保留，不用空参数覆盖。
- 交互终端且缺配置：完成资产落地后在收尾暂停，逐项询问 inherit-main / disabled / 输入模型；输入模型时另问 provider。
- 非交互：不等待，输出 `MODEL_CONFIG_REQUIRED role=...`，给出手动配置键及两种选择，角色保持未配置。
- `--with-cron` 只在 progress 可用时创建/启用进度 cron；否则说明未创建。
- 不读取/写入 `~/.claude/settings.json`，不改主配置 config.yaml，不接触 .env。

## 2. 文件级实施方案

### DEV-1 单车道（Claude Code）
白名单：
- `scripts/card-sentinel.py`
- `scripts/dispatch-lane.sh`
- `config/wf.env.example`
- `tests/test_sentinel.sh`
- `tests/test_dispatch_guards.sh`
- `tests/test_watchdog_signals.sh`

TDD：
1. 新增/改写断言：cx 哨兵不派；直接 cx 派单在 claim 前 rc=2，卡仍 ready，Claude/Codex 均未调用；cc 正常，裸角色补 cc；TASK.md 无前端禁改。
2. 在旧实现上运行并确认新断言失败。
3. 收敛默认前缀与 Claude 唯一执行分支，删除 Codex 全流程配置。
4. 保留并验证原生 TASK.md 路径修复。

### DEV-2 角色模型、部署与巡检边界（Claude Code）
白名单：
- 新增 `scripts/hermes_roles.py`
- 新增 `scripts/progress-tracker.sh`
- `scripts/bootstrap-machine.sh`
- `scripts/kanban-watchdog.py`
- 新增 `tests/test_hermes_roles.sh`
- `tests/test_bootstrap.sh`
- `tests/run_tests.sh`

TDD：
1. 配置矩阵：explicit / inherit-main / disabled / unconfigured；不完整配置报错；无凭据输出。
2. review 用假 hermes 验证独立模型参数、继承不指定、停用/未配置零调用、非零透传。
3. bootstrap 交互继承/停用、非交互提示不等待、已有值保留、progress 可用才建 cron。
4. watchdog 保持信号输出，不含写板动作；hm-* 是合法 Hermes 逻辑标签，cx-* 为不支持路由。
5. 最小实现后跑定向和全套测试。

### DOC-1 制度与文档（Hermes 主会话）
- 更新 `Hermes_制度层.md`、模板 04/06/08/12/13、`project-workflow`、`kanban-executor`、`hermes-workflow-deploy`、`hermes-workflow-update`、`autonomous-delivery`、`README.md`、`USAGE.md`、`DEPLOY.md`、`通用角色库说明.md`、`通用角色库/fullstack-developer.md`。
- 保留 `agent-bridge` 通用 Codex 说明，只声明不属于全流程。
- CHANGELOG 新增本次版本，历史 P18/P19 记录不改写。

## 3. 状态与写板权限

- 哨兵/派单器：DEV 的 claim、heartbeat、block、done 回写。
- 进度跟踪：只读扫描 + 进度/异常评论；无 complete/archive 权限。
- 审核：QA/CLS 的 claim、request-changes、complete、archive；不得写代码。
- watchdog：机器信号，无自动写板/验收权限。
- 主会话：AN/HLD/DD 文档与建卡，不代替审核作 QA 结论。

## 4. 验证矩阵

- V1 脚本/Python 语法与引用完整性。
- V2 单车道及既有守卫全套回归。
- V3 角色配置矩阵和部署交互/非交互测试，全在临时 HOME。
- V4 文档扫描：有效流程资产无 cx/Codex 执行路由、无 CC 前后端禁改；通用 bridge/历史除外。
- V5 Hermes 独立审核子进程用临时配置和假 hermes 验证路由；真实模型不做计费探活。
- V6 diff 白名单与既有 TASK.md 修复逐行核对。
- V7 提交后核对本地/远端 HEAD，工作区无本次遗留。

## 5. 回滚

- 套件代码和文档通过提交反向恢复；不改写历史。
- 项目未部署，无业务项目回滚面。
- 新脚本和配置均为增量；wf.env 缺失键不阻断旧派单。
- 模型配置未提供时角色不启用，避免错误路由。
