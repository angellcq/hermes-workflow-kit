# DD:【hermes-workflow-kit 设计阶段自动评审与自动审批】详细设计

| 字段 | 内容 |
|------|------|
| 文档版本 | v0.1 |
| 关联 HLD | HLD_hermes-workflow-kit_设计阶段自动评审与自动审批_v0.1.md（2026-12-07 芦哥批准），组件 M-1~M-5 |
| 回溯链 | DD ← HLD#2.4 M-1~M-5 ← PRD#US-01~06 / NFR-01~04 |
| 设计负责人 | Hermes 主会话 |

**版本历史**

| 版本 | 日期 | 修改人 | 修改说明 |
|------|------|--------|----------|
| v0.1 | 2026-12-07 | Hermes | 初稿 |

## 1. 模块职责

### 1.1 输入 / 输出定义

| 方向 | 内容 | 类型/格式 | 来源/去向 | 格式约束 |
|------|------|----------|----------|----------|
| 输入 | CLI 参数（API-01） | argv | 主会话 | §4.1 |
| 输入 | prompt-file | UTF-8 文本 | 主会话准备（内联 checklist 硬项与敏感五项定义） | ≤1 MiB（复用 MAX_PROMPT_BYTES，`design_runner.py:98`） |
| 输入 | --doc 被审正式文档 | UTF-8 文本 | 项目 doc/ 下已发布文件 | ≤1 MiB；出网前算 SHA256 |
| 输入 | --prd 关联 PRD（仅 stage=hld） | UTF-8 文本 | 项目 doc/ | 同上 |
| 输入 | wf.env 配置 + 密钥 | env/文件 | 项目内（绑定校验） | §7 |
| 输出 | verdict JSON | stdout + `.hermes/design-reviews/<名>.review.json` | 子进程→主会话 | §4.1 schema |
| 输出 | 审批/撤回记录 | `<名>.approval.json` / `<名>.revocation.json` | 主会话写 | §5 |

### 1.2 核心逻辑

```
run_review(args):
  cfg = design_runner.load_design_config(workdir)     # 直接复用：项目内绑定，与 design 同规则
  model, provider, base_url = resolve_review(cfg)     # REVIEW 三键；总开关/disabled/inherit-main/半配置同 design 语义
  assert_not_same_as_design(cfg, provider, model)     # 防自审：design 已配置且 (provider,model) 相同 → same_model
  参数规则：stage=hld 必须 --prd；stage=prd 禁止 --prd
  check_review_destination(workdir, name)             # 出网前只读预检（design-reviews 目录）
  doc_bytes = 有界读(--doc)；doc_sha = sha256(doc_bytes)
  prd_bytes/prd_sha = stage=hld 时同样处理
  input_text = 确定性组合(stage 标记 + 硬项/敏感项清单 + prompt_text + doc 原文 + prd 原文)
  len > MAX_INPUT_BYTES(2 MiB) → oversized_input（出网前拒绝）
  api_key = load_review_api_key(workdir, cfg)         # REVIEW_API_KEY env 或 REVIEW_KEY_FILE
  url = validate_endpoint(base_url)                   # 复用
  text = design_runner.call_endpoint(url, model, api_key, input_text, timeout, direct=回环)
  content = design_runner.extract_text(text)          # 复用：拒 tool_calls/非 stop/空内容/超字符
  obj = parse_verdict(content)                        # §4.1 严格 schema
  final = 代码重算(obj)                                # 任一硬项 fail → verdict=fail（覆盖模型自报）
  publish_review(...)  # O_EXCL 独占落盘，TOCTOU 复查，失败删半截
  stdout JSON {review_path, verdict, p0, p1, sensitive_flags, doc_sha256, model, provider}
```

**关键取舍**：verdict 由**代码重算**而非信模型自报（比 HLD §4.1 的「主会话保守复核」更硬，语义兼容）；doc_sha256/model/provider 由子进程回填，模型输出里的同名字段一律忽略。

