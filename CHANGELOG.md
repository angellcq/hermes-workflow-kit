# Changelog

> Hermes Workflow Kit 的版本变更与融合历史。`README_FUSION_HISTORY.md`（v4.0 详细变更）已废弃，所有变更在此累积。

---

## 未发布 — 一线反馈核实后的评审契约、范围冻结与门禁留痕

- 制度层 §6.8 新增「评审输入契约（盲评审能力边界）」：`design_review_runner.py` 无工具不读仓，prompt-file 须附证据包（`file:line` + SHA-256），证据外发现只能标 `needs-evidence`；需核实仓内事实走 `hermes_roles.py review` 读仓路线；评审后写 `.hermes/design-reviews/index.md` 索引。`project-workflow` S3 同步指针。
- 模板 14 新增 §0「范围声明与门禁口径」（in-scope 白名单 / EX 表 / 三条件门禁 / `[out-of-scope]` 不阻塞）与可实现性证据硬规则（可注入/可 mock 须给成员签名与可见性 `file:line`），§3 补追踪矩阵；制度层 §1.1 S3 准出同步要求。
- 制度层 §1.1：S2 准出补「澄清/路线确认超时=未批准，阻塞」（`project-workflow` S1/S2 同步）；新增门禁豁免留痕格式 `gate: waived | 批准人 | 时间 | 理由 | 补偿措施`；军规 8 补「连续两轮 in-scope P0 未下降 → 三选一收窄/降级/转读仓评审并留痕」。
- 补 assignee 可派性口径：`kanban-executor` 铁律 2 说明可派性核对三件，并写明 `cc-<角色>`/`hm-*` 是自动派单合法路由键、非 `cc-` 前缀（如 `claude-code-lane`）只用于手工 `dispatch-lane.sh` 派发（否则落到 `skipped_nonspawnable`/`stranded_in_ready`）；`project-workflow` S4 与模板 04 assignee 栏补同一核对，模板 04 DoD 增「测试实跑证据」项。
- 模板 07 硬规则补「验收命令完整 stdout/stderr 落文件，压缩摘要仅作索引」。
- 回灌全局独有参考 `skills/project-workflow/references/user-stage-approval.md`（阶段确认偏好）并在 SKILL.md 加指针（project-workflow 1.3.0）。
- 脚本层（lane 结果落盘解析、kill 后卡状态回收）另包处理。

## 未发布 — 部署脚本去掉写死的套件源

- `skills/hermes-workflow-update/scripts/deploy-one-project.sh` 不再有 `${SRC:-D:/...}` 默认盘符：`SRC` 省略时按脚本自身位置自识套件仓库根，自识要过三重特征（上溯三级是 git 工作树 + 存在带下划线的 `Hermes_制度层.md` + 配了 remote 时名字含 `hermes-workflow-kit`），任一不过就退出 2 要求显式传。这样套件搬盘/换机不必改脚本，也不会把项目 `.hermes` 里的镜像副本误当源。
- 同步修正 `hermes-workflow-update` SKILL 的相关两条坑（版本 1.5.6 → 1.5.7）：原文写死 `F:/Gitee.com/...` 或 `D:/MyCode/...`，两台机器上必有一条是错的。

---

## 未发布 — PRD 确认设计路线与独立复验

- PRD 确认前核查目标仓库与验证环境，集中提交需用户决策的问题，并明确选择 A（概要设计、详细设计分开）或 B（一份短设计）。
- `hermes_roles.py design` / `design-review` 新增 `short` 阶段，绑定用户确认的 PRD 字节；A 保留现有 CLI 参数。短设计必须独立评审后才能拆卡。
- 范围内的设计与验收问题由对应角色返修、独立复验，最多两轮。真实阻塞及敏感项不上报为通过；合入、清理仍单独授权。
- 回灌运行时全局层独有经验：`kanban-executor` §5 看板排空（`Get-CimInstance` 抓造卡进程、孤儿 shell 复杀、等 60 秒再归档、`ls --json` 裸数组、板目录≠注册板）；`project-workflow` 补「字段扩展默认保留原写库行为」「催进度不空转」两条；`hermes-workflow-update` 补「只换工作流角色模型凭证」「只读盘点」「只读检查工作流进度」三节与带 `FETCH_HEAD` 校验的只读核查，并修正「套件源已迁到 D:/MyCode」的错误坑文案（口径后在上一节再次修正：脚本不再写死任何盘符）。

---

## 未发布 — 全局技能回灌与 7 项目重部署（2026-12-09）

- **S5 重复块修复**：`skills/project-workflow/SKILL.md` 的「检查点驱动 / 状态机 / 进度预警」三行在 S5 段重复出现两次（合并残留），删除第二处。版本 1.2.0 → 1.3.0。
- **全局技能回灌套件**（HOME 运行时副本领先套件，按「全局超前先回灌」规则反向合并，逐份核对后取 HOME 版为准）：
  - `kanban-executor` 1.2.0 → 1.3.3：纠正 `--initial-status running` 占位口径（无认领锁的 running 会被回收，改用 `todo` 正常等待态）、`complete` 需 `--result` 证据、零产出失败一律交 Claude Code 不接管编码、`ASSIGNEE_DRIFT` 先查入库再改派、卡超时/补账真实态核对；新增 `references/dispatch-lane-triage.md`、`references/lane-artifact-forensics.md`、`skills/kanban-executor/scripts/kanban_done_audit.py`。
  - `hermes-workflow-update` 1.5.3 → 1.5.4：SRC 抽象（不再硬编码 `F:` 盘）、双向提交差区分本地领先与分叉、退役文件清单+授权才删、角色模型重部署分列汇报；新增 `references/role-model-redeploy.md`。
  - `project-workflow`：补齐三步取证、S7 已合入分支收尾删除、桌面进度面板口径等 21 行；新增 3 个 references（`agent-lane-zero-output-triage` / `dm-sql-probe-package` / `paired-regression-probe`）。
  - `codegraph-review` 1.0.0 → 1.0.1：补「图谱刷新 AGENTS.md 时以 `codegraph status` 与 `files`/`nodes`/`edges` 实表交叉核对」一行。
- **文档口径修正**：`README.md` 模板库列表补 12/13/14 项、角色数改「10 个在用 + `deprecated/` 6 个已废弃」；`DEPLOY.md` 去掉 `F:\Gitee.com` 硬编码（改 `D:/MyCode/hermes-workflow-kit` 与本机事实源一致），§四接线入口由 `§7 追加` 改为 `BEGIN/END 标记段整段替换` 并同步 22 行权威文本（含模板 14、设计路线 A/B、10+6 角色）。
- **部署**：7 个已部署项目（`Hermes_Update` / `hljjt_hcgccloud` / `jt-business-partner---mcp` / `jt-dream-database` / `north-pure-synchronous-web-end` / `tunnel-management` / `ys-beichun`）重新镜像，5 目录 `目标多余=0 内容不一致=0`，`wf.env` 逐份保留未覆盖；6 个项目 AGENTS.md 注入段同步为权威 22 行。
- **角色模型配置**：附件（hm-design=group/k3.1、hm-design-review=group/deepseek、hm-progress=group/qwen、hm-verify=group/deepseek，base 均 `127.0.0.1:3425/v1`）与本机 `wf.env` + 4 个 key 文件逐字符一致，零改动；四角色实活探针均 HTTP 200。
- **修 `card-sentinel.py` 熔断落卡失败**（kit 自测 S5 暴露的真实缺陷，非本次改动引入）：`block_fused()` 把 `--kind needs_input` 放在 reason 之前，而 `hermes kanban block` 的 reason 是 `nargs='*'` 位置参数 → `unrecognized arguments`，熔断只打印 `SKIP fused`、卡仍停在 ready（正式环境等价于熔断不生效、失败卡无限重派）。改为 `block <tid> "reason" --kind needs_input`，`kanban-executor` 命令表同步纠正并记录该 argparse 顺序约束。7 项目 `.hermes/scripts/card-sentinel.py` 与两份 HOME 技能副本同步（8 处 md5 一致）。

## v5.0-P20 后续修复（2026-12-08）— Claude Code 派发沿用默认模型

- 在用的 10 个 `cc-*` 角色改为 `model: inherit`，保留角色、工具与 `--agent` 加载；不修改已废弃角色或 Hermes 的独立模型配置。
- 制度层 §6.7 明确手工/自动派发不覆盖模型；`USAGE.md` §七新增无模型参数探针，区分 SDK 告警、调用失败和任务零产出。源码改动不改本机 CC Switch 或已安装角色。

---

## v5.0-P20 后续修复（2026-12-06）— 哨兵解释器运行时探测

- `bootstrap-machine.sh` 生成的哨兵 cron 包装壳不再固定安装环境中的 Python 路径；运行时验证 Python ≥3.10，支持稳定 venv、PATH、`py -3` 与安装环境回退，全部失效时明确返回 127。
- 保留派单参数、项目工作目录及退出码；`--dry-run` 不更新全局心跳。既有正常调度不受影响。
- 测试：`tests/test_bootstrap.sh` 紧随 T6 新增 T6a~T6i 哨兵壳行为测试（假解释器桩 + 受限 PATH，断言实际 argv 与 CWD），原 25 断言全保留。

---

## v5.0-P20（2026-12-05）— Hermes 三职责拆分 + Claude Code 单编码车道 + 部署模型配置

**背景（芦哥拍板 D1～D7 全 A）**：Hermes 主会话不再同时承担跟踪和验收；Codex 退出全流程；全部代码由 Claude Code 编写；进度与审核在部署时可分别配置模型，缺配置必须询问用户是否继承主会话。

**改动**：

- **职责**：主会话只负责 S1～S4；`hm-progress` 用独立 cron 做 S5 跟踪/报告/异常评论；`hm-verify/hm-delivery` 用独立 `hermes chat` 子进程做 S6/S7 验收与归档。`hm-*` 是逻辑角色，不注册真实 profile。
- **单车道**：`card-sentinel.py` 默认前缀收为 `cc-`；`dispatch-lane.sh` 对 `cx-*` 在 claim 前退出 2，Claude 承担全部前后端代码；删除 Codex 分支、沙箱配置和 worktree 代提交，保留既有守卫、审计卡和 TASK.md 原生路径修复。通用 `agent-bridge` 的独立 Codex 能力保留但明确不属于全流程。
- **模型配置**：新增 `scripts/hermes_roles.py`，支持显式 provider/model、`inherit-main`、`disabled`、未配置四种状态；审核通过独立 Hermes 子进程运行，退出码和模型来源留痕，不泄漏 API Key。
- **部署**：`bootstrap-machine.sh` 新增四个模型参数、缺失配置的交互询问/非交互提示；`--with-cron` 时按进度模型状态创建独立进度 cron（每 15 分钟，monitor 指纹 + 只读/报告/评论 prompt）。新增 `scripts/progress-tracker.sh`。
- **巡检**：`kanban-watchdog.py` 接受 `hm-*` 逻辑角色、拒绝 `cx-*` 漂移路由；仅输出信号，不再承担验收/归档。
- **文档/模板**：制度层、任务卡/看板/进度/验收/收尾模板、project-workflow、kanban-executor、部署技能和 README/USAGE 同步新口径。
- **测试**：派单守卫 57/57、哨兵 20/20、watchdog 7/7、角色模型契约 9/9、bootstrap 24/24。
- **独立审核返修**：清理 `project-workflow` / `kanban-executor` 中 S6/S7 仍归执行层的旧指令；明确进度 cron 只报告/评论；model/provider 半配置禁止创建 progress cron，交互收尾补 provider；审核执行器路径明确为项目 `.hermes/scripts/`，并补齐 Python Store 桩探测。

**边界**：本次只改并推送套件源；不批量更新已部署项目、不修改真实 cron、不处理既有卡 `t_7022ac71`。历史 P11/P18/P19 的 Codex 记录保留在 CHANGELOG，供追溯，不代表当前流程。

---

