# 外部 lane 冒烟测试

- 分开记录「认领」「CLI 执行」「独立验收」「看板收尾」。外部 lane 的 `skipped_nonspawnable` 只表示 Hermes 内置 dispatcher 跳过，不是外部 CLI 失败。
- 用独立看板对 `cc-` 和 `cx-` 路由做一次性扫板测试时，不手动 claim；用卡号对应的 `claimed`、CLI 派发日志、可独立复算的任务结果、同一 run 的 `completed` 验证闭环。哨兵串行等待 CLI，后卡仍为 `ready` 不代表错派；一次性扫板也不证明常驻调度。CLI 中途告警以最终结果和看板记录判定，不凭告警或哨兵进程退出码单独判成败。Windows Git Bash 的 `cygpath -m` 可能已补齐 Hermes 可执行文件的 `.exe`，先验证转换后的路径，不再拼接扩展名。
- 只读测试以可独立比对的输出和工作区无变化为证据。使用 `dispatch-lane.sh` 前，为真正的只读冒烟卡加 `[只读]` 标题前缀，并核对 `card_check.py verdict` 返回 2 且明确命中「只读」；正文里的「只读」不参与判定，普通开发卡仍走 Git 产出守卫，不要设置 `SKIP_PRODUCE_CHECK=1`。重派后读回卡状态 `done` 和对应 run 的 `completed`，独立核对 HEAD 和 `git status`，不要把 `skip` 当成业务验收通过。
- 返修脏工作区时，附文件内容哈希或 diff 前后证据；只哈希 `git status --porcelain` 不能发现已有 `??` / `M` 路径上的内容变化。
- **改 `card_check.py` / 派发守卫本身时，取证用「旧码 vs 新码跑同一假执行器场景」的 A/B 对比**：同一条派发命令各跑一遍，把指纹、verdict 与退出码并排贴出来，而不是只证明新码通过。假执行器要精确制造目标盲区——例如只改一个已 `??` 文件的内容、既不 `add` 也不 `commit`；不要让假执行器用 `git add -A` + commit 收尾，那会把脏文件变成 HEAD 变化，绕过正要验证的盲区，测试会假绿。
- Windows 上用实际 worker 入口跑 `--version`；在哨兵的同一 shell 与工作目录中，用实际 `WF_HERMES` 跑一次只读 `kanban --board <板> show <卡号>`。移交 Bash 查到的路径时用 `cygpath -m "$(command -v hermes)"`，不要手拼 `.exe`；查到的路径可能已含扩展名，也可能是 shim。区分 worker 可执行、派单器可查卡和真实执行三种证据。
