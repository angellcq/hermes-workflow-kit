# 部署指南（Deployment Guide）

> 把 Hermes Workflow Kit 部署到**目标项目的 `.hermes/`**（项目级工作流，加载项目后生效）。

## 一、部署目标

套件内容只进目标项目根目录的 `.hermes/`，**不部署到 Hermes 全局 home**。打开该项目、加载 `.hermes/` 后工作流才生效。

设：
- `SRC` = 套件本地仓（本机事实源 `D:/MyCode/hermes-workflow-kit`；别处部署时显式指定，不要依赖脚本缺省路径）
- `PROJ` = 目标项目根（如 `D:/MyCode/jt-dream-database`）

## 二、部署映射

| 套件内容 | 项目位置 |
|----------|----------|
| `Hermes_制度层.md` | `.hermes/Hermes制度层.md`（去下划线） |
| `Hermes模板库/` | `.hermes/Hermes模板库/` |
| `skills/` | `.hermes/skills/` |
| `config/` | `.hermes/config/` |
| `scripts/` | `.hermes/scripts/` |
| `通用角色库/` | `.hermes/通用角色库/` |
| `通用角色库说明.md` | `.hermes/通用角色库说明.md` |
| `CHANGELOG.md` | `.hermes/CHANGELOG.md` |
| `USAGE.md` | `.hermes/USAGE.md` |

> 不部署（套件自身元文档/自测）：`README.md`、`DEPLOY.md`、`LICENSE`、`tests/`、`.git*`。

## 三、部署前置检查

部署前跑这四条命令，每条都有明确的判定标准：

```bash
claude --version                                   # 必须 ≥ 2.1.300（--agent 支持）
ls ~/.claude/agents/ | wc -l                       # 记录数量基线；装完再数一次应变大
echo $CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS         # 期望 1（agent teams 开关）
test -f "$PROJ/.claude/settings.json" && echo ok   # 项目级 settings 存在
```

- **`claude --version`**：低于 2.1.300 时 `--agent` 不认，角色装上也调不到。
- **`ls ~/.claude/agents/ | wc -l`**：agents 目录常被别的套件塞满（本机实测 187 个，裸名已被占），所以本套件装角色一律加前缀（默认 `cc-`，装到 `~/.claude/agents/cc-<name>.md`）。基线数字用于装完对比——应增加 10（角色库顶层数量）。
- **`CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS`**：只影响 agent teams 功能，不影响 `--agent` 单 agent 加载；期望为 1 但缺失时不阻塞部署。
- **`.claude/settings.json`**：项目级 settings 缺失会导致权限模式不可控（CC 子 agent 写文件在多数权限模式下会被弹窗卡死）。

角色安装（替代已废弃的 `sync-roles-to-profiles.sh`）：

```bash
bash "$SRC/scripts/install-claude-agents.sh"          # 装到 ~/.claude/agents/cc-*.md
# 加载：claude -p --agent cc-<name>
# ⚠ 不要用 Agent 工具派发角色（写文件会被权限弹窗卡死，四种权限模式实测全失败）
```

## 四、部署步骤