## v5.0-P19（2026-12-03）— codex 车道彻底去沙箱/环境干扰：worktree 代提交 + PowerShell 约束

**背景（芦哥："我要解决的是看板派发的任务，codex 能正常执行，不会收到沙箱或别的因素影响"）**：
P18 给 codex 加了 `--add-dir <repo>/.git` 后，普通仓库能提交了，但还有两类卡会被环境卡死：

1. **linked worktree 卡永远提交不了**：worktree 形态卡的 `.git` 是一个文件，真实 gitdir 位于主仓
   `.git/worktrees/<id>`（工作目录**外**）。矩阵实测四种写法全部 `index.lock: Permission denied`
   （`--add-dir` 传 `.git` 文件 / 传主仓 `.git` / `-c sandbox_workspace_write.writable_roots=[...]` /
   双 add-dir）⇒ Windows `workspace-write` 只在可写根**位于工作目录内**时生效。P18 的
   `[[ -e $dir/.git ]]` 判据对 worktree 恒真，于是每轮都传一个无效目录，日志看着"已加白"、
   实际 commit 一直失败。
2. **codex 的 shell 是 PowerShell（不是 bash）**：`cd X && git ...` 在 PS 5.1 直接报
   「标记“&&”不是此版本中的有效语句分隔符」；bash 不在 PATH；`npm config get cache` 落在用户目录
   （沙箱外，写即被拒）。TASK.md 不写清楚，worker 会把语法错误当沙箱故障、反复重试。
   另外矩阵第一版"worktree 全失败"其实是探针自己用了 `&&`——教训：探针结论先排除执行环境。

**改动**：

- `scripts/dispatch-lane.sh`：
  - 新增**守卫⑤b** `maybe_commit_worker_output()`：worker 返回后、产出校验前，若「是 git 仓库 +
    派单前工作区干净 + HEAD 未前进 + 现在工作区有改动」⇒ 派单器在沙箱外 `git add -A` +
    `commit -m "kanban <tid>: <标题>"`；派单前就脏则跳过（不替别人提交在途改动）；worker 已自行
    提交则记「代提交：不需要」。
  - 快照采集后新增 `head_before`/`dirty_before` 基线。
  - codex 分支判据改为 `git -C "$project_dir" rev-parse --git-dir`：只有等于 `.git` 才传
    `--add-dir`；gitdir 在工作目录外时记「gitdir 在工作目录外（…）：沙箱写不进，提交由派单器代做」
    且**不传**无效目录。
  - TASK.md 新增 codex 专用段「## 执行环境（codex 车道，务必遵守）」：PowerShell 逐条执行、
    `git -C <绝对路径>`、依赖缓存写进工作目录、worktree 提交失败属预期不要重试。
- `tests/test_dispatch_guards.sh`：假 claude 新增 `FAKE_CLAUDE_MODE=dirty_tracked`（改已跟踪文件、
  不 add 不 commit，模拟 worktree 漏提交）；新增 **B14**（5 断言：退出码 0 / 卡 done / 日志含
  「代提交：完成」/ HEAD 前进 / 提交信息含 `kanban <tid>`）与 **B15** 静态守卫（脚本含 codex 执行环境段、
  PowerShell、`rev-parse --git-dir`）。

**实测**：

- 真 codex + worktree 卡端到端（板 `verify-wt-231122`，卡 `t_3cc10f44`，anchor `wt_anchor_231122`）：
  `[23:12:34] gitdir 在工作目录外（…/.git/worktrees/t_3cc10f44）：沙箱写不进，提交由派单器代做`
  → codex 只改工作区（`hello.txt` 追加 `wt-ok-231122`）→ `[23:14:22] 代提交：完成 48b0a16
  kanban t_3cc10f44: worktree 卡：codex 改文件（提交由派单器代做）（1 个文件）`
  → 卡 `status: done` / produced（HEAD `63fcad0` → `48b0a16`），worktree 分支 `wt/t_3cc10f44`
  干净、anchor 主仓 HEAD 未动。哨兵全程 176s。
- 回归：`tests/test_dispatch_guards.sh` **59 通过 / 0 失败**（含 B14 代提交、B15 codex 执行环境静态守卫）；
  `tests/test_card_check.py` **10 tests OK**；`tests/test_sentinel.sh` **18 通过 / 0 失败**；
  `python scripts/check-references.py` 引用完整性通过。
- 普通 dir 卡真 codex 复测（板 `verify-cxd-232334`，卡 `t_ec61a14b`）：判据仍传 `--add-dir`，
  codex 自己提交 `99d7f68 cxd smoke 232334`，工作区干净、卡 done，代提交未重复动作。
- 测试板/scratch 已清理（`verify-wt-231122`、`verify-cxd-232334` 已 `boards rm --delete`）。

**未做**：部署仍冻结（P16–P19 未下发 5 个项目 `.hermes/` 与 `$HERMES_HOME`）；提交/推送待芦哥发话。

---

## v5.0-P18（2026-12-03）— codex 车道跑通 + 双车道同轮并行派单（含板级互斥）

**背景（芦哥指令：先测 codex 自动派单，再测 cc/cx 同步派发）**：codex 车道本身能跑通
（测试卡 `t_26c3023d`：codex 收到完整 TASK.md → 改文件 → 提交 → 卡 done），但 3 个问题让
"同步派发"这一档不可用：

1. **codex 提交不了（沙箱只读 .git）**：codex `workspace-write` 沙箱把 `.git` 当只读，
   worker 改完文件后 `git add -A` 报
   `fatal: Unable to create '<repo>/.git/index.lock': Permission denied` ⇒ 卡能 done
   （工作区有差异，产出校验通过）但**没有提交**，等于产出只存在工作区、随时可丢。
   实测探针：`codex exec ... --add-dir <repo>/.git` 后 `git add+commit` 成功（`70a11e1 probe`）。
2. **哨兵是串行的**：`WF_MAX_CONCURRENT=2` + `WF_MAX_PER_AGENT=1` 的语义是"cc/cx 两条车道
   同时跑"，但实现上一张卡 `subprocess.run` 等到底，第二张必须排队（实测 cc 75s + cx 100s
   串成 4 分钟），并发上限形同虚设。
3. **两个哨兵同时扫同一块板会重复派单**：`hermes kanban claim` 不保证只有一个实例成功，
   claim 前的状态检查也都是 ready ⇒ 同一张 cc 卡在 1 秒内被两个实例各派一次，两个 claude
   并在同一个仓库里写（实测 verify-dual 板）。

**改动**：

- `scripts/dispatch-lane.sh`（codex 车道）：新增 `codex_git=()`；`<project_dir>/.git` 存在时
  `--add-dir "$(py_native_path "$project_dir/.git")"`，调用改为
  `"$CODEX_BIN" exec -s "$WF_CODEX_SANDBOX" "${codex_extra[@]}" "${codex_git[@]}" -C "$codex_dir" - < "$task_md"`。
- `scripts/card-sentinel.py`：
  · 派单改为**预算制 + 并行**：`slots = max_concurrent - len(running)`，每选中一张扣一个名额；
    per-agent 名额把 running 与本批已选中的一起算（否则并行后一轮会把超上限的卡全派出去）；
    判定循环只收集候选，循环结束 `ThreadPoolExecutor` 一次并行跑完，再按 rc 逐张更新 state。
    日志新增 `PARALLEL N 张卡同时派单（max_concurrent=…, max_per_agent=…）`。
  · 新增 `_acquire_tick_lock()`：`<state>.lock` 操作系统文件锁（Windows `msvcrt.locking`，
    POSIX `fcntl.flock`），抢不到打印 `SKIP tick-lock` 后退出 0。**不用 PID 探活**——
    Windows 上 `os.kill(pid, 0)` 会直接杀进程。
- 测试卫生（本轮踩到的坑都固化成断言/注释）：
  · `tests/test_sentinel.sh` 新增 **S7**（同轮并行：`PARALLEL 2` + 两个 worker 启动时间差 ≤4s，
    串行实现必 ≥ `FAKE_CLAUDE_SLEEP=5`）与 **S8**（两哨兵同时扫同一板：一个 `SKIP tick-lock`、
    卡只被派一次，按 `START` 行计次而不是按 tid 出现次数——TASK_MD 内容里也有 tid）；
    fake claude 增加 `START <epoch> <pid>` 记录与可配 sleep；S1/S2b 卡断言后立即 `complete`
    （否则会占掉 S3 那轮的 `max_per_agent=1` 名额 / 被后续真派轮次带去调真 codex）。
  · `tests/test_dispatch_guards.sh`：测试板名改 `kit-p2-selftest-guards-$$`。`boards rm` 是
    **归档**，归档板同名无法再 `create`（实测连锁 29 条断言全红：`board … is archived; refusing
    to recreate its database`），固定板名会让「上一轮被杀」变成下一轮的假回归。

**验证**：

- codex 单车道上真机冒烟：卡 `t_26c3023d` → 18:38:42 `收尾：complete（produced：HEAD 6a81531 → d9630b8）`，
  `hello.txt=cx-ok-183528`、`git log=d9630b8 cx smoke 183528`、仓库 `status` 空。
- 双车道同轮（单哨兵，真 claude + 真 codex）：`PARALLEL 2` → 派单时刻 `19:51:45`（cc）/
  `19:51:46`（cx，差 1 秒）→ 两张卡 `done`、两仓各自提交（`cf003c2 cc smoke` / `8a1ca98 cx smoke`）、
  `status` 空、每张卡 `dispatch_count=1`、整轮 `elapsed=146s`（串行版实测 255s）。
- 回归：`test_dispatch_guards.sh` **51 通过 / 0 失败**；`test_sentinel.sh` **18 通过 / 0 失败**；
  `test_card_check.py` **10 tests OK**。

**未做（按芦哥「部署统一进行」冻结）**：5 个项目 `.hermes/` 副本与 `$HERMES_HOME` 生效件未部署；
重复哨兵 cron 的 `.sh` 版已停（P16 D2），但各项目哨兵仍是旧版（缺 stdin/rc/并行修复）；
`t_cb5116ee` 已按实测验收关闭；本轮所有测试卡/仓/板已删除，未入库。

---


## v5.0-P17（2026-12-03）— 审计卡放行：只读/核对型卡不再被产出校验熔断（D6=B）

**背景（真机现象）**：守卫⑥唯一的产出信号是「HEAD / 工作区指纹有没有变」。只读/审计型卡
（读代码写结论、查库出报告、核对口径）天然零改动 ⇒ 必然判 EMPTY ⇒ block ⇒ 连续两次熔断。
`t_cb5116ee`（T-KSPUBTS-DEV-1-R1）就是这样死的：卡被 block 与模型干得好不好无关，我复核时发现
它那三条验收其实**早已在 origin/master 满足**（4 个 `ks_pubts_*_target_select.sql` 的 join/dayidx
计数、`KsPubtsSyncServiceTests.cs` 的 `await` 都在），只是判定器没有"零改动合法"这一档语义。

芦哥拍板 **D6=B**：加显式标记放行，而不是整体放宽（整体放宽会把所有假 done 一起放过）。

- `scripts/card_check.py`：新增 `AUDIT_MARKER = "[audit]"` 与 `_audit_reason(title)`；判定顺序插入
  **第 5 档**（produced 之后、验证型关键词之前）：
  `AUDIT_CARD=1` 或 **卡标题含 `[audit]`（大小写不敏感）** → `skip(2)`，说明文本写
  `audit skip：…允许零改动完成（快照已记录）` 并进卡摘要留痕。取不到标题仍按 EMPTY（fail-closed）。
- `scripts/dispatch-lane.sh`：`AUDIT_CARD="${AUDIT_CARD:-${WF_AUDIT_CARD:-0}}"`；claim 后算
  `audit_mode`（环境变量 **或** 用 `card_title` 探标题标记），日志报「审计卡模式」，TASK.md 追加
  **## 审计卡模式** 段（明确"不要为了凑产出而修改任何文件；结论与证据打印在最终输出"——否则 worker
  会硬造一个改动把审计卡变成修改卡）；判定时以 `AUDIT_CARD="$audit_mode"` 显式透传给 python
  （wf.env `source` 出来的变量不是 export，不带就到不了子进程）。
