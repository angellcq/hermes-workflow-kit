# 使用模式（USAGE）

> 三种启动姿势 + 注意事项。完整规则见 `AGENTS.md`。

## 一、三种使用模式（择一启动）

| 模式 | 适用场景 | 触发词 | 工作流 |
|------|---------|--------|--------|
| **轻量模式**（Tier 0/1） | 查询、单点修复、单模块小需求 | "直接改"、"快修一下" | 不走流程，直接执行 |
| **严谨模式**（Tier 2 流程） | 多模块/多任务/需求模糊 | "走全流程"、"按流程交付" | 七阶段状态机（project-workflow） |
| **自动模式**（Tier 2 自动） | 需求清晰、可全自动跑通 | "用 pipeline 自动跑"、"端到端交付" | autonomous-delivery 技能 |

## 二、严谨模式典型流程（Tier 2）

```
用户给模糊需求
   ↓
[project-workflow]
S1 澄清 → S2 PRD（读模板 01，建追踪矩阵）
   ↓
S3 HLD/DD（读模板 02/03，设计条目回溯 US 编号）
   ↓
S4 拆任务（读模板 04，单卡 ≤4h，files_scope 不重叠）
   ↓
[kanban-executor 建卡派发]
   ↓
[codegraph-review 编码前波及面评估（可选但推荐）]
   ↓
S5 跟踪（hm-progress 四项规定动作：看板核对只 read/report/comment、门聚合 DEV done ≠ QA pass、阻塞归属与升级、证据留痕）
   ↓
[agent-bridge 后台并行编码（可选）]
   ↓
S6 验证（独立测试/diff，精确 revision，检出干净才判；通过经 complete --metadata wf_qa_v1 落库）
   ↓
S7 归档交付（获授权后本地快进合入 → 验证 → 清理本批临时分支/worktree → 看板归档；不自动推送）
```

## 三、自动模式典型流程（autonomous-delivery）

```bash
# 单条命令端到端跑通 6 阶段
python .hermes/scripts/pipeline.py \
  --project my-app \
  --task "实现用户登录接口" \
  --lang python
```

流水线内部：需求分析 → 代码开发（Claude Code）→ 接口测试（curl）→ 页面联调（Playwright，可选）→ 缺陷修复 → 交付归档

每阶段最多 2 次重试，间隔 5s；失败自动升级。
报告输出：`~/.workbuddy/pipeline-reports/01-requirement.json` ~ `06-deliver.json`

## 四、跨语言开发工作流

启动 Tier 2 任务时，先读 `cross-language` 技能确定目标语言特性：

- **强类型编译型**（Java/Go/Rust/Kotlin/C++）→ 严格类型 + 编译期检查
- **动态解释型**（Python/JS/Ruby）→ 类型注解 + 测试覆盖 ≥80%
- **脚本型**（Bash/PowerShell）→ 安全第一（参数校验/路径白名单）
- **混合栈**（前端 + 后端）→ 双技能加载

详见 `Hermes模板库/编码规范_跨语言.md` 与 `skills/cross-language/SKILL.md`。

## 五、编码委派（融合版）

**四种姿势，按任务选型**（v5.0 起哨兵派单为默认，另三种降级为手动调试）：

| 姿势 | 适用 | 命令 |
|------|------|------|
| **哨兵派单**（默认） | 卡进了看板就该自动跑 | `python sentinel_tick.py`（cron 5 分钟） |
| **Print 模式**（手动调试） | 试 prompt、复现派单故障 | `claude -p "读 TASK.md 并执行" --agent cc-backend-developer --max-turns 10` |
| **agent-bridge 后台并行** | 多任务不共写文件 | `bash agent-bridge.sh claude backend-developer "..."` |
| **pipeline 自动跑** | 端到端交付 | `python pipeline.py --project X --task "..."` |

> 角色只有 `--agent` 才真加载（写进 TASK.md 里不算）；`cc-<角色>` 由
> `scripts/install-claude-agents.sh` 装到 `~/.claude/agents/`。

**委派纪律**：详见 `AGENTS.md §六.5` 与 `§六.7`。本文件不重复通用规则——核心：