```bash
SRC="D:/MyCode/hermes-workflow-kit"
PROJ="D:/MyCode/<你的项目>"

# ═══ 1. 建 .hermes 目录 ═══
mkdir -p "$PROJ/.hermes"

# ═══ 2. 复制单文件（制度层去下划线重命名） ═══
cp "$SRC/Hermes_制度层.md" "$PROJ/.hermes/Hermes制度层.md"
cp "$SRC/通用角色库说明.md" "$PROJ/.hermes/"
cp "$SRC/CHANGELOG.md" "$PROJ/.hermes/"
cp "$SRC/USAGE.md" "$PROJ/.hermes/"

# ═══ 3. 复制目录 ═══
cp -r "$SRC/Hermes模板库" "$PROJ/.hermes/"
cp -r "$SRC/skills" "$PROJ/.hermes/"
cp -r "$SRC/config" "$PROJ/.hermes/"
cp -r "$SRC/scripts" "$PROJ/.hermes/"
cp -r "$SRC/通用角色库" "$PROJ/.hermes/"

# ═══ 4. S5 进度跟踪 cron（唯一新增 S5 路径 = 板级 hermes-progress-<板>；本步不手工建任何 cron）═══
# S5 进度监控不建并行/全局巡检 cron——旧文档的无 --board 全局 kanban-board-watchdog 注册方式废弃：
# 不带 --board 会回落全局当前板，且没有进度快照，不能作为 S5 路径。唯一新增 S5 路径是
# bootstrap 挂的板级进度 cron hermes-progress-<板>：scripts/bootstrap-machine.sh --apply --with-cron
# 在进度模型可用时自动创建（模型 gate 见 §四之一，接线步骤见 §八 第 4/5 步；每 15 分钟，
# 只读监控 + 报告/评论，--monitor-script progress-<板>.sh 按板钉死，prompt 内含板名并要求
# 每条看板命令显式 --board，口径即 S5 四项规定动作，详见 §四之一）。
# 进度 cron 不挂 --skill kanban-executor——该技能仍完整保留给 S4 建卡派发与看板处置场景，
# 勿从其他任何地方移除 kanban-executor。
# 既有遗留全局 watchdog（脚本副本与既有 cron）保持原样不动、不随新部署复制；
# 已部署环境的既有进度 cron 亦不随本文档自动变化，如需按新口径刷新其 prompt，
# 属变更操作，须另行获得授权后执行。
# kanban-watchdog.py 全局脚本副本仍需就位（遗留 watchdog 与验收 V10 用；bootstrap --apply 动作 3 亦自动拷贝）：
cp "$SRC/scripts/kanban-watchdog.py" "$LOCALAPPDATA/hermes/scripts/"   # Windows（cron 要求脚本在 HERMES_HOME/scripts 下）
# Linux/macOS: cp "$SRC/scripts/kanban-watchdog.py" ~/.hermes/scripts/

# ═══ 5. 建看板 ═══
# <slug> 必须与该项目 config/wf.env 的 WF_BOARD 完全一致——不一致的后果：
# 哨兵每轮 total_ready=0，日志看着正常但永远不派单
hermes kanban boards create <slug>

# ═══ 6. 拷全局技能副本 + 哨兵接线 ═══
# kanban-executor 的全局副本必须单独拷进 HERMES_HOME（只拷项目 .hermes/ 不生效——
# cron --skill 解析的是全局技能目录）：
mkdir -p "$LOCALAPPDATA/hermes/skills/devops/"
cp -r "$SRC/skills/kanban-executor" "$LOCALAPPDATA/hermes/skills/devops/kanban-executor"
# Linux/macOS: mkdir -p ~/.hermes/skills/devops/ && cp -r "$SRC/skills/kanban-executor" ~/.hermes/skills/devops/
# 哨兵 cron（包装壳 + 心跳 touch 由 scripts/bootstrap-machine.sh --with-cron 自动生成，见下）：
#   hermes cron create "every 5m" --no-agent --name sentinel-<板> --script sentinel-<板>.sh --deliver local

# ═══ 7. 重启 Hermes 进程 ═══
# 桌面端/网关/CLI 重启
```

### 四之一、Hermes 进度与审核模型配置（P20）

在项目 `.hermes/config/wf.env` 分别配置，互不影响：

```dotenv
WF_HERMES_PROGRESS_MODEL=
WF_HERMES_PROGRESS_PROVIDER=
WF_HERMES_REVIEW_MODEL=
WF_HERMES_REVIEW_PROVIDER=
WF_HERMES_DESIGN_MODEL=
WF_HERMES_DESIGN_PROVIDER=
WF_HERMES_DESIGN_BASE_URL=
```

每项三选一：显式 `模型 + provider`、`inherit-main`（明确继承主会话）、`disabled`（明确停用）。留空表示未配置，**不是继承**。

部署器行为：