## 2. 类 / 函数设计

### 2.1 复用清单（`import design_runner`，不改其一个字节）

| 复用对象 | 位置 | 用途 |
|----------|------|------|
| `load_design_config(workdir)` | design_runner.py:184 | 项目内配置绑定（函数体无 design 前缀，通用） |
| `validate_endpoint(base_url)` | :266 | URL 校验与请求地址推导 |
| `call_endpoint(...)` | :319 | 单次非流式请求（全参数化，零工具字段） |
| `extract_text(obj)` | :363 | 响应校验与纯文本提取 |
| `_read_bounded(path, limit, what)` | :220 | 有界读取 |
| `_sha256_hex(data)` | :152 | 摘要 |
| `_check_dir_segments(...)` | :471 | 目录健全性 |
| 常量 MAX_PROMPT_BYTES / MAX_INPUT_BYTES / MAX_KEYFILE_BYTES / MAX_HTTP_BYTES | :98-102 | 上限口径一致 |

**不复用**（带 design 前缀或 design-drafts 硬编码，本模块同构自写）：`resolve_design`、`load_api_key`、`_request_timeout`、`validate_draft_name`、`check_draft_destination`、`publish_draft`、`build_model_input`。

### 2.2 关键方法签名

| 方法 | 签名 | 说明 | 可能异常 |
|------|------|------|----------|
| run_review | `run_review(args) -> int` | 主入口，rc=0/2 | ReviewError |
| resolve_review | `resolve_review(cfg) -> (model, provider, base_url)` | REVIEW 三键解析 | disabled/unconfigured/invalid |
| assert_not_same_as_design | `(cfg, provider, model) -> None` | design 三键齐全且相同即拒；design 未配置/半配置跳过 | same_model |
| parse_verdict | `(content: str, stage: str) -> dict` | 严格 schema 校验 | invalid_response |
| recompute_verdict | `(obj: dict) -> dict` | 代码重算 verdict，保留 model_verdict 原值 | — |
| check_review_destination / publish_review | `(workdir, name[, content])` | design-reviews 目录预检/独占落盘 | existing_target/review_path_escape/review_write_failed |
| load_review_api_key | `(workdir, cfg) -> str` | env 优先，KEY_FILE 兜底 | missing_key |

### 2.3 错误处理策略

全部失败 rc=2 + stdout `{"error": code, "detail": 脱敏短语}`；出网前拒绝的绝不出网；不落盘失败即无半成品。错误码：`disabled / unconfigured / invalid / invalid_args / config_binding_invalid / same_model / missing_key / prd_required / oversized_input / oversized_response / http_error / invalid_response / existing_target / review_path_escape / review_write_failed / unexpected`。无自动重试（与 design 一致），失败由主会话如实上报。

## 4. API 详细设计

### 4.1 请求 / 响应结构

**接口：API-01 CLI**

```
python scripts/hermes_roles.py design-review \
  --stage prd|hld --prompt-file <有界证据> --workdir <项目根> \
  --doc <被审正式文档> --review-name <名> [--prd <关联PRD>]
```

`--review-name`：basename、禁 Windows 非法字符、≤120 字符；模块拼 `.review.json` 后缀。

**接口：API-02 verdict JSON**

