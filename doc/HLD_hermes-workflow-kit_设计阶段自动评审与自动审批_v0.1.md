# HLD:【hermes-workflow-kit 设计阶段自动评审与自动审批】概要设计

| 字段 | 内容 |
|------|------|
| 文档版本 | v0.1 |
| 关联 PRD | PRD_hermes-workflow-kit_设计阶段自动评审与自动审批_v0.1.md（Q-01~Q-03 已经芦哥确认） |
| 设计负责人 | Hermes 主会话 |
| 评审状态 | 已通过（2026-12-07 芦哥批准） |

**版本历史**

| 版本 | 日期 | 修改人 | 修改说明 |
|------|------|--------|----------|
| v0.1 | 2026-12-07 | Hermes | 初稿 |

## 1. 设计概述

### 1.1 设计目标

对齐 PRD §2.2：为 PRD→HLD、HLD→DD 两处闸门提供独立评审子进程与结构化 verdict（US-01/02）；满足条件自动审批推进、可撤回（US-03），敏感条目与 P0/P1 强制人工（US-04）；配置/调用失败一律失败关闭（US-05）；未启用部署行为不变（US-06）。

### 1.2 设计约束

- 技术栈：Python stdlib + 既有 OpenAI 兼容非流式请求（Z-03），不引入新依赖；Windows/git-bash 环境。
- 安全：NFR-01 密钥零落盘/零日志；NFR-02 子进程零工具、模型输出仅作数据。
- 兼容：未配置 `WF_HERMES_DESIGN_REVIEW_*` 的项目走原路线，既有 pytest 零回归（US-06/NFR-03）。
- 白名单（不动）：`hermes_roles.py` 既有 resolve/review/design 路径、`design_runner.py` 全部行为、progress/review 车道、Claude Code 车道、派单器/哨兵、`--approved-hld` SHA 语义。

### 1.3 设计原则

复用优先（与 b97a6ce design 子进程同构）；失败关闭；评审记录不可变（追加式留痕）；批准来源与字节绑定分离（SHA 不冒充批准证明）。

## 2. 系统架构

### 2.1 架构选型及理由

**选型：新增独立纯文本子进程 `hm-design-review`（`scripts/design_review_runner.py`），经 `hermes_roles.py design-review` 懒加载调用；自动审批由主会话按 verdict 执行并落审批记录。**

- 复用结论（制度层 §7.4）：仓库内已有 `design_runner.py` 具备配置绑定、密钥管理、独占落盘、超限拒绝、错误码 JSON 全部模式 → 直接复用其模式与可抽取的公共函数，**自研部分仅 verdict schema/checklist/审批流**。无新增第三方依赖。
- 备选 A：复用既有 `review` 车道（hm-verify）做设计评审——放弃。review 是编码后 QA，走 `hermes` 子进程带工具链，与「设计评审要纯文本零工具」冲突，且改动会波及 S6 既有车道（违反白名单）。
- 备选 B：主会话内自评 + 主会话自批——放弃。无独立性，正是 PRD 要消除的现状。
- 备选 C：全自动无通知——放弃（D1=A 要求摘要通知 + 可撤回）。

### 2.2 系统上下文图（C4 Level 1）

```
芦哥 ──拍板/撤回──> Hermes 主会话 ──prompt+被审文档──> hm-design-review 子进程 ──OpenAI 兼容──> magpie 网关(group/deepseek)
                        │  verdict=pass 且无 P0/P1 且无敏感项 → 自动审批+摘要通知
                        │  否则 → 停下等人工
                        └──> .hermes/design-reviews/（评审记录，不可变）
```

### 2.3 容器图（C4 Level 2）

```
hermes_roles.py design-review（参数转发，懒加载）
   └─ design_review_runner.py
        ├─ 配置解析（wf.env，项目内绑定，三键成组）
        ├─ 防自审校验（provider+model ≠ design）
        ├─ 输入组装（prompt-file + 被审文档 + 关联 PRD，出网前 SHA）
        ├─ 单次非流式请求（零工具字段，拒绝 tool_calls/非 stop/空内容）
        ├─ verdict JSON 严格 schema 校验
        └─ 评审记录独占落盘 .hermes/design-reviews/
主会话（流程外）
   ├─ 按 verdict + 敏感项复核决定推进/停下
   └─ 审批/撤回记录落盘（追加式，不改评审记录）
```