1. 任务内容必须落盘到 `TASK.md`，启动指令 ≤4KB（"读 TASK.md 并执行"）
2. 禁止：`$(cat 全文件)` / `--system` flag / `>4KB` 内联长指令
3. 委派后必须验证：`git status --short` + `git diff --stat HEAD`
4. **零产出 → 立即 STOP → 记录阻塞并升级用户**（不是换模型或 Hermes 手动改码能解决）
5. Hermes 主会话只做 S1～S4；独立 cron 跟踪进度；独立 Hermes 子进程审核归档；全部代码只由 Claude Code 编写

## 六、哨兵模式（v5.0 起的默认交付姿势）

装一次、配一次、之后只管建卡。

```bash
# 1) 装（幂等，先看动作再落盘）
bash scripts/install-claude-agents.sh --dry-run
bash scripts/install-claude-agents.sh          # 装 10 个 cc-* 到 ~/.claude/agents/（数量=通用角色库顶层角色数）
cp config/wf.env.example config/wf.env         # 2) 配：板名 / 仓库路径 / 并发 / 冷却熔断
# 3) 挂 tick（每 5 分钟扫一次板；schedule 是位置参数，--script 只认 $HERMES_HOME/scripts/ 下的文件名）
hermes cron create "every 5m" --no-agent --name sentinel-<板> --script sentinel-<板>.sh --deliver local
# 包装壳 sentinel-<板>.sh 必须放 $HERMES_HOME/scripts/ 下（cron 不认别的路径）；
# 且 tick 成功后要 touch $HERMES_HOME/logs/sentinel_state.json 作全局心跳，
# 否则全局 watchdog 每轮误报 SENTINEL_DEAD。
# 以上两件由 scripts/bootstrap-machine.sh --apply --with-cron 自动生成，无需手写。
# 4) 建卡就完事（assignee 必须是 cc- 前缀，否则哨兵不碰）
hermes kanban --board <板> create "<标题>" --assignee cc-backend-developer --workspace dir:<worktree>
```

看三处就知道它有没有在干活：

| 看哪里 | 正常长什么样 | 异常怎么判 |
|---|---|---|
| `logs/tick.log` | 每轮一行 `时间 rc=0 dispatched=N skipped=M total_ready=K`；**时间戳断层**就是主机休眠/调度器没 tick | 断层 > 2×`WF_POLL_SECONDS` 查 cron |
| `logs/sentinel_state.json` | `updated_at` 一直在更新；`cooldown`/`fails` 随派单变化 | mtime 超 900 秒 → watchdog 报 `SENTINEL_DEAD` |
| watchdog 输出 | 只有 `BOARD ...` 与 `DONE_UNVERIFIED`（待验收） | 出现 `ASSIGNEE_DRIFT` = 有卡会被网关抢单；`SENTINEL_DEAD` = 哨兵僵死 |

**哨兵只派不验收**：卡被派出去后 `dispatch-lane.sh` 会 claim→跑 Claude lane→三态产出校验→complete/block；最终 QA/CLS 由独立 Hermes 审核子进程执行，QA 通过以 `complete --metadata '{"wf_qa_v1":{"verdict":"pass","dev_task_id":...,"commit":...,"evidence":...}}'` 落库（DEV done ≠ QA pass），退回/证据缺失只评论不 complete。S7 由 `hm-delivery` 按模板 13 先完成本地合入、验证和清理，再归档本批卡片。进度 cron 与 watchdog 只做 S5 四项规定动作（看板核对仅 read/report/comment、门聚合、阻塞归属与升级、证据留痕）；派单链路不变，不认领过期 QA 卡、不自动 block。熔断（连续 3 次失败）会把卡 block 成
`needs_input`，等人工介入。

### 部署后验收：一条命令

部署/换机装完后，别逐条手工核对，直接：

```bash
bash scripts/verify-deploy.sh --project <项目根> --board <板>
```

V1..V10 逐项验收（仓库自检 / bootstrap 接线 / 10 个 cc- 角色 / 全局件 md5 / 项目资产 /
板名一致 / 看板 / cron / 哨兵真跑 rc=0 / watchdog 无 `SENTINEL_DEAD`），末尾
`═══ 验收：N 通过 / M 失败 ══`，每条 FAIL 带可粘贴修法；首台机器可加 `--smoke` 做
端到端冒烟（建一次性临时板 `verify-smoke-<pid>` → 建卡 → 哨兵 `--dry-run` 计划 → 自动清理，
不真派单）；fixture/无 cron 环境可加 `--skip-watchdog` 跳过 V10（SKIP 不算失败）。各项的
手工对照命令见 `DEPLOY.md` §八。