模型返回契约（prompt 中写死）：允许一层 ```json 围栏（剥离一次），其余非 JSON 即 `invalid_response`：

```json
{
  "verdict": "pass | fail",
  "checklist": [{"item": "C-HLD-2", "result": "pass | fail", "evidence": "≤500字符"}],
  "p0": ["..."], "p1": ["..."],
  "sensitive_flags": ["amount_caliber|funds|permission|forbidden_zone|prod_write"]
}
```

schema 硬规则：
- `checklist` 必须**恰好覆盖**该 stage 全部冻结硬项（prd：C-PRD-1~4；hld：C-HLD-1~5），缺项/多项/未知项 → `invalid_response`，不落盘。
- `sensitive_flags` 未知值**不拒绝**，原样保留（非空即人工，宁严勿宽）。
- 落盘 review.json = 模型 verdict 原值（model_verdict）+ 代码重算 verdict + 子进程回填的 stage/doc_path/doc_sha256/prd_sha256/model/provider/created_at。

stdout 响应示例：

```json
{"review_path": ".hermes/design-reviews/HLD_x.review.json",
 "verdict": "pass", "model_verdict": "pass",
 "p0": [], "p1": [], "sensitive_flags": [],
 "doc_sha256": "<hex>", "model": "group/deepseek", "provider": "magpie"}