### 2.4 关键组件说明

| 组件 | 职责 | 技术栈 | 承接需求 | 备注 |
|------|------|--------|----------|------|
| M-1 design_review_runner.py | 评审子进程全部逻辑 | Python stdlib | US-01/02/05, NFR-01/02/04 | 新增 |
| M-2 hermes_roles.py design-review | CLI 入口与参数转发 | Python | US-01/02 | 懒加载，既有路径零改动 |
| M-3 配置与防自审 | wf.env.example 四键说明 + 启动校验 | Python/env | US-05, NFR-01 | 不支持 inherit-main |
| M-4 制度/技能接线 | 制度层、project-workflow、模板 04、USAGE/README 写清两处闸门流程 | Markdown | US-03/04 | 只加不改既有语义 |
| M-5 审批与撤回留痕 | `.hermes/design-reviews/*.approval.json` / `*.revocation.json` | JSON 文件 | US-03/04 | 主会话写，追加式 |

## 3. 数据架构

### 3.1 数据模型 / ER 图

三份追加式文件（均独占创建、不覆盖、拒 symlink 逃逸）：

- `<名>.review.json`：评审记录（子进程写，不可变）——stage / doc_path / doc_sha256 / prd_sha256(hld 时) / verdict / checklist[] / p0[] / p1[] / sensitive_flags[] / model / provider / created_at。
- `<名>.approval.json`：审批记录（主会话写）——approved_by(auto|user) / approved_at / review_sha256 / doc_sha256。
- `<名>.revocation.json`：撤回记录（主会话写）——revoked_at / 原因 / 关联 approval_sha256。

### 3.2 数据流图

见 PRD §6.2；补充：自动审批通过后，hm-design DD 仍走既有 `--approved-hld + SHA256`，主会话在 DD 任务留痕中附 approval 记录路径；SHA 只证字节。

### 3.3 存储方案选型

| 数据类型 | 存储选型 | 理由 | 备选方案 |
|----------|----------|------|----------|
| 评审/审批/撤回记录 | 项目内 `.hermes/design-reviews/` JSON 文件 | 与 design-drafts 同构、git 忽略、零依赖 | SQLite（过度设计，放弃） |

## 4. 接口设计（S3 准出前冻结）

### 4.1 API 清单

| 接口编号 | 接口 | 方法 | 协议 | 说明 | 负责模块 | 对应需求 |
|---------|------|------|------|------|----------|----------|
| API-01 | `hermes_roles.py design-review --stage prd\|hld --prompt-file F --workdir W --doc D --review-name N [--prd P]` | CLI | 本地进程 | 执行一次设计评审 | M-1/M-2 | US-01/02 |
| API-02 | verdict JSON（stdout + review.json） | 数据结构 | JSON | 评审结论契约 | M-1 | US-01~05 |
| API-03 | `WF_HERMES_DESIGN_REVIEW_MODEL/PROVIDER/BASE_URL/KEY_FILE`（+env `..._API_KEY`） | 配置键 | env 文件 | 显式启用与凭据 | M-3 | US-05/NFR-01 |
| API-04 | 审批/撤回 JSON | 数据结构 | JSON 文件 | 批准来源与撤回留痕 | M-5 | US-03/04 |

**CLI 规则**：`--stage hld` 时 `--prd` 必填（覆盖性核对）；`--stage prd` 携带 `--prd` 拒绝。rc=0 成功（stdout JSON 含 review_path/verdict/p0/p1/sensitive_flags）；rc=2 失败（stdout JSON 含 error 码），失败不出网或不落盘。

**checklist 硬项（冻结）**：
- stage=prd：C-PRD-1 每条 US 有可测试验收标准；C-PRD-2 追踪矩阵每 US 一行；C-PRD-3 非目标明确；C-PRD-4 无未决歧义（Q 队列全确认或显式遗留）。
- stage=hld：C-HLD-1 设计条目回溯 US/NFR；C-HLD-2 接口冻结；C-HLD-3 选型理由+备选+复用结论；C-HLD-4 禁改清单/files_scope 明确；C-HLD-5 每条 US ≥1 条 HLD 条目覆盖。
- 判定规则：任一硬项 fail → verdict=fail；主会话独立复核「verdict 与 checklist 一致」，矛盾时按保守 fail 处理。

