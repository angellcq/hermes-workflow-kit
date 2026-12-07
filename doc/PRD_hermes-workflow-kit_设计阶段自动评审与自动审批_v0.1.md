# PRD:【hermes-workflow-kit 设计阶段自动评审与自动审批】

| 字段 | 内容 |
|------|------|
| 文档版本 | v0.1 草稿 |
| 需求负责人 | Hermes 主会话 |
| 优先级 | P1 高 |
| 需求来源 | 芦哥 2026-12-07：「帮我看一下，在进入 hld 阶段和 hld 写完进入 dd 阶段，能不能自动审核，审核通过之后自动审批」；随后拍板「都选 A」（D1~D4） |
| 创建日期 | 2026-12-07 |
| 最后更新 | 2026-12-07 |
| 状态 | 已确认（2026-12-07 芦哥：Q 全按建议） |

**版本历史**

| 版本 | 日期 | 修改人 | 修改说明 |
|------|------|--------|----------|
| v0.1 | 2026-12-07 | Hermes | 初稿（S1 决策 D1~D4=A 已锁定） |

## 1. 概述

在全流程工作流的 S2→S3（PRD→HLD）与 S3 内部（HLD→DD）两处阶段闸门，新增一个**独立评审子进程**（逻辑键 `hm-design-review`）：用独立于起草方的模型对 PRD/HLD 做结构化评审，输出机器可判的 verdict；评审通过且无 P0/P1、未命中敏感条目时**自动审批进入下一阶段**，同时向用户发摘要、保留撤回通道。解决目前两处闸门实际靠主会话自判 + 用户逐次点头、评审没有独立执行者的问题。本期只改 kit 源仓 + 一个试点项目，不动既有 progress/review/Claude Code 车道。

## 2. 背景与目标

### 2.1 业务背景（现状均带证据）

- 制度层规定 S3 准入 = 「PRD 评审通过」（`Hermes_制度层.md:63`），S4 准入 = 「DD 完成」（`Hermes_制度层.md:64`），但**制度与脚本中不存在设计评审的执行者**：`scripts/hermes_roles.py` 仅有 `resolve --role progress|review`、`review`（编码后 QA）、`design`（起草）三类入口（`scripts/hermes_roles.py:130-140`），没有设计评审角色。
- HLD→DD 目前唯一的机器闸门是 `design_runner.py` 的批准文件绑定：DD 必须提供 `--approved-hld` 与精确 SHA256，否则在任何网络请求之前拒绝（`scripts/design_runner.py:579-595`、`422-423`）。该 SHA **只证明文件字节完整，不证明任何人批准过**（`skills/project-workflow/SKILL.md:53` 明文）；「HLD 批准与正式发布仍在主会话/用户，绝不自动晋升」（`README.md:5`）。
- 即：现状是**主会话既起草又自查，批准靠人工**。自动评审要解决「无独立评审者」，自动审批要解决「每道闸都要用户等一次」。

### 2.2 核心目标

- 目标 1：PRD→HLD、HLD→DD 两处闸门均有**独立子进程**产出结构化 verdict（pass/fail + P0/P1 清单 + 逐条 checklist 证据），主会话不再自审自批。
- 目标 2：满足「pass 且无 P0/P1 且未命中敏感条目」时自动推进，用户只在摘要通知里做一次可撤回的知情；命中敏感条目或有 P0/P1 时 100% 停下等人工。
- 目标 3：未启用/半配置/调用失败一律失败关闭并如实上报，既有部署行为逐字节不变。

### 2.3 非目标（Out of Goals）

- 不做 DD→S4 的第三道自动闸门（D3=A，本期只两处）。
- 不改 hm-design 起草流程、`--approved-hld` SHA 校验语义、progress/review 既有车道、Claude Code 车道与派单器/哨兵。
- 不同步到 8 个已部署项目（D4=A，先 kit + 1 试点）。
- 不做 PRD/HLD 的自动修改/自动重写——评审只判不写。

## 3. 用户故事

