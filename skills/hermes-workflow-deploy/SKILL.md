---
name: hermes-workflow-deploy
description: "Use when user says 部署工作流/装流程/换机部署 to a project."
version: 2.1.0
platforms: [windows, linux, macos]
---

# Hermes 工作流套件部署 Runbook（v5.0）

把 Hermes workflow kit 部署到目标机器/项目：铺 `.hermes/`、装 CC agent 角色、接看板与哨兵。
本文是 agent 按命令干活的 runbook——**先给命令，再给解释**；套件结构与部署映射的细节源是仓库根
`DEPLOY.md`（「二、部署映射」「三、部署步骤」），冲突时以它为准。日常更新（套件已有部署、要拉新版）
见 `hermes-workflow-update` 技能。

## §0 一条命令起步

```bash
# bootstrap-machine.sh 在仓库的 scripts/ 目录下
K=<kit根>/scripts
bash "$K"/bootstrap-machine.sh --project <项目根> --board <板名>        # 只探测，打印 OK/WARN/FAIL
bash "$K"/bootstrap-machine.sh --project <项目根> --board <板名> --apply  # 落地
```

先跑不带 `--apply` 的探测版，然后**按 FAIL 从上到下修**，每个 FAIL 一条可粘贴修法：

| FAIL | 修法 |
|---|---|
| claude 版本过低 | 安装/升级 Claude Code 到 ≥ 2.1.300（见 §1 第 1 条） |
| `~/.claude/agents/` 角色缺失 | `bash scripts/install-claude-agents.sh`（见 §2 第 2 步） |
| `wf.env` 缺失/字段缺 | 按 §2 第 5 步写 `wf.env` |
| 看板不存在或 slug 不对 | 按 §2 第 4 步建板，slug 必须等于 `WF_BOARD` |
| 哨兵 cron 缺 | `--apply` 后加 `--with-cron`（见 §2 第 6 步） |

## §1 v5.0 五条硬事实（写错就装不成，逐条给验证命令）

1. **`claude --version` ≥ 2.1.300**，否则 `claude --agent` 不认子代理。验证：`claude --version`，低于阈值先升级再继续，装了角色也白装。
2. **`~/.claude/agents/` 里的 `cc-*.md` 数量 = `通用角色库/` 顶层角色数**（现为 10：A 级 7 + B 级 3；其余角色已移入 `deprecated/`）。全部前后端代码都走 `cc-*`；不恢复 frontend 角色。
   验证：`ls ~/.claude/agents/cc-*.md | wc -l` 应等于 `ls 通用角色库/*.md | wc -l`；多出来的是陈旧副本，删掉；少则重装。
   注：`cx-*` 已废止，**不装 agent、不建 profile**，这里只数 `cc-*`。
3. **`hermes cron create` 的 schedule 是第一个位置参数**（没有 `--every` 这种 flag），job 名用 `--name`，
   `--script` **只认 `$HERMES_HOME/scripts/` 下的文件名**（不收路径）→ 哨兵包装壳必须先拷进
   `$HERMES_HOME/scripts/`，再挂 cron。
   写法：`hermes cron create "every 5m" --no-agent --name sentinel-<板> --script sentinel-<板>.sh --deliver local`。
   `--no-agent` 表示纯脚本执行、不拉 agent 不烧 token；把 job 名写在 schedule 位置会把 `sentinel-<板>`
   当 schedule 解析、直接报错。
4. **全局 watchdog 看的是 `$HERMES_HOME/logs/sentinel_state.json`，哨兵状态写在项目 `logs/`**
   → 包装壳必须在 tick 成功后补 touch 一份全局心跳，否则每轮误报 `SENTINEL_DEAD no-state`。
   验证：`ls "$HERMES_HOME/logs/sentinel_state.json"` 存在且 mtime 在最近一个周期内。
5. **给原生程序（git / python / hermes.exe）的路径必须写 `C:/x/y`**，`/c/x/y` 会报
   `cannot change to '/c/...'`。bash 内建（ls/cp/cd）两者都行；凡是传给原生 exe 的参数，一律盘符正斜杠。

## §2 六步部署顺序（每步：命令 → 期望输出 → 失败症状 → 修法）

1. **铺 `.hermes/`**（tar 镜像，含 `deprecated/` 清理）：
   ```bash
   bash skills/hermes-workflow-update/scripts/deploy-one-project.sh <项目根> --prune
   ```
   期望：`目录镜像完成`、校验段两列全 0、`角色=N 废弃=M`（与仓库 `通用角色库/` 顶层及 `deprecated/` 的数量一致）。失败症状：`✗ ... 不存在`（路径盘符错，见 §1 第 5 条）；
   角色数对不上 → 顶层残留旧副本没删干净，用 `--prune` 重跑或按 `diff -rq` 的 `Only in` 逐个 `rm -f`（**逐文件，不整目录 rm -rf**——整目录删会被安全层拦）。