- 交互 TTY：资产部署完成后逐项询问，写入用户明确选择。
- 非交互：打印 `MODEL_CONFIG_REQUIRED role=progress|review`，不阻塞静态资产部署，也绝不自动继承。
- `--apply --with-cron` 且进度模型可用时，创建 `hermes-progress-<板>`（每 15 分钟，只读监控 + 报告/评论 prompt，板级钉死 <板>、prompt 要求每条看板命令显式 --board，口径即 S5 四项规定动作：看板状态核对、DEV 门与 QA 门分列（DEV done ≠ QA pass）、阻塞写明 owner 与升级路径、结论附可复跑证据；不挂 kanban-executor 技能）——唯一新增 S5 cron 路径，§四 第 4 步与 §八 第 5 步不再手工建 cron，也无并行/全局巡检 cron；显式模型传 `--model/--provider`。
- 若部署后才选择进度模型，重新执行一次 `bootstrap-machine.sh --project <项目根> --board <板> --apply --with-cron` 以创建进度 cron。
- 审核不常驻：由 Hermes 审核上下文执行 `<项目根>/.hermes/scripts/hermes_roles.py review --prompt-file <QA任务书> --workdir <项目根>`；从套件源目录启动时须设 `WF_ENV_FILE=<项目根>/.hermes/config/wf.env`。模型未配置/停用会拒绝启动。
- **hm-design 草稿（S3，可选）**：`WF_HERMES_DESIGN_MODEL / PROVIDER / BASE_URL` 三键成组显式配置，不支持 `inherit-main`，`disabled` 为显式关闭。项目启用后经项目自己的 `hermes_roles.py design --stage hld|dd|short --prompt-file <有界证据> --workdir <项目根> --draft-name <名>.md` 调用。A 的 DD 加 `--approved-hld <已批准 HLD> --approved-hld-sha256 <精确摘要>`；B 的短设计加 `--approved-prd <用户已确认 PRD> --approved-prd-sha256 <精确摘要>`。摘要不符在出网前拒绝；SHA256 只绑定字节，批准由主会话留痕。草稿只落 `.hermes/design-drafts/`，不自动发布。
- **hm-design-review 独立评审（S2/S3）**：`WF_HERMES_DESIGN_REVIEW_MODEL / PROVIDER / BASE_URL` 三键成组显式配置，不支持 `inherit-main`，`disabled` 为显式关闭。须与起草模型不同源；配置的 `hm-design` 与评审 `provider+model` 相同则启动前拒绝。调用 `hermes_roles.py design-review --stage prd|hld|short --prompt-file <有界证据> --workdir <项目根> --doc <被审文档> --review-name <名>`；`hld` 必加 `--prd <关联 PRD>`，`short` 必加 `--prd-file <已确认 PRD>`。A 未配置时保留人工闸门；B 在拆卡前必须完成独立评审。自动批准、返修与停止条件见制度层 §6.8。
- **设计与评审共用配置边界**：两者缺省只读项目的 `.hermes/config/wf.env`；从套件源目录调用须显式将 `WF_ENV_FILE` 指向该项目内的文件，真实路径解析出项目外（含符号链接）一律拒绝。配置不全拒绝出网，调用失败报 rc=2 和 JSON 错误码，不静默回退。密钥只走 `WF_HERMES_DESIGN_API_KEY` / `WF_HERMES_DESIGN_REVIEW_API_KEY` 环境变量或对应 `WF_HERMES_DESIGN_KEY_FILE` / `WF_HERMES_DESIGN_REVIEW_KEY_FILE` 指定的 Git 忽略本地文件（相对项目根解析），不进 wf.env、任务卡、Git、命令行或日志。存量部署不自动启用。
- 不修改主会话或 Claude Code 模型配置；API Key 不进入 wf.env、任务卡或 Git。

## 四、接线入口：项目根 AGENTS.md 的标记段（原 §7）

- 项目**已有** `AGENTS.md` → 用 `<!-- BEGIN hermes-workflow-kit -->` / `<!-- END hermes-workflow-kit -->` 标记段整段替换，不动段外原文。
- 项目**无** `AGENTS.md` → 新建，内容即下方标记段。

标记段文本（权威源：Hermes home 目录下的 workflow-kit-deploy 技能脚本 `agents_block()` 输出；kit 仓内不含该脚本，改口径时两处同步）：

```
<!-- BEGIN hermes-workflow-kit（由 workflow-kit-deploy 维护，勿手改本段） -->
## Hermes 开发工作流（按需启用）

本项目配套了结构化交付工作流（七阶段：澄清 → PRD → 设计（HLD/DD 或短设计）→ 拆卡派发 → 跟踪 → 验证 → 归档），资产在 `.hermes/`：

- **制度层**：`.hermes/Hermes制度层.md`（七阶段准入准出、任务拆解派发、进度跟踪、协商触发、编码委派规范、Agent 十条军规）
- **模板库**：`.hermes/Hermes模板库/`（00 索引 / 01 PRD / 02 HLD / 03 DD / 04 任务卡 / 05 会议纪要 / 06 进度报告 / 07 交付验证报告 / 08 看板卡片 / 09 移交 / 10 版本记录 / 14 短设计 + 编码规范_跨语言）
- **通用角色库**：`.hermes/通用角色库/`（10 个在用 + 6 个已废弃 `deprecated/`，agent-bridge 动态扫描的事实源）
- **技能与脚本**：`.hermes/skills/`、`.hermes/scripts/`（agent-bridge.sh / pipeline.py / cross-language.sh / design_runner.py / design_review_runner.py）

**取用路由**：以 `.hermes/Hermes制度层.md` §〇「资产路由表」为准——产文档前先读对应模板全文，按章节填写，定稿删除 `【】` 占位符与 `> 💡` 指引。

**设计路线**：每份 PRD 必须由用户明确选 **A（独立 HLD → 独立 DD）** 或 **B（一份合并短设计）**；未确认路线不得进入 S3、建卡或派单。

**适用判定**：查询、单点修复、改配置等快任务直接执行，不走流程；单模块功能裁剪走（澄清 → 任务卡 → 执行 → 验证）；仅多任务交付、需求有歧义或需合规追溯时才启用完整七阶段。用户说"走全流程"时强制启用，说"直接改"时强制跳过。

**脚本调用（项目内定位）**：跑 kit 脚本时先 `cd .hermes`，并显式给环境变量，例如
`CLAUDE_AGENTS_DIR="$PWD/通用角色库" bash scripts/agent-bridge.sh roles`、
`HERMES_PROJECTS_YAML="$PWD/config/projects.yaml" python scripts/pipeline.py --project <名> --task "..." --dry-run`。

**项目红线优先**：本文件其他章节的技术事实与本节工作流冲突时，技术事实优先。
<!-- END hermes-workflow-kit -->
```
## 五、忽略 .hermes/（个人工具不进项目 git）