| 编号 | 角色 | 场景 | 期望行为 | 验收标准 | 优先级 |
|------|------|------|----------|----------|--------|
| US-01 | Hermes 主会话 | PRD 完成、申请进入 S3 | 调 `hermes_roles.py design-review --stage prd`，独立子进程输出 verdict JSON | Given 一份 PRD+证据 prompt，When 调用，Then 子进程返回含 `verdict/doc_sha256/checklist/p0/p1` 的 JSON 并落盘评审记录；非 pass 时主会话不得进 S3 | P0 |
| US-02 | Hermes 主会话 | HLD 完成、申请进入 DD | 调 `design-review --stage hld`，对照 PRD 追踪矩阵审 HLD | checklist 至少覆盖：每条 US 有 HLD 条目回溯、接口冻结、复用结论（§7.4）、禁改清单；任一硬项不满足 → verdict=fail，DD 不得启动 | P0 |
| US-03 | 芦哥 | 评审通过且无 P0/P1 | 主会话自动审批并推进，发摘要通知，可撤回 | 自动推进后用户收到含文档 SHA、评审模型、结论的摘要；用户回复撤回 → 主会话停止推进、已产 DD 草稿标记作废不发布 | P0 |
| US-04 | 芦哥 | 命中敏感条目（口径/资金/权限/禁改区/生产写操作） | 自动审批降级为人工批准 | Given verdict=pass 但 sensitive_flags 非空，Then 主会话必须停下等用户明示批准，不得自动进 DD/S3 | P0 |
| US-05 | Hermes 运维 | 配置缺失/半配置/调用失败/评审模型与起草模型相同 | 失败关闭 | rc=2 + stdout JSON error 码；不出网、不产出评审记录、主会话如实上报，**不得静默回退为主会话自审自批**；用户可显式选择人工批准并留痕 | P0 |
| US-06 | 既有部署 | 项目未配置 `WF_HERMES_DESIGN_REVIEW_*` | 行为完全不变 | 既有测试零回归；未配置项目的主会话自拟+人工批准路线原样可用 | P0 |

## 4. 功能范围

### 4.1 本期包含（In Scope）

- 新增 `scripts/design_review_runner.py`（US-01/02/05）：OpenAI 兼容纯文本单次非流式请求、零工具字段、verdict JSON 严格 schema 校验、评审记录独占落盘 `.hermes/design-reviews/`（不覆盖、拒 symlink 逃逸）——全部照 `design_runner.py` 既有模式。
- `hermes_roles.py` 新增 `design-review` 子命令（US-01/02），懒加载，resolve/review/design 既有路径零改动。
- `config/wf.env.example` 新增 `WF_HERMES_DESIGN_REVIEW_MODEL/PROVIDER/BASE_URL/KEY_FILE` 说明（US-05），三键成组显式启用、不支持 inherit-main、配置源绑定项目自身。
- 启动期校验：评审 provider+model 与 `WF_HERMES_DESIGN_*` 完全相同 → 拒绝启动（防自审，US-05）。
- 制度层/SKILL/USAGE/模板 04 接线：两处闸门的「自动评审→自动审批→可撤回」流程与敏感条目清单（US-03/04）。
- 新增 pytest 用例 + 既有测试全量回归（US-06）。
- 一个试点项目的显式配置与真实 PRD/HLD 各跑一次（Q-01 定项目）。

### 4.2 本期不包含（Out of Scope）

见 §2.3；另：不做评审模型的自动选型/自动 fallback 候选链（本期单候选）。

### 4.3 依赖项

| 依赖 | 类型 | 负责人 | 状态 |
|------|------|--------|------|
| `design_runner.py` 的配置绑定/密钥/落盘安全模式 | 强依赖（复用其模式） | Hermes | 就绪（b97a6ce 已入库） |
| 试点项目本地评审模型凭据（KEY_FILE，git 忽略） | 强依赖 | 芦哥/Hermes | 未就绪（部署期配置） |
| 评审模型通道可用性（magpie 网关） | 强依赖 | Hermes | 就绪（/v1/models 200，实测于 2026-12-07） |

