# PRD：Hermes 三职责分工与单 Claude Code 编码车道 v1.0

## 1. 背景与目标

当前全流程把 Hermes 的分析设计、进度跟踪、验收归档混在主会话，并保留 Codex 前端车道。本次将 Hermes 拆成三个职责清晰、执行上下文独立的部分；所有代码统一交给 Claude Code；部署时为进度跟踪与审核配置模型，缺配置必须由用户决定继承或停用。

## 2. 已确认决策

- D1=A：主会话 + 进度跟踪 cron/子代理 + 独立审核上下文，不新建真实 Hermes profile。
- D2 最新口径：全部代码由 Claude Code 完成，不区分前后端；Codex 退出全流程，通用 agent-bridge 能力和本机 Codex 安装不动。
- D3=A：巡检只发现和上报，进度角色跟踪，审核角色独立验收和归档。
- D4=A：既有卡 `t_7022ac71` 保持现状，不顺带派单。
- D5=A：本次只改并推送套件源，不批量更新项目、不改本机 cron。
- D6=A：交互部署缺模型时暂停询问；非交互完成资产安装并标待配置，输出继承/停用选项，不擅自继承。
- D7=A：提交推送包含当前两个未推送提交、既有 TASK.md 原生路径修复和本次改造。

## 3. 用户故事与验收标准

### US-01 Hermes 主会话只负责 S1～S4
- AN/HLD/DD 归属主会话；不负责持续巡检、最终验收或归档。
- 产出 PRD/HLD/DD、任务拆解、依赖和文件边界。

### US-02 Hermes 进度跟踪独立运行
- 使用带 Agent 的 cron，可单独固定 provider/model。
- 核对看板状态、依赖、超时、阻塞、派单异常并输出报告。
- 不执行最终 complete/archive，不代替审核验收。

### US-03 Hermes 审核独立运行
- 使用独立 `hermes chat` 子进程，可单独传 provider/model，不裸用继承父模型的 delegate_task。
- 独立核对 diff、文件范围、测试与构建，输出 QA 报告并完成 CLS 归档。
- 审核发现缺陷只登记和返修，不亲自写代码。

### US-04 全部代码归 Claude Code
- DEV 只使用 `cc-<角色>`，不创建或派发 `cx-*`。
- 前端、后端、SQL、脚本、WinForm Designer/resx 均可交 Claude Code。
- 现有 10 个角色、Claude 默认模型、工具权限、`--agent` 加载和产出校验不变。

### US-05 Codex 退出全流程
- 哨兵和派单器只认 `cc-`。
- `cx-` 在 claim 前明确拒绝，不启动任何 worker，不改变卡状态。
- 通用 agent-bridge 的 Codex 命令、本机 Codex 配置、历史文档和 deprecated 角色不删除。

### US-06 部署模型配置可独立选择
- `WF_HERMES_PROGRESS_MODEL/PROVIDER`、`WF_HERMES_REVIEW_MODEL/PROVIDER` 分别配置。
- 支持 `inherit-main` 显式继承和 `disabled` 明确停用。
- 配置缺失不阻断静态资产安装；交互部署暂停询问，非交互部署输出待配置提示和两种选择。
- 不修改主会话或 Claude Code 模型配置，不保存 API Key。

### US-07 巡检与审核边界明确
- watchdog 只输出机器信号，不自行 complete/archive/commit/push。
- `DONE_UNVERIFIED` 是交审核的信号，不是巡检验收授权。
- 现有全局 current 指针盲区与共享心跳问题另立技术债，本次不混改。

## 4. 非功能要求

- NFR-01：只增量修改，既有 TASK.md 原生路径修复必须保留。
- NFR-02：全部脚本先用测试复现旧行为，再最小修改；全套回归零失败。
- NFR-03：所有测试使用临时 HOME、看板和假执行器，不触业务项目、真实 cron 或真实模型。
- NFR-04：模型配置解析禁止静默回退；报告记录配置来源，不记录凭据。
- NFR-05：部署镜像保留项目 wf.env 等本地配置，不在本次部署到任何业务项目。

## 5. 范围外

- 不处理 `t_7022ac71`，不修改现有业务卡。
- 不修复 watchdog current 指针和共享心跳的既有架构问题，只明确边界并登记后续改进。
- 不卸载 Codex、不修改 agent-bridge 通用 Codex 能力。
- 不新增/恢复前端专属 Claude 角色。
- 不批量同步项目 `.hermes/`、HERMES_HOME 或 cron。

## 6. 交付物

PRD/HLD/DD、制度与模板更新、单车道派单器、进度与审核运行脚本、模型配置解析与部署提示、回归测试、交付验证报告、版本记录、提交与远端推送证据。