- `scripts/card-sentinel.py`：`from card_check import AUDIT_MARKER`（标记只许一处定义）；
  `build_prompt()` 对带标记的卡前置一句审计说明（卡正文仍内联，worker 不查板）。
- 测试：`tests/test_card_check.py` 新增 `AuditMarkTest` 4 例（env 标记 / 标题三种大小写 / 无标记必须为空 /
  `AUDIT_CARD=0` 不算标记）；`tests/test_dispatch_guards.sh` 新增 **B12**（标题 `[audit]` 零产出 →
  退出码 0、卡 done、摘要含 audit、日志含审计卡模式）与 **B13**（`AUDIT_CARD=1`、标题无标记 → 同样放行），
  普通卡零产出仍由 B4 断言 `1 / blocked`（防放行扩大化）。
- **实测（本机）**：`test_card_check.py` **9/9 OK**；`test_dispatch_guards.sh` 见本轮日志
  （改前基线 44 通过 / 0 失败，新增 9 条断言）。
- **使用约定**：只读/审计卡建卡时把 `[audit]` 写进**标题**（随卡走，不用改环境）；手工临时派单可
  `AUDIT_CARD=1 bash scripts/dispatch-lane.sh …`。验证型关键词那条老路（标题含 验收/巡检/只读/审计…）
  仍然有效，两者互不替代。

---

## v5.0-P16（2026-12-03）— 自动派单「报错」根因收口：worker 拿不到正文 / 不在卡目录干活 / 假绿

**背景（芦哥反馈「自动派单有报错」）**：先复现再修，全部有实测证据。真正的故障不是模型、不是
`ANTHROPIC_BASE_URL`（18788 未监听但 3425 可达，`claude -p` 单独跑正常），而是派单链路三处硬缺陷：

1. **卡正文从来没进 worker**：`card-sentinel.py` 只把一句 `build_prompt()` 交给 `dispatch-lane.sh`，
   TASK.md 里没有需求正文；worker 只好自己去找看板——而 `hermes` CLI 在 `-p` 非交互下撞审批墙
   （`This PowerShell command contains multiple operations. The following part requires approval`），
   于是死循环翻 `kanban.db`、Grep 卡号，391 秒后零产出被判 EMPTY（`t_cb5116ee` 两次熔断就是这个）。
2. **worker 不在卡目录干活**：`dispatch-lane.sh` 全程没有 `cd`，继承 cron/哨兵的 cwd；卡上的
   `--workspace dir:...` 被丢弃，claim 已解析出 `Workspace:` 也没人用。
3. **哨兵 rc 被吞成 0**：`sentinel_tick.py` 的 `subprocess.run` 缺 `stdin=`，cron 以关闭句柄跑即
   `[WinError 6] 句柄无效`，异常被 `except` 吞后 `return 0`，包装壳照 touch 全局心跳 → cron 显示 ok、
   该板哨兵实际已死（`report-changes-in-detail` 的 tick.log 682 行里 359 行 rc=1 与此交替）。

另有一个**次生 Bug 在修复过程中暴露**：TASK.md 用未加引号的 heredoc（`<<EOF`）写入，正文与静态约束里的
反引号被 bash 当命令替换**执行**——每轮派单都次生一次 `hermes`（无子命令 → 起 TUI →
`NoConsoleScreenBufferError` 整段 traceback）和 `A: command not found`，且卡正文带反引号即**任意命令注入**。

- `scripts/card-sentinel.py`：`build_prompt()` 把卡标题+正文拼进任务提示；`dispatch_card()` 新增
  `ws_kind` 参数（经 `WF_CARD_WORKSPACE_KIND` 传给车道）；`load_cards()` 改用 `loads_tolerant`，
  CLI 噪音落 stdout 不再让整轮 `EnvError exit 2`。
- `scripts/wf_common.py`：新增 `loads_tolerant(text)`——先 `json.loads`，失败再逐行、仅行首为 `[`/`{`
  处 `raw_decode`（不能从任意 `[` 起解析：`group/glm5.3-flash[1m]` 会被误读成 `[1]`）。
- `scripts/dispatch-lane.sh`：新增守卫③b——从 claim 输出取 `Workspace:` 覆盖 `project_dir`，
  **仅当 `WF_CARD_WORKSPACE_KIND` 为 dir/worktree 或该路径含 `.git`** 时生效（legacy scratch 卡的
  claim 目录是现建空目录，仍须沿用 caller 仓库根，否则 worker 必零产出）；目录不存在则 block+reclaim。
  claude 车道改为 `( cd "$project_dir" && claude -p ... --add-dir <TASK.md 所在临时目录> )`；
  TASK.md 改 `printf` 传值 + 引号 heredoc 写静态段，反引号不再展开。
- `scripts/sentinel_tick.py`：`subprocess.run` 补 `stdin=subprocess.DEVNULL`；异常分支 `return rc`
  （原来是 `return 0`，正是假绿制造机）。
- `scripts/kanban-watchdog.py`：自带 `_loads_tolerant`（不 import `wf_common`，因为 bootstrap 只单拷
  这一个文件到 `$HERMES_HOME/scripts/`，依赖同目录模块会 ImportError），board/assignees 两处解析同改。
- 测试：`tests/test_dispatch_guards.sh` 新增 **B0**（静态断言：不存在 `cat > "$task_md" <<EOF`、
  存在 `printf '# 任务`），两个测试脚本的卡号解析由 `awk '{print $2}'` 改为
  `grep -oE 't_[0-9a-f]{8}' | head -1`（hermes 噪音行会占 stdout 首行）；`.gitignore` 补 `logs/`。
- **实测（本机）**：`test_dispatch_guards.sh` **44 通过 / 0 失败**、`test_sentinel.sh`
  **14 通过 / 0 失败**、`test_card_check.py` 5/5。端到端冒烟板 `verify-smoke3-162723`：卡 `t_48089104`
  （`--workspace dir:` 指向临时 git 仓）→ worker 在**卡目录**追加 `smoke3-ok-162723`、提交 `8f105e5`、
  卡 `done`、verdict `produced`，**8 轮 / 33 秒**（改前同类卡跑 391 秒零产出）。
- **技能**：`skills/kanban-executor/SKILL.md` 回灌生效副本（1.1.16，700 行，比套件源 1.1.4 更新）
  并升 **1.1.17**，坑区新增 #26–#31（正文没进 worker / claim 工作目录判据 / CLI 噪音毒死 json.loads /
  rc 必须透传 / 禁止未加引号 heredoc / 网关 400 瞬时缺模型）。
- **未做（等授权）**：5 个项目 `.hermes/` 副本与 cron 未部署（芦哥「先不用部署，要确保把问题都解决了」）；
  重复哨兵 cron `2f26feabc9d6`(.sh，天天 WinError 6) 与 `11c65ff32657`(.py，正常) 仍在。

---

## v5.0-P14（2026-11-30）— update 技能补两条跑测试的坑（SKILL 1.5.2）

**背景**：本次例行「检查两个项目部署是否最新」后做套件自检，全量 `tests/run_tests.sh` 前台跑两次都被工具超时打断（`hermes` CLI 单次约 10s，注释里写的 2-4s 已不符合本机）；被打断的那一轮把测试板 `kit-p2-selftest-guards` 留成 `archived`，下一轮 B5 建卡拿到那张归档卡，`claim` 报 `cannot claim ... status=archived` 假红 2 条。

- `skills/hermes-workflow-update/SKILL.md` 升 **1.5.2**，坑区补一条：跑测试套件要后台跑并轮询日志；重跑前 `hermes kanban boards rm kit-p2-selftest-guards --delete`（默认 rm 只归档、卡片仍在，会毒化下一轮）；判断真假红只看 `═══ 结果：N 通过 / M 失败 ═══` 尾行，不要拿 grep 退出码当结论。
- 实测基线（本机，i7-10850H）：派单守卫 42 通过 / 0 失败（含 P13 新增 B4b）约 10 分钟；`test_card_check.py` 5/5；bootstrap 12、verify-deploy 13、deploy-prune 4 全通过。
---

## v5.0-P14（2026-11-30，续）— 部署镜像的 CHANGELOG 保真：局部段不再被旧措辞污染

**背景（真机事故）**：7 个项目批量更新到套件最新版后，每个项目 `CHANGELOG.md` 尾部都被追加了 5 行
**套件自己的历史措辞**（如「（v5.0 五角色入 deprecated/…」「真机实测（hljjt 板）：9 通过 / 0 失败」），
7 个项目这 5 行 md5 完全相同 —— 说明它们不是项目记录，而是 `deploy-one-project.sh` 步骤 1 的误判：
旧实现用 `comm -13 <(sort -u SRC/CHANGELOG.md) <(sort -u PROJ/.hermes/CHANGELOG.md)` 只按**行集合**比，
套件侧被改写过（措辞更新、行被删）的旧行不在新文件里 ⇒ 被当成「项目独有行」追加回去。

- **第二个缺陷（幂等性）**：上次部署自己追加的「## 项目局部记录（部署时保留）」段，下一轮会被再算一遍
  —— 实测连跑两次同一项目，段标题从 1 个变 2 个、条目层层叠加。
- **修法**：先 `awk` 按段标题把旧局部段与套件正文切开；再取套件 CHANGELOG 的**全部历史行**
  （`git -C "$SRC_N" log -p --format= -- CHANGELOG.md | sed -n 's/^[+-]//p' | sort -u`）做并集；
  最后 `comm -23 <正文+旧局部段行集合> <(cat SRC/CHANGELOG.md HIST | sort -u)` 才算真项目独有行。
  这样「套件写过又删掉的行」被历史集合吸收，只有真正项目自写的行会被保留，且只保留一次。
- **路径坑**：`git -C` 是原生程序，收不到 MSYS 形态的 `/d/...`（本机 path 转换关闭）——必须先
  `cygpath -m`（退化时用 `wf_common.native_path`）转成 `D:/...`，否则取不到历史行、过滤静默失效。
- **测试覆盖**：新增 `tests/test_deploy_changelog.sh`（C1 套件历史旧措辞不追加 / C2 真项目独有行保留且
  仅 1 次 / C3 连跑两次段标题仍为 1 / C4 最终内容=套件正文+1 行项目记录），已注册进
  `tests/run_tests.sh` 第 [11/11] 场景块。修复后重跑 7 个项目部署：项目独有行 = 0、
  `CHANGELOG.md` md5 与套件源全部一致、局部段数 0。
- **测试隔离修正**：`tests/test_dispatch_guards.sh` 的临时目录由固定 `$ROOT/.test-tmp/guards` 改为
  `mktemp -d` 每轮唯一。固定路径下「上一轮被杀的残留 dispatch-lane」会继续往同一份
  `fake-claude.calls` 追加，B11「claude 未被误调（车道隔离）」读到别的卡的
  `--agent cc-backend-developer` 记录而假红（实测：全量跑 40 通过 / 2 失败，单跑 42/0；
  改后全量稳定）。cleanup 同步改为整棵删除本轮 TMP 并顺手清旧固定路径残留。
- **V1 在项目级部署必然 FAIL 的缺口**：`scripts/verify-deploy.sh` 的 V1「仓库自检」直接跑
  `$REPO_ROOT/tests/run_tests.sh`，而 `tests/` 按设计不随项目部署 ⇒ 每个项目跑验收都固定
  「1 通过 / 9 失败」（rc=127），把真实缺口全部淹没。修法：文件不存在即 SKIP（与
  `--skip-repo-tests`、`RUN_TESTS_ACTIVE` 同语义）。`tests/test_verify_deploy.sh` 新增 T14 卡住该行为
  （14 通过）。实测 hljjt 项目验收 V1 由 ✗ 变 ○ SKIP。