## 5. 非功能需求

| 编号 | 类别 | 要求（可量化指标） | 验证方法 |
|------|------|-------------------|----------|
| NFR-01 | 安全 | 密钥只走 `WF_HERMES_DESIGN_REVIEW_API_KEY` 环境变量或 KEY_FILE；wf.env/Git/日志/命令行零密钥 | grep 日志与命令行 + 密钥文件 git check-ignore 实测 |
| NFR-02 | 隔离 | 评审子进程无工具/无 shell/无看板/不改码；模型输出仅作 JSON 数据解析，schema 外字段与指令性文本一律不执行 | 单测：带注入文本的模型响应不得触发任何文件/网络副作用 |
| NFR-03 | 可回归 | 新增用例覆盖 pass/fail/P0P1/敏感降级/半配置/同模型拒绝/SHA 不符/输出已存在；既有测试零失败 | pytest 全量 |
| NFR-04 | 有界输入 | prompt 超上限即拒绝（不静默截断），上限沿用 design 既有常量 | 单测构造超限输入断言拒绝 |

## 6. 数据需求

### 6.1 涉及的数据实体（数据字典）

评审记录 `.hermes/design-reviews/<名>.review.json`（独占创建，不覆盖）：

| 实体/字段 | 类型 | 含义 | 约束 | 来源 |
|-----------|------|------|------|------|
| stage | enum | `prd` / `hld` | 必填 | 命令行 |
| doc_path / doc_sha256 | string | 被审正式文档与精确摘要 | 出网前计算 | 文件系统 |
| verdict | enum | `pass` / `fail` | 严格 schema | 模型输出 |
| checklist | array | 逐项 {item, result, evidence} | 硬项任一 fail → verdict=fail | 模型输出 |
| p0 / p1 | array | 问题清单 | 非空即人工 | 模型输出 |
| sensitive_flags | array | 命中敏感条目（口径/资金/权限/禁改区/生产写） | 非空即人工 | 模型输出+主会话复核 |
| model / provider | string | 实际评审通道 | 禁止与起草相同 | 配置 |
| approved_by | enum | `auto` / `user` | 自动审批只能由主会话回填 | 主会话 |
| superseded_at | datetime | 撤回时间 | 撤回后 DD 草稿作废 | 主会话 |

### 6.2 数据流转关系

主会话备 prompt（有界证据）→ design-review 子进程（读 prompt-file + 被审文档，出网一次）→ verdict JSON 落 `.hermes/design-reviews/` → 主会话按 §3 规则推进或停下 → 自动审批通过后，hm-design DD 仍走既有 `--approved-hld + SHA256`（审批记录路径一并留痕；SHA 仍只证字节、不冒充批准证明）。

## 7. 里程碑与排期建议

| 阶段 | 内容 | 预估工时 | 依赖 | 负责人 |
|------|------|----------|------|--------|
| 设计 | HLD/DD（含 verdict schema、checklist 硬项、撤回语义） | 0.5 人天 | PRD 确认 | Hermes 主会话 |
| 开发 | design_review_runner + 接线 + 单测 | 1 人天 | 设计批准 | Claude Code |
| 测试 | 独立验收：pytest 全量 + diff 白名单 + 隔离证据 | 0.5 人天 | 开发完成 | Hermes 审核 |
| 试点 | 试点项目配置 + 真实 PRD/HLD 各跑一次 | 0.5 人天 | 验收通过+Q-01/Q-02 | Hermes + 芦哥 |

## 8. 风险与预案

| 风险 | 概率 | 影响 | 预案 |
|------|------|------|------|
| 自动审批放过坏设计，带病进 DD/S4 | 中 | 高 | 敏感条目强制人工（US-04）；P0/P1 强制人工；撤回通道（US-03）；试点期观察 |
| 评审与起草同模型 = 自审 | 中 | 高 | 启动期硬校验拒绝相同 provider+model（US-05） |
| 模型输出注入（verdict 里夹指令） | 低 | 高 | NFR-02 严格 schema + 纯数据解析 + 单测注入用例 |
| 套件与项目副本漂移 | 高 | 中 | 本期只改 kit + 1 试点；推广另行拍板走 hermes-workflow-update |
| 评审子进程失败阻塞流程 | 中 | 低 | 失败关闭如实上报；用户可显式人工批准（留痕 approved_by=user），不静默降级 |