`.hermes/` 是个人工具，不进项目 git 版本库。若 `PROJ/.git` 存在：

```bash
grep -q '^/.hermes/' "$PROJ/.gitignore" 2>/dev/null || echo '/.hermes/' >> "$PROJ/.gitignore"
```

（`.gitignore` 不存在时上述命令会自动新建。）

## 六、文件总览（部署后）

```
PROJ/
├── AGENTS.md                    ← 项目技术地图 + §7 工作流入口
└── .hermes/
    ├── Hermes制度层.md          ← 制度层（人格内核 + 七阶段流程 + 委派规范 + 军规）
    ├── Hermes模板库/            ← 01-10 文档模板 + 编码规范_跨语言.md
    ├── skills/                  ← project-workflow / kanban-executor / codegraph-review / agent-bridge / autonomous-delivery / cross-language
    ├── config/                  ← projects.yaml / languages.yaml / stale-patterns.txt
    ├── scripts/                 ← agent-bridge.sh / pipeline.py / check-references.py 等
    ├── 通用角色库/              ← 10 个在用角色 + deprecated 历史角色
    ├── 通用角色库说明.md
    ├── CHANGELOG.md
    └── USAGE.md
```

## 七、更新（已有部署时）

套件更新后执行"更新工作流"（Hermes 技能 `hermes-workflow-update`），或手动：

1. 拉最新套件：`git -C "$SRC" pull --ff-only`
2. 目录级镜像（清空重建，源删了目标也删）：`Hermes模板库/` `skills/` `config/` `scripts/` `通用角色库/` 五个目录 `rm -rf` 后重新 `cp -r`
3. 单文件覆盖：`Hermes_制度层.md`（去下划线）、`通用角色库说明.md`、`CHANGELOG.md`、`USAGE.md`
4. 项目 `.hermes/` 根下项目独有文件（任务卡、追踪矩阵等）保留，不误删。

## 八、换机检查单（新机器从零到哨兵跑通）

按顺序 7 步，每步一条可粘贴命令 + 期望输出。前 4 步交给 `scripts/bootstrap-machine.sh`
（第 4 步 `--with-cron` 顺带挂板级进度 cron `hermes-progress-<板>`，进度模型可用时，见 §四之一），
第 5 步只确认该 cron 已挂、不手工建任何巡检/进度 cron（S5 无并行/全局 cron）；
第 7 步起由 `scripts/verify-deploy.sh`
统一验收（原第 6/7 步的手动哨兵/watchdog 核对已并入验收项 V9/V10）。