## 七、注意事项

- **Claude Code 默认模型与 `unrecognized_model`**：派发遵守制度层 §6.7，不指定模型。用同一项目目录、同一终端环境先做无工具探针：`claude -p 'Reply with exactly CC_DEFAULT_OK. Do not use tools.' --tools '' --strict-mcp-config --no-session-persistence --max-turns 1 --output-format json`。Claude Code 2.1.337 实测：没有模型参数，也没有 `--agent`，仍打印 `[claude-code:unrecognized_model]`（`query_source=sdk`），但退出码为 0、JSON 为 `is_error:false` 且返回 `CC_DEFAULT_OK`。因此这行单独出现不能判定模型不可用或任务失败；正式派发仍看退出码、结果和实际产出。若探针也失败，由用户在 Claude Code 或 CC Switch 里核对默认模型与供应商的兼容性；不要由派单器改模型名或去掉后缀。若探针成功而实际任务失败，记录实际退出码、权限拒绝或缺少产出的情况，检查派单参数是否额外覆盖模型，并按制度层 §6.7 的失败规则处理。已安装的旧 `cc-*` 角色需由操作者先用 `bash scripts/install-claude-agents.sh --dry-run` 检视更新范围，再按部署授权同步；更新源码不会更改本机已安装角色。
- **hm-design 草稿子进程（可选，默认关闭）**：S3 草稿可由独立纯文本子进程起草（`hermes_roles.py design`）；三键 `WF_HERMES_DESIGN_MODEL/PROVIDER/BASE_URL` 成组显式配置才启用（不支持 `inherit-main`），未配置/半配置失败关闭。配置源绑定项目自身：缺省读 `<项目>/.hermes/config/wf.env`，从套件源目录跑须显式 `WF_ENV_FILE` 指向项目内该文件（套件/其它项目的配置一律拒绝）。显式启用后 S3 必须经项目自身的 `hermes_roles.py design` 调用，先 HLD、主会话记录用户批准（含摘要）后才跑 DD；调用失败即停下如实上报，**不静默回退主会话自拟**，绝不自动晋升或进 S4；批准 SHA 只绑定文件字节，不构成批准证明。主会话负责 PRD 证据准备与 prompt、人类决策、HLD 批准、正式发布与 S4；子进程只落 `.hermes/design-drafts/` 草稿，无工具/无看板/不改码。
- **hm-design-review 设计评审子进程（可选，默认关闭）**：PRD→HLD、HLD→DD 两道闸门的独立评审，`hermes_roles.py design-review --stage prd|hld`；三键 `WF_HERMES_DESIGN_REVIEW_MODEL/PROVIDER/BASE_URL` 成组显式配置才启用（不支持 `inherit-main`），未配置/半配置失败关闭。必须与起草模型不同源（防自审，启动前硬校验）。verdict 代码重算（任一硬项 fail → verdict=fail），不采信模型自报。自动推进条件 = verdict=pass 且无 P0/P1 且敏感条目全空，由主会话写 approval 记录并推进，同时发摘要通知、保留撤回通道；不满足时停下等人工批准。调用失败 rc=2 + JSON 错误码，**不得静默回退自审自批**（可显式人工批准并留痕 approved_by=user）。评审记录落 `.hermes/design-reviews/`，独占创建、绝不覆盖。
- **模板铁律不变**：先读后写、按节填写、`【】` 占位符清零、`>💡` 指引定稿删除
- **协商触发**：歧义/冲突/复杂度命中即开会（L2+），L3 不可逆操作必须用户终审
- **看板状态以 `hermes kanban` 为事实源**，聊天口头进度须核实后落板
- **跨项目适用**：部署一次到全局 Hermes home，所有项目共享同一套工作流
- **角色库自适应**：每个 Agent 启动时自动加载目标语言规范（来自 cross-language 技能）
- **流水线谨慎启用**：autonomous-delivery 适合"需求清晰、环境齐备"的场景；Tier 2 复杂需求仍走人工七阶段