## 9. 需求追踪矩阵（S2 准出必备）

| 需求编号 | 需求摘要 | HLD 条目 | DD 条目 | 任务卡 | 验证项 | 状态 |
|---------|---------|---------|---------|--------|--------|------|
| US-01 | PRD→HLD 独立自动评审 | M-1/M-2, API-01 | DD §1/§4 API-01 | 待填 | 待填 | 未覆盖 |
| US-02 | HLD→DD 独立自动评审（checklist 硬项） | M-1, API-01/02, C-HLD-1~5 | DD §4.1 schema/§2 recompute | 待填 | 待填 | 未覆盖 |
| US-03 | 自动审批推进 + 摘要通知 + 可撤回 | M-5, API-04 | DD §5 状态机/通知 | 待填 | 待填 | 未覆盖 |
| US-04 | 敏感条目/P0P1 降级人工 | M-4/M-5, 敏感五项 | DD §5 降级分支 | 待填 | 待填 | 未覆盖 |
| US-05 | 失败关闭 + 防自审硬校验 | M-3, API-03 | DD §2.2/§2.3 | 待填 | 待填 | 未覆盖 |
| US-06 | 未启用部署行为不变、零回归 | M-2 懒加载, §6.2 | DD §8/T23 | 待填 | 待填 | 未覆盖 |
| NFR-01 | 密钥零落盘/零日志 | M-3, §7.1 | DD §7/T21 | 待填 | 待填 | 未覆盖 |
| NFR-02 | 子进程隔离与注入免疫 | M-1, §7.2 | DD §4.1/T15 | 待填 | 待填 | 未覆盖 |
| NFR-03 | 新增用例 + 全量回归 | §5 测试选型 | DD §6 T01~T23 | 待填 | 待填 | 未覆盖 |
| NFR-04 | 有界输入超限拒绝 | M-1, API-01 | DD §1.2/T11 | 待填 | 待填 | 未覆盖 |

## 10. 评审记录

| 日期 | 参会人 | 结论 | 遗留问题 | 关联纪要 |
|------|--------|------|----------|----------|
| 2026-12-07 | 芦哥 | S1 决策 D1~D4 全部选 A | 见下方 Q 队列 | 本会话 |

---

## 决策队列

**Z-xx（按证据可判的技术取舍，已定）**

- Z-01：新增 `design_review_runner.py` + `hermes_roles.py design-review` 子命令，懒加载；不动既有 resolve/review/design 路径。理由：与 b97a6ce 的 design 接入方式同构，回归面最小。
- Z-02：自动审批不绕开 `--approved-hld + SHA256` 既有闸门，审批记录路径追加留痕；文档继续明示「SHA 不构成批准证明」。理由：保持字节绑定语义不变，只替换「批准来源」。
- Z-03：不引入新第三方依赖（stdlib + 既有 OpenAI 兼容请求）。理由：与 design_runner 一致，部署面不变。

**Q-xx（必须用户确认；未确认前不落任务卡、不派人写码）**

- Q-01 **试点项目**：推荐 `north-pure-synchronous-web-end`（北纯，hm-design 首个试点、已有 wf.env 配置基础）；备选 `jt-dream-database`。影响 US-01/02 的真实跑一次验收。
- Q-02 **评审模型选型**：推荐 `group/deepseek`（与起草 `group/k3.1` 不同源，满足防自审）；备选 kimi-k3.1-pro 通道。三键在试点部署时显式填写。影响 US-05 防自审校验与试点成本。
- Q-03 **敏感条目清单**：建议默认五项——金额/取数口径、资金、权限、禁改区、生产库写操作，命中即人工。影响 US-04 的判定口径，漏项会让该人工的闸被自动放行。