---

## v5.0-P15（2026-11-30）— 项目侧落地复查：空局部段残留 + 哨兵全板补齐（SKILL 1.5.3）

**背景**：P14 之后把 7 个项目重新镜像到 `b4647ac`，发现项目 `CHANGELOG.md` 仍与套件源 md5 不等：
文件末尾留着 `---` + `## 项目局部记录（部署时保留）` + 一行套件历史标题。来源是 P14 之前那版
`deploy-one-project.sh` 按行集合差误判时写下的空段（新版脚本本身幂等，实测连跑两次 md5 稳定
在 `03d8dabf…`），属历史残留而非新缺陷。

- **清理口径**：先确认项目正文是套件正文的**前缀**（不丢项目记录）再整文件覆盖为套件源，
  复验 7 个项目 md5 全等于套件源、`grep -c 项目局部记录` = 0。SKILL 坑区已记录该表现与处置。
- **SKILL `hermes-workflow-update` 升 1.5.3**：补两条坑——①本机套件源已迁到
  `D:/MyCode/hermes-workflow-kit`，`F:` 盘整盘不存在，`deploy-one-project.sh` 漏传 `SRC` 会在第一步退出；
  ②上述「空局部段」残留的识别与处置。
- **7 个项目部署后能力验收全绿**：`scripts/verify-deploy.sh` 实测 7/7 都是 `9 通过 / 0 失败（SKIP 1）`
  （V1 因项目级无 `tests/` 转 SKIP）。补齐的动作：删 `cc-frontend-developer.md`（`~/.claude/agents`
  11→10，源在 `通用角色库/deprecated/`）、覆盖全局 watchdog 与 `$HH/skills/devops/kanban-executor`、
  为 7 个板各生成 `$HERMES_HOME/scripts/sentinel-<板>.sh` 包壳并挂 `every 5m` cron、
  新建 `ys-beichun` 与 `jt-business-partner-mcp` 两块看板。`bootstrap-machine.sh --check` 现报 `OK=13 WARN=0 FAIL=0`。
- **V4 换行符假红修复 + 判据加严**：全局 `kanban-executor` 副本是 CRLF、套件源是 LF，同一份内容
  却让 V4 报 ✗。只看 `version:` 又会漏判「同版号但内容漂移」。新判据 = watchdog md5 相同 **且**
  SKILL `version:` 相同 **且** 去掉 `\r` 后的 md5 相同；`tests/test_verify_deploy.sh` 增 T15/T16
  （CRLF 副本必须判 ✓；同版本追加内容必须判 ✗），16 通过。7 项目重跑验收因此回到 9/0。
- **全局 `kanban-executor` 的实测补录回流套件源**：`$HH` 那份 1.1.4 里有 9 条「巡检/收口自我约束」
  （归档必须先留评论、归档单向门、不得把「用户已拍板」当授权、证据落 scratch 外、报告数字各自独立核、
  `core.autocrlf` 下入库内容比对口径、cron 报告小时级时差、哨兵心跳真假、`kanban comment` 无 `-f`），
  此前只存在全局副本里；已并入 `skills/kanban-executor/SKILL.md`（1.1.3→1.1.4）后再部署到 7 个项目。

---

## v5.0-P13（2026-11-29）— 产出指纹补内容维度：脏文件改内容不再漏检

**背景（真机事故）**：T-GZWHEADER-DEV-1-R2 返修卡，工人只改了两行断言，卡被判定器判成
零产出 block。根因：`scripts/card_check.py` 的 `_fingerprint()` 只对 `git status --porcelain`
的**状态行**取 md5，不含文件内容——「本来就是未跟踪 `??` 的新文件被工人改了内容」「本来就是
`M` 的脏文件被工人再改一次」两种情况下状态行一字不变 ⇒ 指纹不变 ⇒ 判 EMPTY，真干活的卡被
误杀。

- **修法**：指纹改为 `md5(sorted(status 行 + "blob<sha>" 内容行))`。脏文件清单来自
  `git ls-files -m -o --exclude-standard -z`（实测 `git diff HEAD` 对纯未跟踪文件返回空，
  不能用）；已删除路径跳过（`git hash-object` 对缺失文件 rc=128，删除本身由状态行 ` D` 覆盖）；
  逐个 `git hash-object`（不用 `--stdin-paths`：任一文件缺失会先吐半截结果再 fatal）。
- **失败兜底不 fail-open**：`ls-files` 或任一 `hash-object` 失败时，指纹退化为纯状态行
  （旧行为），verdict 说明文本带一句降级提示；`git` 完全不可用维持 `none` 语义。判定顺序、
  退出码语义、snapshot/verdict 单一指纹实现契约（硬约束 2）一律不变。
- **测试覆盖**：`tests/test_dispatch_guards.sh` 新增 **B4b**（派单前造未跟踪脏文件，
  假执行器新增 `dirty` 模式只改其内容）——修前实测失败（RC=1 + 卡 blocked，指纹盲区复现），
  修后通过（RC=0 + done + produced）。另新建 `tests/test_card_check.py` 单元覆盖
  未跟踪改内容 / 脏文件再改 / 删除不炸 / 无改动稳定 / 非 git 目录降级 五种场景。
- 不改 `scripts/dispatch-lane.sh`（与各项目副本已实质漂移，同步由 Hermes 统一做）。

---

## v5.0-P12（2026-11-28）— 任务卡书写契约：验证型卡的校验关键词必须进标题

**背景（真机现象）**：只读/验证型卡若标题不含校验关键词（如《XX 任务卡书写契约修补》），正文里写满
"验收/只读/对照实验"也无效——`scripts/card_check.py` 硬约束 1 规定验证型判定**只匹配卡标题**
（`Task <id>: <标题>` 行），正文关键词一律不参与（修复卡正文天然含"验收/只读"，连正文一起匹配会把
修复卡误判成验证型卡 → 放过零产出假 done）。于是这类卡零产出时按普通开发卡判 EMPTY → 卡 block：
守卫按设计 fail-closed，行为正确，但写卡方不知规则，误以为正文写了关键词就生效。

- 规则落进 `Hermes模板库/04_任务卡模板.md`（§一 末新增"验证型卡标题规则"提示块 + 标题字段指引 +
  拆解检查表新项）：验证型/只读/巡检/验收类卡必须把校验关键词写进**标题**；关键词只认
  `DEFAULT_VERIFY_KEYWORDS` 表（`验收,巡检,复核,盘点,闭环,演练,审计,只读,排查,对照实验`，
  `WF_VERIFY_KEYWORDS` 可覆盖），禁止自创"只读检查""无需产出"等校验器不认的标记——写了等于没写；
  附正反例。`[只读]` 的方括号只是书写惯例，判定是标题子串匹配，关键词两字出现即可。
- `tests/test_dispatch_guards.sh` B5：验证型卡标题由"验收类卡"改为 `B5 只读巡检卡[只读]（验证型零产出放行）`，
  显式对齐新契约——标题命中关键词时零产出 skip→done 的覆盖保持；B4 普通开发卡零产出仍 EMPTY→block
  的覆盖原样保留，产出校验未放宽。
- 不改 `scripts/card_check.py` / `scripts/dispatch-lane.sh`：判定器行为本就正确（标题匹配是防假 done
  的硬约束），本次修补的是书写契约的文档与测试对齐。

---

## v5.0-P11.3（2026-11-24）— 运行时全局件双向收敛：update 1.5.0/部署 2.0.2 回灌套件

**背景**：jt-dream-database 例行「检查全流程是否最新」时发现项目 `.hermes/` 镜像与套件已逐字节一致（v5.0-P11.2、c13eee9、bootstrap `OK=13`），但**运行时全局副本**（`$HERMES_HOME/skills/devops/*`）三个技能分叉，且是**双向**的：`hermes-workflow-update` 全局 1.5.0 超前套件 1.4.0（多出「只读核查是否最新」整节 + 0 字节心跳/全局 scripts 计数两条坑）、`hermes-workflow-deploy` 全局 2.0.2 超前套件 2.0.1（多出 §2.1 补板哨兵 + 角色数改通用写法）、`project-workflow` 全局 1.0.0 落后套件 1.0.1（缺 `references/`）。

- **回灌**：`skills/hermes-workflow-update/SKILL.md` 取全局 1.5.0 为底，修正三处陈旧口径（`cc-*.md` 11 → **10**）后升 **1.5.1**；`skills/hermes-workflow-deploy/SKILL.md` 取全局 2.0.2（角色数改 `角色=N 废弃=M`，不再写死 11/5）。
- **自指断链修正**：`skills/hermes-workflow-deploy/SKILL.md` 升 **2.0.3** —— 全局 2.0.2 带进的那条「不要裸写相对 $HERMES_HOME 的路径」自身就裸写了该路径，`check-references.py` 报 L131 行断链；改成不带字面路径的表述后引用完整性全绿。
- **下发**：`deploy-one-project.sh` 用套件版（带 `config/wf.env` 保护 + `-x __pycache__/*.pyc` 排除，全局副本是 10-23 的旧版，`--prune` 会误删 `wf.env`）；`project-workflow` 1.0.1 + `references/web-admin-restructure-impact-checklist.md` 覆盖全局 1.0.0。
- **教训**：只按「全局一定旧」的假设同步，会用套件旧版覆盖掉全局独有的整节内容；顺序必须是「先比文件清单 → 全局独有内容回灌套件 → 再单向下发」。
- 双向备份落在 `$TMPDIR/sync-P11.3/`（六个目录：update/deploy/project-workflow 各全局与套件版）。

---

## v5.0-P11.2（2026-11-23）— bootstrap 的 watchdog md5 假报警：反斜杠路径比对修正

