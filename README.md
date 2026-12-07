# Hermes Workflow Kit

Hermes 多 Agent 开发工作流套件（**项目级部署**）：制度层（人格内核 + 七阶段流程 + 委派规范 + 军规）+ 模板库 + 通用角色库 + 技能与脚本，覆盖从需求澄清到交付验证的全链路。

**当前职责**：Hermes 主会话负责 S1～S4；独立 cron 负责进度跟踪；独立 Hermes 子进程负责审核与归档。Claude Code 承担全部前后端代码，Codex 不再参与全流程。进度/审核模型在项目部署时分别配置，可选择显式模型、明确继承主会话或停用；缺失不自动继承。S3 设计草稿可另由 `hm-design` 独立纯文本子进程产出（`scripts/design_runner.py`，三键 `WF_HERMES_DESIGN_*` 成组显式配置才启用：显式启用后 S3 必须经该子进程调用；未配置/`disabled` 维持主会话自拟设计的既有路线；半配置或调用失败（rc=2，stdout JSON 给出 error 码）必须停下如实上报，不得静默回退为主会话自拟设计；不支持 inherit-main，配置源绑定项目自身（缺省 `.hermes/config/wf.env`，显式 `WF_ENV_FILE` 不在项目内拒绝启动），只产 `.hermes/design-drafts/` 草稿，HLD 批准与正式发布仍在主会话/用户，绝不自动晋升）。**设计评审（可选）**由 `hm-design-review` 独立纯文本子进程承担（`scripts/design_review_runner.py`，三键 `WF_HERMES_DESIGN_REVIEW_*` 成组显式配置才启用；必须与起草模型不同源防自审；失败关闭、不支持 inherit-main、配置源绑定项目自身），覆盖 PRD→HLD 与 HLD→DD 两道闸门：verdict 代码重算，自动推进条件 = pass + 无 P0/P1 + 敏感项全空，由主会话写 approval 记录并推进，同时发摘要通知、保留撤回通道；不满足时停下等人工批准。

## 架构总览（项目级部署）

```
<项目根>/
├── AGENTS.md                    ← 项目技术地图 + §7 工作流入口（引用 .hermes/）
└── .hermes/
    ├── Hermes制度层.md          ← 制度层：人格内核 + 七阶段流程 + 委派规范 + 军规
    ├── Hermes模板库/            ← 01-10 文档模板 + 编码规范_跨语言.md
    ├── skills/                  ← project-workflow / kanban-executor / codegraph-review / agent-bridge / autonomous-delivery / cross-language
    ├── config/                  ← projects.yaml / languages.yaml / stale-patterns.txt
    ├── scripts/                 ← agent-bridge.sh / pipeline.py / check-references.py 等
    ├── 通用角色库/              ← 10 个在用 + deprecated 历史角色
    ├── 通用角色库说明.md
    └── CHANGELOG.md / USAGE.md
```

> 所有工作流资产部署进项目 `.hermes/`，加载项目后生效；套件自身元文档（README/DEPLOY/LICENSE/tests）不进项目。

## 项目级部署映射（套件 → 项目）

| 套件内容 | 项目位置 | 加载方式 |
|----------|----------|----------|
| `Hermes_制度层.md` | `.hermes/Hermes制度层.md`（去下划线） | 项目根 AGENTS.md §7 入口引用（自动注入） |
| `Hermes模板库/` | `.hermes/Hermes模板库/` | 按需引用 |
| `skills/` | `.hermes/skills/` | 自动注册（Hermes 项目级技能目录） |
| `config/` | `.hermes/config/` | 按需加载 |
| `scripts/` | `.hermes/scripts/` | 按需调用 |
| `通用角色库/` + `通用角色库说明.md` | `.hermes/通用角色库/` + `.hermes/通用角色库说明.md` | 委派引用 |
| `CHANGELOG.md` / `USAGE.md` | `.hermes/` | 存档 / 引用 |

> 与 GitHub 不一致的两点：① `Hermes_制度层.md` 部署时去掉下划线（项目已用 `Hermes制度层.md` 命名，AGENTS.md §7 引用无下划线版）；② 套件自身元文档（README/DEPLOY/LICENSE/tests/.git*）不部署进项目。