```

### 4.2 状态码与错误码

rc=0 成功；rc=2 见 §2.3。**rc=0 且 verdict=fail 也是正常执行**——主会话据此停下，不算子进程故障。

## 5. 状态机 / 业务流程

### 5.1 状态转换图

| 当前状态 | 事件 | 目标状态 | 条件 |
|----------|------|----------|------|
| PRD/HLD 已发布 | design-review rc=0，重算 pass，p0/p1/flags 全空 | 主会话写 approval(approved_by=auto)，自动进下一阶段，发摘要通知 | 主会话复核 flags 仍为空（可追加不可删） |
| 同上但 flags 非空或 p0/p1 非空 | — | 停下等芦哥；批准则 approval(approved_by=user) | US-04 |
| verdict=fail | — | 退回主会话修订文档，重跑评审（新 review-name） | 不自动改文档 |
| rc=2 | — | 如实上报；芦哥可显式人工批准（approval=user 留痕） | 不静默回退自审 |
| 已自动批准 | 芦哥撤回 | 写 revocation.json；DD 未跑则停；DD 草稿已产则登记作废不发布 | 已发布正式文档不回滚，另听指示 |

### 5.2 摘要通知模板（主会话发）

「[自动审批] 阶段=HLD→DD｜文档=HLD_x_v0.1.md｜SHA=<前12>｜评审=group/deepseek｜verdict=pass（硬项 5/5）｜敏感项=无。已自动进入 DD；回复『撤回』即停。」

看板 HLD/DD 卡评论附 review/approval 文件路径。

## 6. 测试设计

### 6.1 单元测试覆盖策略

新增 `tests/test_design_review_runner.py`，HTTP 一律 mock（不出网），覆盖 §2 全部公开函数与错误码。

### 6.2 集成测试场景

| 场景 | 前置条件 | 操作 | 预期结果 |
|------|----------|------|----------|
| T01 未配置 | 三键全空 | run | unconfigured，rc2，零网络 |
| T02 半配置 / T03 disabled / T04 inherit-main / T05 总开关 0 | 对应配置 | run | 各自错误码，零网络 |
| T06 配置越界 | WF_ENV_FILE 指项目外 | run | config_binding_invalid |
| T07 防自审 | design 与 review 同 provider+model | run | same_model，零网络 |
| T08 design 未配置 | 仅 review 三键 | run | 跳过防自审，可执行 |
| T09/T10 参数互斥 | hld 缺 prd / prd 带 prd | run | prd_required / invalid_args |
| T11 输入超限 | 组合 >2MiB | run | oversized_input，零网络 |
| T12 合法 pass | mock 200 + 全硬项 pass | run | rc0，review.json 落盘，SHA 正确 |
| T13 模型说谎 | verdict=pass 但硬项含 fail | run | 重算 verdict=fail，model_verdict=pass 保留 |
| T14 硬项缺失 | checklist 少一项 | run | invalid_response，不落盘 |
| T15 注入免疫 | 响应夹指令文本/未知字段 | run | 仅解析 JSON，断言无额外文件与网络调用 |
| T16 未知敏感 flag | flags 含未定义值 | run | 保留原值，stdout 非空 |
| T17/T18 落盘安全 | 目标已存在 / symlink 逃逸 | run | existing_target / review_path_escape |
| T19 HTTP 异常 | 非 200 / 302 | run | http_error，无第二次请求 |
| T20 响应形态 | tool_calls / 非 stop / 空 content | run | invalid_response |
| T21 密钥卫生 | 全流程 | 断言 stdout/stderr/日志/argv 无 key | 零泄漏 |
| T22 SHA 防伪 | 模型输出伪造 doc_sha256 | run | 落盘为子进程实算值 |
| T23 既有回归 | 全量 pytest | run | 既有用例零失败 |

### 6.3 边界用例

空 doc、doc 非 UTF-8、review-name 非法字符/超长、Windows 跨盘符 workdir、写盘中途失败（删半截）、并发同名（O_EXCL 其一失败）。

## 7. 配置项

| 配置 | 默认值 | 说明 | 环境差异 |
|------|--------|------|----------|
| WF_HERMES_DESIGN_REVIEW_MODEL / PROVIDER / BASE_URL | 空（=未启用） | 三键成组；disabled 显式关闭；禁止 inherit-main | 试点北纯：group/deepseek + magpie + 网关地址 |
| WF_HERMES_DESIGN_REVIEW_API_KEY（env）/ WF_HERMES_DESIGN_REVIEW_KEY_FILE | 空 | 密钥；KEY_FILE git 忽略、相对项目根 | 绝不入 wf.env/Git/日志 |
| 评审超时 | 复用 design 超时口径 | 同 _request_timeout 语义（REVIEW 前缀自写） | — |

## 8. files_scope 与禁改清单（S4 派卡边界）

**新增**：`scripts/design_review_runner.py`、`tests/test_design_review_runner.py`。
**修改**：`scripts/hermes_roles.py`（仅 argparse 子命令 + design 同款懒加载分发，resolve/review/design 路径零改动）、`config/wf.env.example`（REVIEW 段）、`Hermes_制度层.md`（S2/S3 准出补自动评审闸门）、`skills/project-workflow/SKILL.md`（S2/S3 节）、`Hermes模板库/04_任务卡模板.md`（HLD/DD 卡提示）、`USAGE.md`/`README.md`/`DEPLOY.md`（各一段）、本三份 doc（矩阵回填）。
**禁改**：`scripts/design_runner.py`、`scripts/wf_common.py`、dispatch/sentinel/watchdog 全部脚本、既有 tests 文件、其它项目 `.hermes/` 副本、Claude Code 车道与模型配置。

## 9. 验收证据（S6 核对用）

① 全量 pytest 输出（T01~T23 + 既有零回归）；② `git diff --stat` 对照 §8 白名单；③ 试点北纯真实运行两次（stage=prd / stage=hld，被审对象用本需求自身 PRD v0.1、HLD v0.1）的 stdout JSON 与落盘 review.json；④ 密钥 grep 零命中；⑤ 防自审与敏感降级的实机演示记录。

## 10. 建议拆卡（S4 用）

| 卡 | 内容 | 依赖 | 执行方 |
|----|------|------|--------|
| T-KITDR-DEV-1 | M-1/M-2/M-3 实现 + T01~T22 单测 | DD 批准 | Claude Code |
| T-KITDR-DEV-2 | M-4 文档接线（§8 文档清单） | DEV-1 完成后串行（制度措辞以对齐实现为准） | Claude Code |
| T-KITDR-QA-1 | S6 独立验收（§9 ①②④ + 全量回归） | DEV-1/2 | Hermes 审核 |
| T-KITDR-PILOT-1 | 北纯配置 + 两次真实评审（§9 ③⑤） | QA-1 通过 | Hermes 主会话 |
| T-KITDR-CLS-1 | S7 归档（提交/推送/同步推广另听芦哥指示） | PILOT-1 | Hermes 审核 |