**背景（真机收口时发现）**：`bootstrap-machine.sh --check` 在全局 watchdog 与仓库副本**已同字节**时仍报
`WARN 全局 watchdog 与仓库副本 md5 不一致（旧版）`，于是 `--apply` 每次都白备份一份 `.bak` 再覆盖。
根因：`md5sum` 是原生程序，路径未过 `to_native`，反斜杠 Windows 路径被 MSYS coreutils 判定为「含特殊字符」，
整行加前缀 `\` 并转义文件名，`cut -d' ' -f1` 拿到的是 `\<hash>` 而不是 hash → 恒不等。
`scripts/verify-deploy.sh:220` 早有同类修复（V4 用 `to_native`），bootstrap 侧漏了。

- `scripts/bootstrap-machine.sh`：新增 `_md5()`（`to_native` + `cut` + `tr -d '\r'` + `sed 's/^\\//'`），
  探测（原 `:175`）、apply 的 watchdog（原 `:357`）与技能副本（原 `:376`）三处比对改用它；空 hash 不再判一致（防"读不到"假绿）。
- 技能副本备份改落 `$HERMES_HOME/.skill-backups/`（原 `mv` 成 `$HERMES_HOME/skills/devops/kanban-executor.bak.<ts>`，
  会被技能发现当成一个新技能 → 与正本同名歧义、索引翻倍；真机曾多出 `devops/kanban-executor.bak.20261123-165751`）。
- `tests/test_bootstrap.sh`：**T7** 同字节 watchdog 放进**反斜杠形态**的 `HERMES_HOME` 必须判一致；
  **T8** 旧技能副本必须备份到 `skills/` 之外且正本被更新；断言总数 10 → 12。
- 真机效果：jt-dream-database 的 `bootstrap --check` 从 `OK=12 WARN=1` 变为 `OK=13 WARN=0 FAIL=0`；
  全局 `skills/` 下残留的 `.bak` 目录已挪进 `.skill-backups/`（`skills/` 下 bak 计数归零）。
- `skills/hermes-workflow-deploy/SKILL.md` §4 换机失败对照表补两行：md5 假报警（`_md5`）与备份落错位置导致的技能列表污染。

---

## v5.0-P11.1（2026-11-23）— cx- 车道 Windows 沙箱修正：可写根收成单根

**背景（首张 cx- 试单实测）**：`KsSnapshotRefresh_Form` 布局卡首次派给 Codex，工人在
`-s workspace-write` 下**跑不了任何 shell 命令**——读文件与 `apply_patch` 正常，但
`exec_command` 每次都返回
`UnsupportedOperation("windows unelevated restricted-token sandbox cannot enforce split writable root sets directly; refusing to run unsandboxed")`，
导致 `git status` / `dotnet build` 全废，只会反复重试到超时（实测 4 分钟零改动，卡被迫 block）。
根因：`workspace-write` 的默认可写根集是 `[workdir, /tmp, $TMPDIR]` **三个根**，
Windows 非提权 restricted-token 沙箱不支持「split writable root sets」。

- **修法**：`scripts/dispatch-lane.sh` 的 codex 分支在 `WF_CODEX_SANDBOX=workspace-write` 时固定追加
  `-c sandbox_workspace_write.exclude_slash_tmp=true` 与
  `-c sandbox_workspace_write.exclude_tmpdir_env_var=true`，把可写根收成只有 workdir 的单根。
  实测（同机同时段）：收单根后 `exec_command` 正常、`git rev-parse` 与文件写入均通过。
  隔离反而更紧——写入被锁在项目目录内，守卫⑥的 git 快照判定不受影响。
- 为什么不换 `danger-full-access`：那会取消沙箱，改动可落到仓库外，守卫⑥的产出判定失去基准。
- 文档：`Hermes_制度层.md` §6.8 执行命令行 + 新增「Windows 沙箱硬前提」段；
  `config/wf.env.example` 的 `WF_CODEX_SANDBOX` 处补同一段警示。
- 测试：`tests/test_dispatch_guards.sh` B11 新增断言（两个 `-c` 必须出现在 codex 调用参数里）。

---

## v5.0-P11（2026-11-23）— 双车道：`cc-`（Claude Code）/ `cx-`（Codex），前端域整体移交 Codex

**背景**：前端域（HTML/CSS/JS、Vue 前端脚本、WinForm 界面布局）此前没有独占执行体，`cc-frontend-developer`
与 `cc-backend-developer`/`cc-fullstack-developer` 三头重叠；同时 Codex 侧「名义有、实际不通」——
`scripts/agent-bridge.sh:293` 调 `codex --quiet`（codex-cli 0.171.0 已无该参数）且 role 只进日志不生效。
按「一个执行体一个域」收口：新增 Codex 车道，前端域整体迁走，cc 车道只留业务域。

- **车道 = assignee 前缀**（不新增字段）：`cc-*` → Claude Code，`cx-*` → Codex；哨兵本就靠前缀过滤，
  前缀是防网关抢单的唯一手段。`scripts/card-sentinel.py` `DEFAULT_AGENT_PREFIX = "cc-,cx-"`，
  `WF_AGENT_PREFIX` 支持逗号多前缀（`startswith(tuple)`，空值回退默认，防 `startswith(())` 恒 False 静默全 SKIP）
- `scripts/dispatch-lane.sh`：`main()` 按 assignee 前缀定车道（用内置前缀判定，不依赖 `wf.env`）；
  守卫①~⑥、快照三态校验、claim/block/complete 回写两车道共用。codex 分支执行
  `codex exec -s "$WF_CODEX_SANDBOX" -C "$(py_native_path "$project_dir")" - < TASK.md`
  （stdin 喂卡避开 4KB 内联；**不传 `-m`/`-c model=`**，模型由用户 `~/.codex/config.toml` 决定；
  `codex exec` 非交互、无审批弹窗，故沙箱即权限边界，默认 `workspace-write`）；缺 `CODEX_BIN` 时 block 卡
- `config/wf.env.example`：`WF_AGENT_PREFIX=cc-,cx-`、`CODEX_BIN=`、`WF_CODEX_SANDBOX=workspace-write`
- 角色库：`frontend-developer` 由 `通用角色库/` 顶层移入 `通用角色库/deprecated/frontend-developer.md`
  （在用 11 → **10**，废弃 5 → 6）；
  `通用角色库说明.md`、`Hermes_制度层.md` §二/§八 同步；新增 **§6.8 双车道**（文件域对照、WinForm 分层
  三条：`cx-*` 只管 `*.Designer.cs` 控件树/Anchor/Dock/尺寸/字体颜色/Tab 顺序 + `*.resx` + 纯视觉，
  `cc-*` 管 `*Form.cs` 事件/校验/取数/业务与 Service/SQL，控件改名改类型属跨域须同卡或串行）
- **数量不再写死**：`scripts/verify-deploy.sh` V3/V5、`scripts/bootstrap-machine.sh` 的 agents 计数
  改为以 `通用角色库/` 顶层角色数为真值（角色库升降级时不必再改校验）
- 测试：`tests/test_dispatch_guards.sh` 新增 **B11**（假 codex 替身：断言被调、参数含
  `exec -s workspace-write` 且以 ` -` 结尾、不含 `--agent`、stdin 收到 TASK.md、claude 调用日志为空、卡 done）；
  `tests/test_sentinel.sh` 新增 **S2b**（`cx-` 卡进 `WOULD_DISPATCH`，验多前缀过滤）

---

## v5.0-P10（2026-10-23）— 技能双向漂移回并 + `--prune` 静默零删除修复

**背景**：6 个已部署项目 `.hermes/` 与仓库 HEAD 逐文件一致，但全局技能副本（`$HERMES_HOME/skills/`，
Hermes 实际加载的那份）与仓库双向漂移——仓库领先（`kanban-executor` §0 建卡硬闸门、哨兵状态路径、
cron 两条硬约束、归档消音、手动批次推进模式）的同时，全局副本也攒了没回并的实战经验。按「仓库为唯一
事实源，全局件要么与仓库同源、要么只差路径形态」收口：

- `skills/kanban-executor` 1.1.1 → **1.1.2**：回并全局副本三段——铁律 1「建新板不要 `--switch`」
  （会把全局 `current` 指针改走，别的项目巡检静默盯错板）、§1「补派/认领前必须先查外部执行者进程」
  （`tasklist`/`wmic` 命令行比对卡体，lane 卡不进脚本指纹，误派只可能来自 agent 判断；含 T-TM-4/T-TM-7
  两轮误报教训）、「兜底运维」两条（watchdog cron 必须钉死 `--board`；看板排空后 `pause` 而非 `remove`）
- `skills/project-workflow` 1.0.0 → **1.0.1**：回并 S2 五条（用户给定章节结构优先 / 每条「现状如此」带
  `文件:行号` / `<占位符>` 先去仓库求证、查不到的集中成末尾一张表 / 一轮只交付一个阶段 + `Z-xx`/`Q-xx`
  决策队列 / 「逐项处理」关联面连「本项目没有」也列出并附证伪 grep）、S5「用户催进度时的回应姿势」
  （不许「我先查一下」空回）；`references/web-admin-restructure-impact-checklist.md`（原只存在于全局副本）
  收入仓库并接线
- `skills/agent-bridge` 1.0.0 → **1.0.1**：回并「收割器 B 方案」补充说明、脚本三处副本同步提醒、
  `AGENT_BRIDGE_TASK_BASE` 探针必须喂 Windows 原生路径的坑（喂 `/c/...` 时 watchdog 静默跳过整个
  bridge 段，只剩 `BOARD` 一行）、新增「派发前必须去重（claude-bg 双写事故）」整节——`claude-bg` 不幂等、
  `--task-id` 与派发文件对不上会双写同一批文件、按父命令行精确认领 claude.exe（不数进程总数）、
  误起两进程时只杀后起的
- `skills/hermes-workflow-update/scripts/deploy-one-project.sh`：`--prune` 的陈旧文件删除链 `sed -n` 缺 `p`
  标志 → 正则匹配到却零输出，**报「有陈旧」但一个都不删**（实测复现：ASCII 最小夹具先证伪语法，再怀疑中文路径）
- 口径：项目级部署副本与全局副本的**路径形态按设计不同**（项目 `.hermes/...` vs 全局 `~/.hermes/...`、
  角色库 `~/.claude/agents/`），回并时只搬内容不搬路径；两列 `diff` 校验时这类差异属预期噪声

---

## v5.0-P9（2026-10-23）— 部署后能力验收脚本

- 新增 `scripts/verify-deploy.sh`：部署后一条命令跑完 V1..V10（`--smoke` 追加 V11 端到端冒烟）——
  仓库自检、bootstrap 接线 `FAIL=0`、11 个 `cc-*.md` 角色、全局件 md5 + `kanban-executor` version 一致、
  项目 `.hermes/` 资产（五目录 + 制度层 + USAGE + 角色库 11/deprecated 5）、板名一致、看板存在、
  哨兵 cron、哨兵真跑 rc=0（tick.log 末行）、watchdog 无 `SENTINEL_DEAD`；每条 FAIL 带可粘贴修法，
  末尾 `═══ 验收：N 通过 / M 失败 ══`，有 FAIL 退 1。支持 `HERMES_BIN`/`CC_AGENTS_DIR`/`HERMES_HOME`
  测试钩子（与 bootstrap-machine.sh 同款约定）
- `--smoke`：plan-only 冒烟——在**一次性临时板 `verify-smoke-<pid>`** 上建 `[SMOKE]` 卡
  （assignee `cc-backend-developer`）→ 跑哨兵 `card-sentinel.py --board <临时板> --dry-run`
  （**只打印计划，不写 state、不调派单器、不动卡**）→ 断言计划里能看到该卡 → 归档卡 → 删临时板；
  EXIT trap 保证无论成败都把卡和板都清理掉。用临时板的原因：目标板挂着活的哨兵 cron（每 5 分钟一跳），
  建卡→归档的窗口会被真派单；临时板没有任何 cron 订阅，天然安全。
  **绝不用真 tick**：真 tick 会把 `[SMOKE]` 当正常卡派给 `dispatch-lane.sh`，真的拉起 claude lane
  （既烧 token 又可能改项目文件）——本机实测踩过一次，已 kill 并回退
- 新增 `--skip-watchdog`：跳过 V10（与 `--skip-repo-tests` 同语义，只标 SKIP 不算失败），
  供 fixture / 无 cron 的沙箱环境用
- 真机实测（hljjt 板）：带 `--smoke` **`10 通过 / 0 失败`（V1 SKIP）**；首跑还抓出一处真实漂移
  （全局 `kanban-executor` 1.1.1 未回并仓库，已并入 `b8cbd2c`）
- **测试已入库**：`tests/test_verify_deploy.sh`（**13 条断言**；V1–V9 动态、V11 静态），
  已注册进 `tests/run_tests.sh` 容错注册块。设计要点：动态用例只跑 V1–V9（全部带
  `--skip-repo-tests --skip-watchdog`、不传 `--smoke`），V10 要真 watchdog + 真心跳、
  V11 要真哨兵读真板，fixture 伪造注定不稳，改为静态断言卡接线（T11 改计数式，
  `TOTAL("$HERMES_EXE" 行) - GUARD([[-z 守卫]) == TIMED(timeout 30 调用)`，修掉旧
  逐行解析把续行/守卫都算调用的 13 处误报）；全量 < 60s
- `--smoke` 的 V11 冒烟改用**一次性临时板** `verify-smoke-<pid>`：目标板有活哨兵 cron，
  「建卡→归档」窗口会被 cron 当真卡派单（本机实测拉起过 claude lane）；临时板无 cron
  订阅天然安全，且 `--dry-run` 跑在临时板上断言无歧义
- 新增 `--skip-watchdog`：跳过 V10 watchdog 死信检查（标 SKIP 不算失败，口径与
  `--skip-repo-tests` 一致），fixture/无 cron 环境用
- 已知硬约束（脚本内已处理）：所有外部 CLI 调用加 `timeout 30` + `</dev/null`（不重定向 stdin 时
  `hermes` 在非 tty 下会等输入永久挂死，实测挂过 45 分钟）；`RUN_TESTS_ACTIVE` 非空时 V1 自动 SKIP
  （否则 `run_tests.sh → test_verify_deploy → V1 → run_tests.sh` 递归）
- 文档接线：`DEPLOY.md` §八换机检查单第 7 步改为统一跑 verify-deploy.sh（原手工核对项保留为
  「脚本不过时怎么手工查」对照表）、`USAGE.md` §六加「部署后验收：一条命令」、
  `skills/hermes-workflow-deploy/SKILL.md` §3 验收四件套改为先跑脚本再按 §4 对照表修、README 目录表补一行
- 来源：方案 `EVOLUTION_v5.0_方案.md` P9（部署后能力验收）

---

## v5.0-P8（2026-10-23）— 部署/更新技能入库并改写成 agent runbook

- `skills/hermes-workflow-deploy/`（2.0.0，重写）：从全局 profile 收进仓库并改写成 agent 可直接执行的
  runbook——§0 一条命令起步（`bootstrap-machine.sh` 探测/落地）→ §1 v5.0 五条硬事实（claude ≥ 2.1.300、
  11 个 `cc-*.md`、`cron create` 位置参数 + `--script` 只认 `$HERMES_HOME/scripts/`、包装壳补全局心跳、
  原生程序路径必须 `C:/x/y`）→ §2 六步部署顺序 → §3 验收四件套 → §4 换机失败对照表 → §5 回滚
- `skills/hermes-workflow-update/`（1.3.0 → 1.4.0）：整份搬进仓库（含 `skills/hermes-workflow-update/scripts/deploy-one-project.sh`），
  增量：更新后必跑 `bootstrap-machine.sh --check` 自检接线（脚本见仓库 scripts/，P7 交付）；明确 tar 镜像不会删已移除文件
  （v5.0 五角色入 `deprecated/`，需 `--prune` 逐文件 `rm -f` 顶层副本）；改动处以 `<!-- v5.0-P8 -->` 标记
- 两技能互指（deploy ↔ update），并均指向仓库 `DEPLOY.md` 作细节源；README 技能表补两行

---


## v5.0-P7（2026-10-23）— 换机可部署（bootstrap + 文档接线修正）

- 新增 `scripts/bootstrap-machine.sh`：探测本机（python/hermes CLI/agents 目录/cron 接线）并幂等
  落地 wf.env、11 角色、全局件、看板、哨兵 cron；默认只探测，`--apply` 才落盘，
  `--with-cron` 才建哨兵 cron，`--check` 无项目全局自检；`tests/test_bootstrap.sh` 注册进回归
- 本轮修掉三处文档接线缺陷（均会导致部署后哨兵静默不干活）：
  - `USAGE.md` §六（及 `README.md` 同款）：哨兵 cron 命令写的是不存在的
    `hermes cron add ... --every 5m` —— 实际 CLI 是 `hermes cron create`，schedule 是位置参数
    （没有 `--every`），`--script` 只认 `$HERMES_HOME/scripts/` 下的文件名；并补上「包装壳必须放
    `$HERMES_HOME/scripts/`」与「tick 成功后 touch `$HERMES_HOME/logs/sentinel_state.json` 作全局心跳，
    否则全局 watchdog 每轮误报 SENTINEL_DEAD」两条
  - `DEPLOY.md`：角色库数量两处 16 → **11**（v5.0 起 5 个 C 级角色已移入 `deprecated/`，P4 忘了改这里）
  - `DEPLOY.md` §四：watchdog cron 参数写的是 `--monitor`（CLI 实测无此参数，只有 `--monitor-script`）
- `DEPLOY.md` §四补两条部署步骤（建看板：`<slug>` 必须等于项目 `wf.env` 的 `WF_BOARD`，否则哨兵每轮
  `total_ready=0` 永不派单；拷全局技能副本 `skills/kanban-executor/` → `$HERMES_HOME/skills/devops/`，
  只拷项目 `.hermes/` 不生效）
- `DEPLOY.md` 新增「八、换机检查单」：git clone → 探测 → `--apply` → `--with-cron` → 手建巡检 cron →
  手动 tick 一轮 → watchdog 无 `SENTINEL_DEAD`，共 7 步，每步附期望输出
- 来源：方案 `EVOLUTION_v5.0_方案.md` P7（换机可部署收尾）

---

AD
## v5.0-P6（2026-10-23）— 派单器真加载角色 + 权限模式

背景：P2 起派单器只把 assignee 写进 TASK.md 文本（① 角色没真加载，worker 拿不到 cc-* 的
系统提示词，派出去的是"裸 claude"）；且只有 `--allowedTools` 没有 `--permission-mode`
（② 缺权限模式时 worker 写文件会在权限墙上等待/被拒，历史实测表现为 **exit=0 但零产出**
的假成功——守卫⑥能兜住，但代价是卡被 block、白烧一轮）。P4 已把 11 个角色装成
`~/.claude/agents/cc-*.md`，本笔接通最后一公里：`claude -p --agent <assignee>` 真加载。

判定顺序（`scripts/dispatch-lane.sh`，存在才传，不存在/为空/关闭都留痕一行
「角色加载：…」）：

1. `WF_CLAUDE_AGENT_ENABLE=0`（缺省 1）→ 不传 `--agent`，日志「关闭」
2. 卡上没有 assignee → 不传，日志「跳过（卡上没有 assignee）」
3. `~/.claude/agents/<assignee>.md` 存在 → 传 `--agent <assignee>`，日志「--agent x」
4. 文件不存在 → **不传**（claude 对不存在的 --agent 直接报错退出，比没加载角色更糟），
   日志「跳过（…不存在，请先跑 scripts/install-claude-agents.sh）」

- 权限模式：新键 `WF_CLAUDE_PERMISSION_MODE`（缺省 `acceptEdits`），传
  `--permission-mode <v>`（位置在 `--output-format json` 之前）；值 `off` 不传
- agents 目录可覆盖：新键 `WF_CLAUDE_AGENTS_DIR`（缺省 `~/.claude/agents`，仅本地
  存在性判断用，不传给原生程序）
- 测试：`tests/test_dispatch_guards.sh` 6→10 分支（B7 角色存在→参数含 `--agent`+
  `--permission-mode acceptEdits` / B8 角色缺失→不传 `--agent` 且卡仍正常 done /
  B9 `ENABLE=0`→不传 / B10 `PERMISSION_MODE=off`→不传）；原有 17 断言未动
- 文档：`config/wf.env.example` 加 3 键（各带关闭办法）、`README.md` 目录表补
  dispatch-lane.sh 行与"按 assignee 真加载"
- 来源：方案 `EVOLUTION_v5.0_方案.md` P6（P4 遗留的两处「接口预留」闭环；状态机未动，
  六道守卫判定与顺序红线未动）

---

## v5.0-P5（2026-10-22）— 收尾与回归防线

- 回归注册补齐 `tests/run_tests.sh` 的容错块：`test_sentinel.sh` / `test_watchdog_signals.sh` /
  `test_install_agents.sh` 三个新测试按文件存在性注册（别的分支并行交付时缺失只跳过、不误红）
- **期望值同步**（历史上「加脚本忘改期望值」造成过假红）：角色库计数断言 16 → **11**（v5.0 起 5 个
  C 级角色移入 `通用角色库/deprecated/`）；`roles --json` 断言文案同步
- `USAGE.md` 新增「六、哨兵模式」：装 → 配 `wf.env` → 挂 cron → 建卡四步 + 三张「看哪里就知道它在不在干活」
  的表（`logs/tick.log` 时间戳断层 / `sentinel_state.json` mtime / watchdog 信号）；§五 委派姿势同步为四种
- `README.md` 目录表补 `scripts/install-claude-agents.sh`
- 来源：方案 `EVOLUTION_v5.0_方案.md` P5（③ 迁移手册的「回归防线」缺口）+ P4 遗留的注册项

## v5.0-P4（2026-10-22）— 角色装成 CC agent（不是 Hermes profile）

- 新增 `scripts/install-claude-agents.sh`：把 `通用角色库/*.md` 装到 `~/.claude/agents/<prefix><name>.md`，
  幂等（内容 hash 比对：same 跳过 / 不同 UPDATE / 缺的 INSTALL）、`--dry-run` / `--dir` / `--prefix` / `--only`；
  **文件名与 frontmatter `name:` 同步改写**（CC 按 name 匹配，不同名等于装了调不到）；跳过 `deprecated/`
- `scripts/sync-roles-to-profiles.sh` 标 **DEPRECATED**（只加声明 + 运行时 stderr 提示，逻辑不动）：
  装成 Hermes profile 会让 kanban 的 `profile_exists` 闸门对这些名字变真，网关 dispatcher 抢单把卡
  spawn 成 Hermes worker，与 cc- 哨兵双跑同一张卡
- 5 个 C 级角色 `git mv` 到 `通用角色库/deprecated/`（`project-manager` 抢建卡职责 / `loop-operator`
  与 watchdog 重叠 / `planner` 替主会话拍决策 / `tdd-guide` 与验收门重复 / `docs-writer` 与模板库重复）
- `Hermes_制度层.md`：§6.1 三种委派姿势 → **四种**（哨兵升默认）；§八 标题与口径改「11 角色在用」，
  §8.1 纠正「角色不是 Hermes profile」并写明 Agent 工具派发会因权限弹窗卡死的硬事实，§8.4 部署命令改
  `install-claude-agents.sh`
- `DEPLOY.md` 新增部署前置检查四条（`claude --version` ≥2.1.300 / agents 目录基线计数 / `AGENT_TEAMS` /
  项目级 `.claude/settings.json`），每条附「为什么要查」
- 来源：方案 `EVOLUTION_v5.0_方案.md` P4（① agents-and-commands.md + ③ 迁移手册的角色章节）
- 验证：`test_install_agents.sh` 7 断言全过；真实 `~/.claude/agents` 187 → 187（零污染）；引用完整性全绿

## v5.0-P3（2026-10-22）— 哨兵可观测（watchdog 新信号 + 技能口径修正）

- 新信号 2 个：watchdog 增 `ASSIGNEE_DRIFT <tid> <assignee|empty>`（ready 卡 assignee 为空 /
  非 `cc-` 前缀 / 真实 Hermes profile 名 —— 防网关内置 dispatcher 抢单与 cc- 哨兵双写同一张卡）
  与 `SENTINEL_DEAD <no-state|age=Ns>`（sentinel_state.json 缺失或超 900 秒未 touch —— 防哨兵
  僵死卡挂 20 小时无人知的历史事故重演）；`--json` 契约不变，既有 7 类信号语义未动
- 哨兵接线建议：cron `hermes cron add "cd <repo> && python scripts/sentinel_tick.py" --every 5m`；
  技能口径修正：`--initial-status running` 不能替代 `claim`（会被 `reconcile_orphaned_running`
  60 秒内打回 ready）、「哨兵负责派，agent 只验收」、排错表补 `SENTINEL_DEAD no-state` 处置
- 已知限制：Windows 上 `taskkill //PID` 不可靠，杀哨兵进程用 `hermes` 自带命令或任务管理器；
  哨兵本体（`scripts/card-sentinel.py` / `sentinel_tick.py`）在 P3A 并行交付，本分支只做
  watchdog 侧信号与文档

---

## v5.0-P2（2026-10-22）— 派单器（守卫硬实现 + 三态产出校验）

背景：kit 过去的派单是"会话里手工敲 `claude -p`"，三个实测问题——①派单不收尾（工人零产出被当完成，
改动只躺工作区、被下一个 worker 覆盖）；②`hermes kanban claim` 静默失败无人知（工人在跑、看板显示
todo、卡被再派一次，两个 worker 写同一份文件）；③角色定义从未真正加载（只写进 TASK.md 文本）。
本笔把①②从文字规则变成代码（六道守卫 + 三态产出校验判定器），③只做接口预留（P4 切 `claude --agent`）。

| # | 改动 | 落点 |
|---|------|------|
| 1 | 新增 Python 公共层：`load_config`（wf.env 解析，环境变量 > wf.env > default）/ `native_path`（MSYS `/c/xx` → `C:/xx`，git-bash 路径传原生 python 曾 chdir 失败）/ `find_hermes`（WF_HERMES → which → 裸名兜底），同一个量只有一处实现 | `scripts/wf_common.py`（新增） |
| 2 | 新增产出校验判定器：`snapshot` 子命令输出 `HEAD sha\t工作区指纹`（md5 of sorted porcelain 行），`verdict` 子命令按固定顺序判定三态（SKIP_PRODUCE_CHECK→非 git→HEAD 变→指纹变→标题命中验证型关键词→取不到卡内容按有风险→EMPTY）；三条硬约束：验证型卡只匹配标题禁配正文 / 快照必须 Python 统一生成 bash 只透传（bash CRLF、Python LF 曾致指纹永不相同守卫失效）/ 异常退出不许静默 fail-open | `scripts/card_check.py`（新增） |
| 3 | 新增派单器 `dispatch-lane.sh`：六道守卫（①全程显式 --board 防 current 指针漂移串板 ②claim 前查 running 状态防 dispatcher+手动双写 ③claim 后复核状态防静默失败再派 ④派单前快照/native_path 归一/取不到显式降级 ⑤WF_CLAUDE_ARGS 默认逗号分隔工具白名单+CLAUDE_CODE_MAX_OUTPUT_TOKENS=32000 防 2048 截断 ⑥三态收尾 produced=complete / EMPTY=block+两次快照评论 / skip=complete / 判定器异常=显式降级 skip+留痕 / worker 非零退出=block+透传码）；工人名自动补 WF_AGENT_PREFIX 前缀 | `scripts/dispatch-lane.sh`（新增） |
| 4 | `cmd_claude` 改单一派单入口：新增 `--board`/`--card` 可选参数，带 `--card` 时转调 dispatch-lane.sh（认领→执行→收尾全链路），无 `--card` 保持旧的纯执行模式不破坏现有调用；**禁止**第二条独立派单路径 | `scripts/agent-bridge.sh` |
| 5 | 新增派单器配置样例（18 键全注释：WF_BOARD/WF_REPO 必填、WF_AGENT_PREFIX=cc- 防抢单、P3 哨兵键位预落、WF_CLAUDE_ARGS 逗号分隔、WF_VERIFY_KEYWORDS 十关键词） | `config/wf.env.example`（新增） |
| 6 | 新增守卫测试（假执行器替身 claude，记录调用 + 按场景 commit/fail7，覆盖 6 分支：running 拒派=3 且执行器零调用 / 父卡未完成=3 / 真产出=0 done 摘要含 produced / 零产出=1 blocked 评论含两次快照 / 验证型零产出=0 done / worker exit=7 透传码 blocked）；一次性看板自建自清 | `tests/test_dispatch_guards.sh`（新增） |
| 7 | 测试集注册守卫用例为第 10 段（标题编号统一为 [x/10]），断言 6 分支全过 | `tests/run_tests.sh` |
| 8 | 目录表补 3 个新脚本 + wf.env.example | `README.md` |

未做项（后续卡）：P3 哨兵（消费 WF_MAX_CONCURRENT/WF_POLL_SECONDS 等键位）、P4 `claude --agent` 原生角色加载
（当前 `~/.claude/agents/` 还没有 `cc-*` profile，角色名仍只写 TASK.md 文本）。

---

## v4.5.3（2026-10-15）— 桥任务完成唤醒链路（B 方案：事件驱动续接）

实测断链根因：`claude-bg` 只在启动时写 status.json=running，claude 完成后**没有任何代码写终态**
→ 哨兵/巡检按状态判活永远等不到 → 对话内轮询硬等又被 terminal 超时（420s/次）与 turn 生命周期
拖死，"Claude Code 完成了但后续工作不继续"。修复为三段唤醒链：**收割器写终态 → watchdog 报
BRIDGE_LANE_DONE → 巡检 agent 验收闭环 + ack**。

| # | 改动 | 落点 |
|---|------|------|
| 1 | `claude-bg` 经 `<task_dir>/run.sh` 收割器包装：claude 无论成败退出必写 `completed/failed` + exit_code + finished_at 进 status.json；status.pid 改记收割器 PID，判活与终态两信号一致 | `scripts/agent-bridge.sh` |
| 2 | watchdog 对未确认桥任务终态报 `BRIDGE_LANE_DONE <task_id> <status>`（ack 文件去重，处置完 `touch ack` 清信号，避免每轮重复唤醒） | `scripts/kanban-watchdog.py` |
| 3 | §2 新增 DONE 信号处置 SOP（反查卡→§4 闭环→complete/block→**必须写 ack**）；§4 补"收口前核验产出已入库"（`git log -- <文件>` 反查 + `merge-base --is-ancestor` 核推送，T-KSDEF-1 实测坑）；存量无 run.sh 任务按 DEAD 补终态 | `skills/kanban-executor/SKILL.md` |
| 4 | 模式 2 补收割器说明与 HERMES_HOME/scripts 副本同步警告（cron monitor 脚本读 `HERMES_HOME/scripts/`，改项目副本不同步会静默失效） | `skills/agent-bridge/SKILL.md` |

已实测：假 claude 全链路（收割器写 completed → watchdog 报 DONE → 部分 ack 只报剩余 → 全 ack 消失）通过；
建投项目部署副本已同步（md5 一致）并挂回巡检 cron。

---

## v4.5.2（2026-10-13）— 吸收三份外部文档的有效增量（复用调研 / TDD 闸门 / Git 口径）

来源：三份 ruoyi-claude 项目 wiki 概念页（coding-style / development-workflow / git-workflow）与本仓资产逐条比对，
确认绝大部分是本仓编码规范与角色库的**子集或项目专属内容**（不入库），只吸收三处真缺口。

> 版本号说明：本机先写为 v4.5.1，合并 origin/main 时发现远端已用 v4.5.1（部署校验假红修复），
> 故本笔顺延为 v4.5.2；两笔内容互不重叠，均已入库。

| # | 改动 | 落点 |
|---|------|------|
| 1 | **实现前复用调研升为前置硬约束**：新增 §7.4（仓库内已有 → 已有依赖 → 成熟库 → 自研+理由），并挂进 S3 准出与 DD 架构选型栏；无网络项目降级走前两步 | `Hermes_制度层.md` §1.1/§7.4、`skills/project-workflow/SKILL.md` S3 |
| 2 | **TDD 由"可选角色"改为按项目可开闸门**：有测试设施的项目，完成标准须含一条"先写的、能失败的测试"；无测试设施降级为可复现验证命令（编译/只读实测 SQL/反射核验）并写降级理由 | `Hermes_制度层.md` §2、`Hermes模板库/04_任务卡模板.md` §三 |
| 3 | **提交消息三条硬规则**：引用任务卡号 `T-NNN`、正文写"为什么"、标题单行 ≤72 ASCII 宽度（中文按 2 折算） | `Hermes模板库/编码规范_跨语言.md` §7.1.1 |
| 4 | **修分支策略空指针**：原文"推荐 GitHub Flow…详见各语言规范"指向不存在的章节；改写为本 kit 真实模型（worktree 一卡一分支 → 验收通过直接 merge/cherry-pick，**不使用 PR 工作流**；禁止 rebase 已推送分支/force push），并明确验收 diff 口径为 `git diff <分支基点>...HEAD` | `Hermes模板库/编码规范_跨语言.md` §7.2 |
| 5 | **交付验证报告 7 项 → 8 项**：新增"改动范围核对"（分支基点 diff 与 files_scope/changed_files 逐项一致） | `Hermes模板库/07_交付验证报告模板.md` |
| 6 | **任务卡新增"复用结论"栏**（纯改配置/文案可写"不适用"）+ 完成标准补"可失败验证"条目 | `Hermes模板库/04_任务卡模板.md` |

未吸收清单（判定为重复或项目专属）：不可变性/文件组织/错误处理/输入验证/质量清单/提交类型表（均为本仓编码规范子集）、
PR 工作流五步（本 kit 无 PR 模型，等价能力在 07 交付验证报告）、Feign/mall-api、MySQL MCP、`version.md`（已被 `10_版本记录模板.md` 覆盖）、7 个子 agent 分工（本仓 16 角色库已覆盖）。

## v4.5.1（2026-10-13）— 部署校验假红修复

| 分项 | 改动 | 落点 |
|------|------|------|
| 引用检查排除部署产物 | `iter_repo_files()` 跳过 `.deploy-backup/`（旧快照非活资产）与 `.test-tmp/`（测试工作区）；建投项目 8 处备份误报清零，已同步 5 个部署项目 | `scripts/check-references.py` |
| 脚本计数期望 5→6（kit 外联动） | Hermes home 技能 workflow-kit-deploy（仓库外资产）的 deploy-workflow-kit.sh verify 期望值与其 SKILL.md 两处计数文档改 6（v4.4 加 kanban-watchdog.py 时漏更） | Hermes home 技能目录（kit 仓库外） |

---

## v4.5（2026-10-13）— 并入《Hermes 看板机制说明书》+ 操作层按本机源码纠偏

### 改动

| # | 分项 | 改动 | 落点 |
|---|------|------|------|
| 1 | 机制事实源落户 | 说明书全文（零绝对路径版）+ 追加"勘误与补录"节 E1–E5（对照本机 Hermes 源码逐条核实：附录 A 命令不全、§8.4 已记 `skipped_nonspawnable` 事件非纯静默、配置键全表缺漏、`default_assignee` 兜底派出行为、`list --json` 无 claim_lock） | `skills/kanban-executor/references/kanban机制说明书.md` |
| 2 | kanban-executor v1.0→v1.1 | 清除假命令（`reopen`→promote/unblock/reclaim、`runs --active`→`runs <卡号>`）；废除"悬空卡 assign default"（会触发网关抢单，与外部执行者铁律相反）改为补派 lane 名；全部示例补 `--board`；block 强制 `--kind`；状态词对齐 9 态真名+口径对照表；新增铁律区、孤儿锁 SOP、13.3 哨兵自承担清单（promote/reclaim/落盘计数） | `skills/kanban-executor/SKILL.md` |
| 3 | 防抢单配置联动 | 本机 `kanban.default_assignee` 置空（原值 `default`：无 assignee 的 ready 卡会被网关自动兜底派出，与"代码只由 Claude Code 写"冲突）；操作规程侧由 executor 铁律 2 + 建卡核对 assignee 双保险 | 本机 config（文档侧记录于说明书勘误 E4） |
| 4 | watchdog 纠偏增强 | 状态判据对齐真名（去掉永不出现的 `in_progress` 分支，信号名保留）；新增第三路信号 `DIAG_ACTIVE <卡> <kind>`（`diagnostics --json`，零 SQL 检出 stranded_in_ready/孤儿锁类），实测 tunnel-management 板输出正确 | `scripts/kanban-watchdog.py` |
| 5 | 模板 08 schema 口径 | 头部声明补：真实列以 `PRAGMA table_info(tasks)` 为准（39 列、无 depends_on/updated_at）、9 态真名与口径词对照、assignee=路由键语义、命令必带 `--board` | `Hermes模板库/08_看板卡片模板.md` |
| 6 | 流程入口对齐 | S4 建卡补 `--board`+lane assignee 要求与 link 串行表达；S5 状态机标注口径词↔真名；S7 标注 done≠archived | `skills/project-workflow/SKILL.md` |
| 7 | 指针接线 | 制度层"任务看板"行、README 目录表与关键约定表加机制事实源指针（只引路径不搬正文，守单一事实源） | `Hermes_制度层.md` `README.md` |

## v4.4.1（2026-09-09）— S4 看板硬闸门（修复"漏板"缺陷）

背景：hljjt_hcgccloud 走工作流时 S4 只写 TASK.md + worktree 派发，从未执行 `hermes kanban create`，
导致看板上看不到新增任务（当日 T-003/T-004 等 5 卡全部漏板），且 watchdog 只扫板上卡、无法兜底。

| # | 改动 | 落点 |
|---|------|------|
| 1 | 新增 §0 建卡派发硬闸门：create → list 自验 → 写 TASK.md → 认领 的固定顺序 + 可照抄命令模板（--idempotency-key / --initial-status running 防双跑）+ 会话收尾漏板自查 | `skills/kanban-executor/SKILL.md` |
| 2 | 命令速查表补 create 用法一行 | `skills/kanban-executor/SKILL.md` |
| 3 | S4 加"顺序硬约束 + 准出闸门"：缺任一看板卡 id 即 S4 未准出，禁止进入 S5 / 禁止声称已建卡 | `skills/project-workflow/SKILL.md` |
| 4 | 任务卡模板新增"看板卡 ID"必填栏（空 = 未准出），"当前状态"降格为缓存并注明事实源 | `Hermes模板库/04_任务卡模板.md` |

---

## v4.4（2026-09-09）— SOLID/重构落地（报告 ≤8 分项全量整改）

依据《理论落地分析报告》（综合 7.4/10）对全部 ≤8 分项实施修复。

### 改动

| # | 分项 | 改动 | 落点 |
|---|------|------|------|
| 1 | B4 6→9 | Status 常量类 + stage_index() 序号比较，消灭 `from_stage <= "02"` 字符串序比较；状态字面量唯一来源 | `scripts/pipeline.py` |
| 2 | D1 5→9 | CommandRunner 协议 + SubprocessRunner/FakeRunner 依赖注入；阶段函数全部走注入 runner | `scripts/pipeline.py` |
| 3 | A3 7→9 | agent-bridge roles/list/monitor 支持 `--json` 机器可读输出（jq 优先 python 兜底，数据走 stdin 规避 MSYS 路径陷阱） | `scripts/agent-bridge.sh` |
| 4 | B3 7→9 | orchestrate 拆为 resolve_config / setup_worktree / run_stage_with_retry / summarize / cleanup_worktree 五段 | `scripts/pipeline.py` |
| 5 | B2 7→9 | cmd_claude / cmd_claude_bg 写 TASK.md 提取为共用 write_task_md()；orchestrate 移除与 stage_04 重复的 skip 分支 | `scripts/agent-bridge.sh` `pipeline.py` |
| 6 | C2 6→9 | PROJECTS 硬编码迁出 → `config/projects.yaml`；load_projects() 纯函数（显式路径权威，搜索：参数→env→部署目录→仓库） | `config/projects.yaml` `pipeline.py` |
| 7 | C3 7→9 | 语言清单迁出 → `config/languages.yaml`（markers/extensions/categories），cross-language.sh 零硬编码清单 | `config/languages.yaml` `scripts/cross-language.sh` |
| 8 | C4 7→9 | Stage dataclass 注册表驱动编排；新增阶段 = 注册一行，orchestrate 不变（OCP） | `scripts/pipeline.py` |
| 9 | D2 6→9 | `tests/test_pipeline.py` 29 个单元测试（注册表/状态/配置加载/重试分支/阶段函数/编排端到端），接入 run_tests.sh 段7 | `tests/test_pipeline.py` |
| 10 | E2 6→9 | check-references 升级章节级契约：`xxx.md §anchor` 校验目标章节真实存在（中文/阿拉伯/混合锚点规范化 + AGENTS.md/SOUL.md 别名）；失效模式清单外置 `config/stale-patterns.txt` | `scripts/check-references.py` |
| 11 | E1 8→9 | update_active 加 mkdir 原子锁（含 30s 死锁清理），防止并发 claude-bg 覆盖 active.json | `scripts/agent-bridge.sh` |
| 12 | E3 6→9 | 全局可变状态清零：PROJECTS 模块级字典删除，改 load_projects() 纯函数 + 调用方注入 | `scripts/pipeline.py` |

### 测试

- `tests/run_tests.sh` 扩展为 9 段（新增：pipeline 单测 / cross-language 清单加载 / --json 契约）
- `python -m unittest discover -s tests` → 29/29 通过
- check-references 负向验证：注入 `§九十九`/`§六.99` 假锚点可捕获，恢复后全绿

### 兼容性

- pipeline 报告 JSON 格式不变（status 字符串原值保留）
- CLI 参数全部保留，新增 `--projects-config`
- agent-bridge 文本输出不变，`--json` 为可选标志

---

## v4.1（2026-09-08）— 精简版

### 改动

| # | 改动 | 落点 |
|---|------|------|
| 1 | SOUL.md 移除与 AGENTS.md 重复的"编码委派规范"与"红线条目" | `Hermes_主人格.md` 115 行 |
| 2 | 6 个 SKILL.md 各精简"任务传递姿势"/"失败兜底"/"红线"重复段，统一引用 AGENTS.md §六/§九 | `skills/*/SKILL.md` |
| 3 | 删除"v4.0 改动说明与使用指南"，拆为 `CHANGELOG.md` + `USAGE.md` + `DEPLOY.md` | 顶层 |
| 4 | 删除 README.md（仅 1 行简介，价值低于其存在） | 顶层 |
| 5 | 通用角色库说明.md 删除 §九"32→16 角色差异表"（v4.0 已上，无价值） | `通用角色库说明.md` |

### 行数变化

| 文件 | v4.0 | v4.1 | 变化 |
|------|------|------|------|
| `Hermes_主人格.md` | 117 | 115 | -2 |
| `skills/project-workflow/SKILL.md` | 96 | 78 | -18 |
| `skills/agent-bridge/SKILL.md` | 299 | 237 | -62 |
| `skills/autonomous-delivery/SKILL.md` | 366 | 356 | -10 |
| `README_改动说明与使用指南.md` | 269 | 0（已删除） | -269 |
| **本轮合计** | — | — | **-361** |

> 完整目标：总行数 5401 → ~3300。本轮完成约 7%。

---

## v4.3（2026-09-09）— 工程健壮性加固

> 对应评估报告 §2.7 四项短板（零测试/依赖脆弱/中文路径/无 CI）逐一处理。

### 改动

| # | 改动 | 落点 |
|---|------|------|
| 1 | **修复实质 bug**：`update_active` 无 jq 时原仅 warn 后什么都不做（任务追踪数据静默丢失）；现改为 python 兜底，且代码走 `-c`、JSON 走 stdin/stdout、文件操作由 bash 完成——绕开 Windows Python 收到 MSYS 路径写到错误位置的坑 | `scripts/agent-bridge.sh` |
| 2 | `load_roles` 兼容 `description: \|`（YAML 块格式）——已部署的 `~/.claude/agents/*.md` 存在此格式，原实现会提取出 `\|` | `scripts/agent-bridge.sh` |
| 3 | agent-bridge.sh 增加入口守卫（被 source 时不触发 main），支持测试内嵌调用 | `scripts/agent-bridge.sh` |
| 4 | 新增引用完整性检查器：扫描全库相对引用核对目标存在 + 检测已知失效模式（模板 11 等），负向测试验证可抓断链 | `scripts/check-references.py`（新增） |
| 5 | 新增最小测试集 6 段：shell 语法 / py 编译 / 角色加载（16 个）/ pipeline dry-run / 引用完整性 / update_active 双路径单测 | `tests/run_tests.sh`（新增） |
| 6 | pipeline.py 新增 `--path` 参数（免改 PROJECTS 配置临时指向项目），修复 orchestrate 直接污染全局 PROJECTS 的小问题 | `scripts/pipeline.py` |
| 7 | `.gitattributes` 强制 LF（.sh/.py/.md/.yaml/.json），消除 CRLF 跨平台脚本报错 | `.gitattributes`（新增） |
| 8 | 临时产物目录 `.test-tmp/` 入 .gitignore | `.gitignore` |

### 验证

- 全部 6 段测试逐段绿灯（含块格式解析、去重+状态迁移、断链负向检测）
- 脚本语法/编译全过；`update_active` python 兜底在 Windows + Git Bash 环境实测写读正常

### 未做（明示）

- **中文目录英文化**（评估报告 P3）：涉及全库引用与用户习惯，收益/风险比低，维持现状
- **CI 接入**：当前为本地测试集（`bash tests/run_tests.sh`），接入 GitHub Actions 留待有远端仓库需求时

---

## v4.2（2026-09-09）— 角色清单自动同步 + 导览重建

### 改动

| # | 改动 | 落点 |
|---|------|------|
| 1 | agent-bridge.sh 移除硬编码 ROLES/ROLE_DESC 数组，改为运行时动态扫描 `~/.claude/agents/*.md` frontmatter——新增/删除角色自动生效，无需改脚本 | `scripts/agent-bridge.sh` |
| 2 | 通用角色库说明.md：删除重复的 §九（与 §八完全相同）、修复"模板 11"失效引用、扩展流程改为"无需改脚本" | `通用角色库说明.md` |
| 3 | 模板 04 任务卡：§五"执行上下文"并入 §四"派发通知"（原 4 项有 3 项重复），消除双份维护 | `Hermes模板库/04_任务卡模板.md` |
| 4 | 重建 README.md 为项目导览：架构图 + 快速开始 + 目录说明 + 单一事实源约定表 | `README.md` |

### 决策记录

- 模板 02 HLD / 03 DD / 05 会议纪要经逐节核查：字段不重复、结构紧凑，**保留原样**（其中的"召集通知/派发通知"与信息表的重复属有意设计——发送载荷需自包含）。
- v4.1 的行数基线修正：v4.0 实际总行数 ~6659（此前 5401 为低估，漏算部分文件）；v4.1 后 ~5721。

---

## v4.0（2026-09-08）— 融合首发版

### 融合来源

- **v3.0**：本仓库原版（七阶段状态机 + 追踪矩阵 + 建投专属规范）
- **自动化迁移手册**：`hermes+claude code 自动化工作流`目录（三流水线 + 32 角色库 + pipeline.py + agent-bridge.sh）

### 融合策略

- **场景定位**：建投系 Java 微服务二次开发 → 跨项目通用（任意语言/任意规模）
- **流程骨架**：保留 v3.0 七阶段状态机作为 Tier 2 入口
- **自动化能力**：迁移手册的 pipeline.py / agent-bridge.sh / 桌面 Kanban 引入为"可选增强"
- **角色库**：32 建投专属 → 16 通用（覆盖前后端/DBA/PM/审查/构建）
- **编码规范**：建投专属红线 → 通用最佳实践（不可变/小文件/TDD/80% 覆盖）
- **跨语言**：新增 `cross-language` 技能，按语言特性分发规范

### 模板 / 技能 / 角色

| 类别 | 数量 | 关键变化 |
|------|------|---------|
| 模板 | 12 | 保留 1-8；新增 9（HANDOFF）、10（version.md）、11（跨语言清单）；00 改为通用编码规范 |
| 技能 | 6 | 保留 3（project-workflow / kanban-executor / codegraph-review）；新增 3（autonomous-delivery / agent-bridge / cross-language） |
| 角色 | 16 | 32 → 16 个跨项目通用角色 |

### 关键引入文件

```
Hermes_主人格.md（→ SOUL.md）
Hermes_制度层.md（→ AGENTS.md）
Hermes模板库/（00~11 共 12 个模板 + 索引）
skills/（6 个 SOP）
scripts/（pipeline.py + agent-bridge.sh + cross-language.sh + sync-roles-to-profiles.sh）
通用角色库/（16 个 .md）+ 通用角色库说明.md
```

---

## 历史迁移（已不可逆，存档）

- v3.0 → v4.0：去掉建投专属命名（"芦哥"→"工程师"）；替换建投红线（白名单/禁 MyBatis）→ 通用最佳实践
- v2.x → v3.0：引入追踪矩阵 + 七阶段准入准出
- v1.x：初版（七阶段状态机雏形 + 模板库）