## 快速开始

```bash
# 1. 部署套件到项目 .hermes/（映射见上表）
#    详见 DEPLOY.md

# 2. 验证
bash .hermes/scripts/agent-bridge.sh roles   # 列出角色（动态扫描）

# 3. 使用（三种模式：轻量 / 严谨 / 自动）
#    详见 USAGE.md

# 4. 运行测试集（脚本语法 / 角色加载 / pipeline 冒烟 / 引用完整性）
bash tests/run_tests.sh
```

## 目录说明

| 路径 | 内容 | 事实源职责 |
|------|------|-----------|
| `Hermes_制度层.md` | 制度层：人格内核（价值观/沟通纪律/边界红线/铁律）+ 七阶段流程 + 委派规范 + 军规 | 人格内核、流程与协议唯一源 |
| `Hermes模板库/` | 01-10 文档模板 + 编码规范_跨语言.md | 编码规范唯一源 |
| `通用角色库/` + `通用角色库说明.md` | 16 角色定义与清单 | **角色清单唯一源**（agent-bridge.sh 动态扫描自动同步） |
| `skills/` | project-workflow / kanban-executor / codegraph-review / agent-bridge / autonomous-delivery / cross-language / hermes-workflow-deploy / hermes-workflow-update | 技能入口 |
| `skills/hermes-workflow-deploy/` | 换机/新项目部署 runbook（bootstrap 探测 → 六步部署 → 验收四件套 → 回滚） | 部署技能入口 |
| `skills/hermes-workflow-update/` | 已部署项目的日常更新（镜像同步 + 显式清理陈旧文件 + 更新后接线自检） | 更新技能入口 |
| `skills/kanban-executor/references/kanban机制说明书.md` | Hermes 看板底层机制（9 态状态机、dispatcher、锁/TTL、熔断回收、排障 SQL）+ 本机源码核实勘误 | **看板机制唯一事实源** |
| `scripts/` | agent-bridge.sh / dispatch-lane.sh / card-sentinel.py / sentinel_tick.py / card_check.py / wf_common.py / pipeline.py / check-references.py / design_runner.py 等 | 可执行工具 |
| `scripts/design_runner.py` | hm-design 设计草稿子进程（经 `hermes_roles.py design` 调用）：OpenAI 兼容纯文本单次非流式请求（请求体只有 model/messages，零工具字段），拒绝 tool_calls/function_call/非 stop 响应/空内容，DD 强制批准 HLD+精确 SHA256 闸门（SHA 只绑定文件字节，不构成用户批准证明），草稿独占创建到 `.hermes/design-drafts/`（绝不覆盖、拒 symlink/reparse 逃逸）；三键显式启用：启用后 S3 必须经本子进程调用，未配置/`disabled` 维持主会话自拟设计不变，失败关闭（半配置或调用失败即 JSON 报错停止，不得静默回退主会话自拟），配置源绑定项目自身（缺省 `<workdir>/.hermes/config/wf.env` 与显式 `WF_ENV_FILE` 都必须在 workdir 内——realpath 解析出项目外一律拒绝启动），批准与正式发布归主会话/用户，密钥绝不落日志/命令行 | S3 草稿唯一出网点 |
| `scripts/design_review_runner.py` | hm-design-review 设计评审子进程（经 `hermes_roles.py design-review` 调用）：纯文本单次非流式、零工具，checklist 恰好覆盖硬项（prd 4 条 / hld 5 条），verdict 代码重算（任一硬项 fail → verdict=fail，不采信模型自报），防自审（与起草模型同 provider+model 即拒），评审记录独占落盘 `.hermes/design-reviews/`（O_EXCL + TOCTOU 复查）；三键显式启用，不支持 inherit-main，配置源绑定项目自身，失败关闭不静默回退 | S2/S3 两道闸门唯一出网点 |
| `scripts/card-sentinel.py` | 哨兵本体：定时扫板，把 `cc-` 前缀 ready 卡交给 `dispatch-lane.sh` 派发（promote/reclaim/并发熔断都在这） | cc- 卡唯一派单者 |
| `scripts/dispatch-lane.sh` | 派单器：claim→执行→收尾全链路，六道守卫 + 三态产出校验；按 assignee 真加载 `cc-*` 角色（`~/.claude/agents/<name>.md` 存在才传 `--agent`）+ 缺省 `--permission-mode acceptEdits`（`WF_CLAUDE_AGENT_ENABLE`/`WF_CLAUDE_AGENTS_DIR`/`WF_CLAUDE_PERMISSION_MODE` 可配） | lane 派单唯一入口 |
| `scripts/sentinel_tick.py` | 哨兵 tick 入口：跑一轮哨兵扫描并 touch `logs/sentinel_state.json`（watchdog 按其 mtime 判哨兵僵死） | 哨兵心跳落盘 |
| `scripts/install-claude-agents.sh` | 把 `通用角色库/*.md` 装成 CC subagent 到 `~/.claude/agents/cc-*.md`（幂等、`--dry-run`/`--dir`/`--prefix`/`--only`，改写 frontmatter `name` 使其与文件名一致） | 角色原生加载（`claude -p --agent`，派单器按存在性自动接线） |
| `scripts/bootstrap-machine.sh` | 探测本机（python/hermes CLI/agents 目录/cron 接线）并幂等落地 wf.env、10 个角色（数量取 `通用角色库/` 顶层 .md 数，不写死）、全局件、看板、哨兵 cron；默认只探测（`--apply` 才落盘，`--with-cron` 才建 cron，`--check` 全局自检） | 换机一键部署 |
| `scripts/verify-deploy.sh` | 部署后能力验收：V1..V10 逐项核对（仓库自检/接线/角色/全局件/资产/板名/看板/cron/哨兵/watchdog，`--smoke` 追加端到端冒烟），FAIL 全带可粘贴修法 | 部署验收唯一入口 |
| `config/` | projects.yaml / languages.yaml / stale-patterns.txt / wf.env.example | **项目注册表与语言清单唯一源**（wf.env.example=派单器配置样例） |
| `tests/` | 最小测试集（run_tests.sh + test_pipeline.py） | 回归防线 |
| `DEPLOY.md` | 部署 SOP | — |
| `USAGE.md` | 三种使用模式 | — |
| `CHANGELOG.md` | 版本变更账本 | 版本记录唯一源 |