2. **装角色**（CC agent，不是 Hermes profile）：
   ```bash
   bash scripts/install-claude-agents.sh --dry-run   # 先看将要做什么
   bash scripts/install-claude-agents.sh             # 加 cc- 前缀、改写 frontmatter name、幂等
   ls ~/.claude/agents/cc-*.md | wc -l   # 应等于 `ls 通用角色库/*.md | wc -l`（现 10）
   ```
   角色库源文件是裸名（`backend-developer.md` 等，无 `cc-` 前缀），**不能用 `cp` 直装**——CC 按
   frontmatter `name:` 匹配 agent，直接 cp 过去 `claude --agent cc-<角色>` 必报找不到。
   失败症状：`claude --agent <角色>` 报找不到 agent → 角色没装或 claude 版本 < 2.1.300（§1 第 1 条）。
3. **拷全局件**（watchdog + 技能副本，都在 `$HERMES_HOME` 下）：
   ```bash
   K=<kit根>/scripts   # 哨兵 cron 的 --script 只认 $HERMES_HOME/scripts/ 下的文件名（§1 第 3 条）
   cp "$K"/kanban-watchdog.py "$HERMES_HOME/scripts/"
   cp "$K"/sentinel-wrapper.sh "$HERMES_HOME/scripts/"
   ```
   失败症状：cron 每轮 `blocked_config` / script not found → 脚本没落在 `$HERMES_HOME/scripts/`，或路径写了 `/c/...`（§1 第 5 条）。
4. **建看板**：slug 必须等于第 5 步 `wf.env` 里的 `WF_BOARD`，两侧不一致是 `total_ready=0` 的头号真因（§4 第 1 行）。
5. **写/校 `wf.env`**：项目 `.hermes/config/wf.env`，字段与看板 slug 对齐；改完 `cat` 一遍核对。
   - 全部代码只使用 `cc-*`，`WF_AGENT_PREFIX=cc-`；Claude Code 模型仍由用户 cc-switch 自管。
   - `WF_HERMES_PROGRESS_MODEL/PROVIDER`：进度跟踪模型；`WF_HERMES_REVIEW_MODEL/PROVIDER`：独立审核模型。
   - 两个角色分别支持显式模型、`inherit-main`（明确继承主会话）、`disabled`（明确停用）。留空 = 未配置，**不等于继承**。
   - 交互部署缺配置时逐项询问；非交互完成资产安装后打印 `MODEL_CONFIG_REQUIRED role=...`，由用户选择，绝不自动继承。也可用 `--progress-model/--progress-provider`、`--review-model/--review-provider` 在部署时传入。
   - 主会话配置和 API Key 不由部署器修改；密钥不进入 wf.env。
6. **可选挂哨兵 cron**（`--with-cron` 时）：先确保包装壳在 `$HERMES_HOME/scripts/`（第 3 步），再：
   ```bash
   hermes cron create "every 5m" --no-agent --name sentinel-<板> --script sentinel-<板>.sh --deliver local
   ```
   schedule 是第一个位置参数；`--script` 只认 `$HERMES_HOME/scripts/` 下的文件名、`--no-agent` 不烧 token
   （§1 第 3 条）。`unrecognized arguments: --every` = 写法退化了（§4）。

### §2.1 给「已有 `.hermes/`、但从未接线」的项目补板 + 哨兵

症状：`verify-deploy.sh` 报 **3 通过 / 6 失败**，且失败项清一色是 `V6 缺 .../config/wf.env`、`V2/V7–V10 板名未知`，而 V3/V4/V5 全绿——资产是最新的，只是没建板、没挂 cron。

1. **先查既有板，别按项目名新建**：`hermes kanban boards`，再对候选板 `cat "$HERMES_HOME/kanban/boards/<slug>/board.json"` 比对 `default_workdir`。板名常常**不等于**项目名（历史 slug 如 `jtmcp`、`kjzfd`），按项目名新建会拿到一个空板、把历史卡和组织关系都丢掉，而且你写的 `WF_BOARD` 会和真实板对不上。
2. **`--board` 是单值，`--project` 可重复** → 多个项目各有不同板时，**一个项目跑一次** bootstrap，别指望一次传四组：
   ```bash
   bash scripts/bootstrap-machine.sh --project <项目根> --board <既有板slug> --apply --with-cron
   ```
   一次就把 `wf.env`（板名 + `WF_REPO`/`WF_PYTHON`/`WF_BASH`）、包装壳 `sentinel-<板>.sh`、`sentinel-<板>` cron（every 5m / --no-agent）都落好。
3. **接线不会误派旧卡**：哨兵对空 `assignee` 打 `SKIP <tid> assignee-not-lane`，历史 todo 卡不会被派单；会报事的是 `status=ready` 且 assignee 为空的卡（watchdog 报 `ASSIGNEE_DRIFT`）。
4. **验收**：`bash scripts/verify-deploy.sh --project <项目根> --skip-repo-tests` 应 **9 通过 / 0 失败**，V9 tick 行 `rc=0 dispatched=0 total_ready=0`；`hermes cron list` 里能数到 `sentinel-<板>`。
5. 新 `wf.env` 通常被 `.gitignore` 挡住，`git status` 里看不到它——**不代表没生成**，`cat` 一遍确认板名。
6. 新建板若 `default_workdir` 为空，把板目录 `board.json` 的 `default_workdir` 补成项目绝对路径（先用 `.bak.<ts>` 备份），否则按板默认目录建卡会没有工作区。

## §3 验收：先跑 verify-deploy.sh（v5.0-P9 起，一条命令替代原四件套）

```bash
bash <kit根>/scripts/verify-deploy.sh --project <项目根> --board <板名>
```

- **退出码**：0 = 验收全过；1 = 有 FAIL 项（每条 `✗ Vn ... —— 修法：<可粘贴命令>`，逐条修完重跑）。
- 覆盖原来的验收四件套：V1 仓库自检（`tests/run_tests.sh` 0 失败）、V2 `bootstrap-machine.sh`
  探测 `FAIL=0`、V3 `~/.claude/agents/cc-*.md` = 通用角色库顶层角色数（现 10）、V4 全局件 md5 + `kanban-executor` version 一致、
  V5 项目 `.hermes/` 资产齐、V6 板名一致、V7 看板存在、V8 哨兵 cron、V9 哨兵真跑（rc=0）、
  V10 watchdog 无 `SENTINEL_DEAD`、V11 冒烟（`--smoke` 才跑，见下）。
- 两个跳过开关，都只标 SKIP、不算失败：
  `--skip-repo-tests` 跳过 V1（`tests/run_tests.sh` 太慢时用）；
  `--skip-watchdog` 跳过 V10（无 cron 的沙箱/CI、或 watchdog 还没部署时用）。
- `--smoke` 做端到端冒烟，**安全设计**：在一次性临时板 `verify-smoke-<pid>` 上建 `[SMOKE]` 卡 →
  跑 `card-sentinel.py --board <临时板> --dry-run`（**plan-only**，只打印 `WOULD_DISPATCH <卡ID>`，
  不写 state、不调派单器）→ 归档卡 → 删板，全程 `trap` 兜底清理。
  临时板没有任何 cron 订阅，所以目标板的活哨兵（每 5 分钟一跳）不会把冒烟卡当正常卡派给 lane。
  **绝对不要**改成真 tick：真 tick 会拉起 claude lane，既烧 token 又可能改项目文件。
- **流程**：先跑本脚本；对 FAIL 项再按下表（§4 对照表）修，修完重跑到 `0 失败` 才算部署完成。
  某项要手工复核时，命令对照表见仓库 `DEPLOY.md` §八「脚本不过时怎么手工查」。
- 原四件套手工步骤（备查）：`bash tests/run_tests.sh` 全绿；`wf.env` 的 `WF_BOARD` 与看板 slug 一致；
  手动跑 `python "$HERMES_HOME/scripts/sentinel_tick.py" --project <项目根>` 后 `logs/tick.log` 出现
  `rc=0 ... total_ready=N`；`python "$HERMES_HOME/scripts/kanban-watchdog.py" --board <板>` 无
  `SENTINEL_DEAD`（有则哨兵没跑过或包装壳没补全局心跳，§1 第 4 条）。

### §3.1 跑 `tests/run_tests.sh`（V1）的节奏规则

- **时间预算**：整套 20–25 分钟；每个 `hermes kanban` CLI 调用约 6 秒，场景块里 `test_sentinel.sh` 最慢（约 6 分钟）。**十几分钟没有新输出不等于挂死**——先判活再动手：`time hermes kanban boards` 约 6 秒就说明只是慢，或看进程树当前在跑哪个 `tests/test_*.sh`。真挂了在 git-bash 里必须 `powershell -NoProfile -Command "taskkill /PID <pid> /T /F"`（`taskkill //PID` 无效）。
- **套件跑着时不要改仓库里的文档/skill**：引用完整性是静态扫描，会抓到「改了但还没补前缀」的中间态，凭空多一条失败。
- **某一步失败先单独重跑那一步的命令**（引用完整性就是 `python scripts/check-references.py`），全绿即通过；不要为一条失败重跑 25 分钟全套。
- **说明文字里不要裸写相对 `$HERMES_HOME` 的路径**：`scripts/check-references.py` 只剥以 `~` 或 `$VAR` 开头的 token，不加前缀的部署目标路径会被当仓内路径报断链（本节自己就踩过一次）；写成 `$HH/skills/...` 或 `$HERMES_HOME/skills/...`。

## §4 换机常见失败对照表（症状 → 真因 → 修法）

| 症状 | 真因 | 修法 |
|---|---|---|
| `total_ready=0` 永远为 0 | 板名不一致（看板 slug ≠ `WF_BOARD`）或 assignee 无合法前缀 | 对齐 slug 与 `wf.env`；卡片 assignee 改成 `cc-*`（全部代码均 Claude Code）；`WF_AGENT_PREFIX=cc-`。`cx-*` 已废止，需人工改派，不会自动转换 |
| `SENTINEL_DEAD no-state` | 哨兵没跑过一次，或包装壳 tick 成功后没补 touch `$HERMES_HOME/logs/sentinel_state.json` 全局心跳 | 先手动跑一次 `sentinel_tick.py`（§3 第 3 条）；检查包装壳是否补了全局心跳（§1 第 4 条） |
| `claude --agent` 报错 | 角色没装进 `~/.claude/agents/`，或 claude 版本 < 2.1.300 | `bash scripts/install-claude-agents.sh`（§2 第 2 步）；`claude --version` 升级（§1 第 1 条） |
| `cron create` 报 `unrecognized arguments: --every`（或把名字当 schedule） | schedule 是第一个位置参数，job 名用 `--name`，不是第九个 flag | `hermes cron create "every 5m" --no-agent --name sentinel-<板> --script sentinel-<板>.sh --deliver local`（§1 第 3 条） |
| `cannot change to '/c/...'` | 给原生程序传了 MSYS 路径 | 改写 `C:/x/y` 盘符正斜杠（§1 第 5 条） |
| `bootstrap-machine.sh --check` 报 watchdog / 技能副本「md5 不一致（旧版）」，但两份字节相同 | `md5sum` 是原生 exe，反斜杠 Windows 路径没过 `to_native` → MSYS 转义，$1 被整行加 `\` 前缀，`cut -d' ' -f1` 拿到 `\<hash>` 恒不等于 hash | 比对统一走 `_md5()`：`md5sum "$(to_native "$1")" 2>/dev/null \| cut -d' ' -f1 \| tr -d '\r' \| sed 's/^\\//'`；**空 hash 不算一致**（防读不到时假绿）。新增比对点照抄这个函数，别直接裸调 md5sum |
| 技能索引里凭空多出 `devops/kanban-executor.bak.<时间戳>` 这类同名技能 | 旧技能副本被 `mv` 成 `$HERMES_HOME/skills/.../x.bak.<ts>`，备份目录落在 skills 树**内部** → 被技能发现当成新技能 | 备份一律落 `$HERMES_HOME/.skill-backups/`；`skills/` 树下永远不留 `.bak` 目录，发现 stray 就 `mv` 出去并数一遍 |
| 验收恒为 **3 通过 / 6 失败**，失败项全带「板名未知 / 缺 `config/wf.env`」 | 项目只有 `.hermes/` 资产，从未建板、没挂哨兵 | 按 §2.1 补板接线：先查既有板 slug → `bootstrap-machine.sh --project <p> --board <slug> --apply --with-cron` → 重跑 verify 至 9/0 |

## §5 回滚

- **退回手动派发**：删项目 `<项目根>/.hermes/config/wf.env` 即可，套件其余文件无害。
- **停哨兵**：`hermes cronjob pause sentinel-<板>`（别删 job，恢复只需 unpause）。
- **全局件**：覆盖前都留了 `.bak.<时间戳>` 备份，出问题用备份还原 `$HERMES_HOME/scripts/` 与技能副本。
- **项目 `.hermes/`**：`deploy-one-project.sh` 每次跑前自动备份 `<scratch>/deploy/<项目名>-<时间>.tgz`，从那里解包还原。
