# Hermes 进度门禁与验收证据 · PRD/HLD/DD

**基线**：P20 `02bb1c3`。用户明确要求 Claude Code 部分不动。冻结 Claude Code 车道、角色、模型、调用、派发器、派单哨兵及其测试。只改套件源中的 Hermes 进度及独立审核；不部署业务项目、不改真实 cron、模型或板 schema，不提交不推送。新增派发前版本守卫的原方案废止。

| 编号 | 行为 | 独立验收 |
|---|---|---|
| US-01 状态同步 | `hm-progress` 从明确指定的板读取，只用评论同步阶段、下一责任方及依据 | 同计数但卡状态互换时指纹变化；同快照稳定；查询异常有信号 |
| US-02 门禁汇总 | 普通下游沿用 DEV 依赖；必验下游走既有 `DEV → QA → 下游` | QA 未完成时下游等待，QA 通过后下游可就绪；不改派发器 |
| US-03 阻塞升级 | 复用 watchdog 信号，记录卡号、阻塞、处理人及升级条件 | 只报告/评论；不封卡、认领、解锁、重派、归档 |
| US-04 审核证据 | S6 独立重跑、核对改动范围和 DoD，结构化记录被验 DEV 卡和全长 Git 提交；S7 只核清单和追踪矩阵后归档 | `show --json` 能从 `runs[].metadata.wf_qa_v1` 读回；退回或待补证不结案；`DEV done` 不等于 `QA pass` |

## 设计与实施

- 保留全局 watchdog。Hermes 进度 monitor 增加板限定、稳定的卡级状态和 QA 证据变化；不把滚动时间或进度评论本身作为唤醒信号。Bootstrap 和手工部署 prompt 同步明确四项职责及禁止项。不改既有调度间隔、供方配置或实际 cron。
- S4 用 `--parent <QA卡ID>` 创建必验下游，QA 挂 DEV；已有卡依赖命令为 `hermes kanban link <父卡> <子卡>`。S6 固定并复验具体提交，结案前重查版本，只有通过才用 `complete --metadata` 写 `wf_qa_v1`（`verdict=pass`、`dev_task_id`、`commit`、`evidence`），并读回；退回或待补证仅记录事实，不结案。S7 只归档不重做 QA。
- 原生看板依赖是硬等待，但不自动撤销 QA 通过，也不复查派单前版本。QA 结案后如有变更，责任方在下游启动前暂停并重新走 QA；进度发现异常只升级，不声称能够硬拦截。
- 文件白名单：Hermes 侧 `progress-tracker.sh`、`bootstrap-machine.sh` 中的进度 prompt/接线、新增进度快照模块及回归；制度、工作流技能和相关模板/使用说明。不动 `dispatch-lane.sh`、`card-sentinel.py`、`agent-bridge.sh`、全局 `kanban-watchdog.py`、角色库或用户未跟踪的两份设计拆分 PRD。
- Hermes 独立运行监控回归和隔离板原生依赖探针，不采信 Claude 自报；未提交的产物不能声称通过了版本绑定门禁。