## 关键约定（单一事实源）

| 信息 | 唯一源 | 其他位置 |
|------|--------|---------|
| 人格内核 / 行为准则 | `Hermes_制度层.md` §九 | 原 `Hermes_主人格.md` 已合并进制度层 |
| 委派规范 / 失败兜底 | `Hermes_制度层.md` §六 | SKILL.md 引用 |
| 角色清单 | `通用角色库说明.md` §二 + 角色 .md | agent-bridge.sh 运行时扫描 |
| 编码规范（跨语言） | `Hermes模板库/编码规范_跨语言.md` | 角色文件引用 |
| 项目注册表 | `config/projects.yaml` | pipeline.py 运行时加载 |
| 语言清单 | `config/languages.yaml` | cross-language.sh 运行时加载 |
| 版本记录 | `CHANGELOG.md` | 各文件不再附版本小表 |
| 看板底层机制 | `skills/kanban-executor/references/kanban机制说明书.md` | executor/模板 08 引用 |

### 哨兵部署（cron 推荐，示例，勿照抄后忘改 `<repo>`）

```bash
hermes cron create "every 5m" --no-agent --name sentinel-<板> --script sentinel-<板>.sh --deliver local
```

（schedule 是位置参数；`--script` 只认 `$HERMES_HOME/scripts/` 下的文件名——包装壳与全局心跳
由 `scripts/bootstrap-machine.sh --apply --with-cron` 自动生成。）

哨兵每 5 分钟扫一次板派发 `cc-` 卡；watchdog（`scripts/kanban-watchdog.py`）按
`logs/sentinel_state.json` 的 mtime 判哨兵僵死（超 900 秒报 `SENTINEL_DEAD`）。

## 许可

见 [LICENSE](LICENSE)。