**敏感条目（冻结五项，Q-03）**：`amount_caliber`（金额/取数口径）/ `funds`（资金）/ `permission`（权限）/ `forbidden_zone`（禁改区）/ `prod_write`（生产库写操作）。主会话可追加标注、**不得删除**模型标注。

**自动推进条件（冻结）**：`verdict=pass` 且 `p0=[]` 且 `p1=[]` 且 `sensitive_flags=[]`（主会话复核后仍为空）→ approved_by=auto；否则停下等人工。

### 4.2 关键接口定义

verdict JSON 示例：

```json
{
  "stage": "hld",
  "doc_path": "doc/HLD_x_v0.1.md",
  "doc_sha256": "<hex>",
  "verdict": "pass",
  "checklist": [{"item": "C-HLD-2", "result": "pass", "evidence": "HLD §4.1 接口表"}],
  "p0": [], "p1": [], "sensitive_flags": [],
  "model": "group/deepseek", "provider": "magpie"
}
```

### 4.3 第三方接口依赖

| 第三方 | 用途 | 版本 | 风险 |
|--------|------|------|------|
| magpie 网关 `group/deepseek`（试点评审模型，Q-02） | 设计评审 | 网关现有通道 | 长输入慢→输入有界（NFR-04）；调用失败→失败关闭 |

## 5. 技术选型

| 领域 | 选型 | 理由 | 备选方案 |
|------|------|------|----------|
| 评审执行器 | 新增 design_review_runner.py（复用 design_runner 模式） | §2.1 复用结论 | 复用 review 车道（放弃，见 §2.1） |
| 评审模型 | group/deepseek，与起草 group/k3.1 不同源 | Q-02，防自审 | kimi-k3.1-pro 通道 |
| 测试 | pytest（tests/ 既有设施） | NFR-03 | 无 |

## 6. 部署架构

### 6.1 环境拓扑

kit 源仓开发 → 独立验收 → 试点项目 `north-pure-synchronous-web-end`（Q-01）显式配置 wf.env 四键 + KEY_FILE 凭据 → 真实 PRD/HLD 各跑一次。

### 6.2 部署策略

试点验收通过前不提交、不推送、不同步其他项目；回滚 = 项目 wf.env 四键改 `disabled` 或删除配置（行为回到人工批准路线），kit 改动整批 revert。

## 7. 安全设计

### 7.1 认证鉴权方案

密钥仅 `WF_HERMES_DESIGN_REVIEW_API_KEY` 环境变量或 KEY_FILE（git 忽略、相对项目根解析）；不进 wf.env/Git/日志/命令行（NFR-01）。

### 7.2 数据安全策略

评审子进程零工具/零 shell/零看板；请求体只有 model/messages；拒绝 tool_calls/function_call/非 stop/空内容；verdict 严格 schema，schema 外字段忽略、文本不执行（NFR-02）。**已知限制**：主会话模型不在 wf.env 内，「评审模型 ≠ 主会话模型」无法自动比对——部署时由配置人显式保证并写入试点验收项；自动防自审仅覆盖「≠ hm-design 起草模型」。

## 8. 关键技术风险

| 风险点 | 影响 | 验证方案 | 兜底方案 |
|--------|------|----------|----------|
| 模型把硬项判 pass 但实际缺失 | 带病进 DD | 单测构造矛盾响应（checklist fail 但 verdict pass）断言主会话保守判 fail；试点人工复核首两次 | 保守 fail + 人工批准通道 |
| 敏感条目漏标 | 该人工的被自动放行 | 主会话可追加不可删除；单测覆盖五项 flag | 命中即人工；撤回通道 |
| 长输入超时/截断 | 评审失败 | NFR-04 超限出网前拒绝 | 缩小 prompt 重跑，不静默截断 |
| 审批记录被篡改冒充批准 | 自动晋升失控 | approval 记录含 review_sha256+doc_sha256 双向绑定；DD 前主会话复核两 SHA | SHA 不符拒绝启动 DD |

## 9. 评审记录

| 日期 | 参会人 | 结论 | 遗留问题 | 关联纪要 |
|------|--------|------|----------|----------|
| 2026-12-07 | 芦哥 | S1/S2 决策全确认（D1~D4=A，Q-01~03 按建议） | HLD 待批准后出 DD | 本会话 |