```bash
# ── 1. 拉代码 + 回归防线 ──
git clone git@github.com:angellcq/hermes-workflow-kit.git && cd hermes-workflow-kit
bash tests/run_tests.sh
# 期望：═══ 结果：≥25 通过 / 0 失败 ═══（失败逐条按提示修，别带病往下走）

# ── 2. bootstrap 探测模式（只看不改）──
bash scripts/bootstrap-machine.sh --project <项目根> --board <板>
# 期望：末尾 ══ bootstrap 完成：OK=x WARN=y FAIL=0 ══；FAIL 逐条按提示修

# ── 3. 落地（生成 wf.env、装 10 个角色、拷全局件、建看板）──
bash scripts/bootstrap-machine.sh --project <项目根> --board <板> --apply

# ── 4. 哨兵接线（生成 $HERMES_HOME/scripts/sentinel-<板>.sh 包装壳 + 建哨兵 cron）──
bash scripts/bootstrap-machine.sh --project <项目根> --board <板> --apply --with-cron

# ── 5. 确认 S5 进度 cron（唯一新增 S5 路径 = 第 4 步 --with-cron 自动挂的板级 hermes-progress-<板>；不手工建巡检 cron）──
hermes cron list | grep "hermes-progress-<板>"
# 期望：输出含 hermes-progress-<板>（每 15 分钟，板级钉死 --board、有进度快照）。
# 没有 → 按 §四之一 显式配置 WF_HERMES_PROGRESS_MODEL（inherit-main / disabled / 模型名+provider）
# 后重跑第 4 步即可自动补建；不手工建全局巡检 cron、不建并行/全局 cron
# （旧的无 --board 全局 kanban-board-watchdog 注册方式废弃：回落全局当前板、无进度快照）。
# 既有遗留全局 watchdog 保持原样不动；既有进度 cron prompt 刷新属变更操作，须另行获得授权后执行。

# ── 6. 手动跑一轮哨兵，验证派单链路 ──
python "$HERMES_HOME/scripts/sentinel-<板>.sh"
# 期望：项目 logs/tick.log 出现 rc=0 dispatched=0 skipped=0 total_ready=N

# ── 7. 统一验收：V1..V10 一条命令跑完（v5.0-P9 起）──
bash scripts/verify-deploy.sh --project <项目根> --board <板>
# 期望：═══ 验收：N 通过 / 0 失败 ══（有 FAIL 退 1，每条 FAIL 带可粘贴修法）
# 首台机器可加 --smoke：追加 V11 冒烟（建一次性临时板 verify-smoke-<pid> → 建卡 →
# 哨兵 --dry-run 计划 → 断言选中 → 归档清理）
# --smoke 只跑哨兵 --dry-run 计划，不真派单、不烧 token
# fixture/无 cron 环境可加 --skip-watchdog：跳过 V10（哨兵跑不了时 watchdog 必报死信，SKIP 掉）
```

随时复查接线：`bash scripts/bootstrap-machine.sh --check`。

### 脚本不过时怎么手工查

verify-deploy.sh 逐项 FAIL 时，第 7 步各项对应的手工命令对照表：

| 验收项 | 手工命令 | 期望 |
|--------|---------|------|
| V1 仓库自检 | `bash tests/run_tests.sh` | `═══ 结果：N 通过 / 0 失败 ═══` |
| V2 接线自检 | `bash scripts/bootstrap-machine.sh --project <项目根> --board <板>` | `检查结果：OK=x WARN=y FAIL=0` |
| V3 角色已装 | `ls ~/.claude/agents/cc-*.md \| wc -l` | `10`（与通用角色库顶层一致） |
| V4 全局件一致 | `md5sum "$HERMES_HOME/scripts/kanban-watchdog.py" scripts/kanban-watchdog.py`<br>`grep '^version:' "$HERMES_HOME/skills/devops/kanban-executor/SKILL.md" skills/kanban-executor/SKILL.md` | md5 相同；version 相同 |
| V5 项目资产齐 | `ls <项目根>/.hermes/` | 五目录 + `Hermes制度层.md` + `USAGE.md`；`通用角色库/*.md`=10、`deprecated/*.md`=6 |
| V6 板名一致 | `grep '^WF_BOARD=' <项目根>/.hermes/config/wf.env` | 与 `--board` 相同 |
| V7 看板存在 | `hermes kanban boards` | 输出含 `<板>` |
| V8 哨兵 cron 存在 | `hermes cron list` | 输出含 `sentinel-<板>` |
| V9 哨兵真能跑 | `bash "$HERMES_HOME/scripts/sentinel-<板>.sh"` 后 `tail -1 <项目根>/.hermes/logs/tick.log` | 末行含 `rc=0` |
| V10 无死亡误报 | `python "$HERMES_HOME/scripts/kanban-watchdog.py" --board <板>` | 无 `SENTINEL_DEAD` |
| V11 冒烟（`--smoke`） | `hermes kanban boards create verify-smoke-manual` → 建 `[SMOKE]` 卡 → `python <项目>/.hermes/scripts/card-sentinel.py --board verify-smoke-manual --dry-run` | 输出含 `WOULD_DISPATCH <卡ID>`；验完归档卡 + `hermes kanban boards rm verify-smoke-manual --delete`。**禁止改跑真 tick**（会拉起 claude lane） |
