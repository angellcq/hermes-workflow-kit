# 「自动派单报错」分层排查

先区分「已有 run 仍在运行但静默」和「派单已失败」。前者先做只读取证；后者按 L0–L4 找有直接证据的故障层，不因一条诊断提示就改路由或重派。

## 运行中的卡：区分静默、仍在读与尚未落盘

1. `hermes kanban --board <板> show <卡号>` 取 run、认领时间、工作区和依赖。用对应后台 session 或进程父子关系对上 worker；Windows 下 `ps -W` 第四列是原生 PID，不能用机器上的 Claude 进程总数判活。
2. 在 `~/.claude/projects/<工作区目录编码>/*.jsonl` 用 `cwd` 与本轮时间窗匹配转录；不要仅取全机最新文件。用 Python 读 JSONL，报告 mtime、最后 API 请求/工具调用/工具结果时间、工具名称和明确错误字段即可，不输出 prompt 或原始请求。统一时区；检查 `assistant` 和运行中可见的 `api-request-blob` 工具块。包装器若以 `--output-format json` 收最终结果，stdout 可长时间没有追加，而转录已有新动作。相邻请求之间的间隔只说明一段时间未见新请求，不是已测得的上游响应时延。
3. 在卡的工作区跑 `git status --porcelain --untracked-files=all`，对照派发前的路径集合和 SHA-256；共享工作树上的旧改动不算本轮产出，普通 `git diff HEAD` 又不会列未跟踪文件。仍有 `Read`/`Glob` 而无编辑和快照差异，应报告「有活动，尚未落盘」；长期无新证据则报告「疑似停滞」及最后见到的动作，不凭静默判死。已绑定退出通知时，留待终态事件，不循环等。

## L0：按结果核对模型链路，不把提示当根因

```bash
claude -p "只回复 OK" --output-format json     # rc=0 + "result":"OK" ⇒ 模型链路正常
```

- stderr 的 `[claude-code:unrecognized_model] {...}` 单独不能证明模型不可用；用同一 run 的工具往返、API 错误或最终结果定性。独立探针只能证明探针当时的链路，不解释已运行任务的静默。
- `settings.json` 里 `ANTHROPIC_BASE_URL` 指向的某个中继端口没在听也不必先动：以本命令的实际返回为准。
- 若是 `"api_error_status":400` + `Profile '<x>' has no enabled models` / `terminal_reason:"api_error"`，
  属网关侧瞬时缺模型（常见于 lane 跑到一半），同一分钟直连 claude 往往成功——重跑一次即判，**不要改派单器**。

## L1：卡正文有没有真的交给 worker

先核实 worker 收到的正文或实际能读取的 TASK.md。只有占位提示、且任务书读不到或没有需求正文，才是任务内容没有交付。转录里反复搜索卡号、看板数据库或读取不存在的 TASK.md 提示应检查这一步；耗时长或最后报 EMPTY 都不能单独证明正文缺失。

机制：`card-sentinel.py` 只把一句话当 prompt 传进 `dispatch-lane.sh`；worker 想拿需求只能自己查看板，
而 `hermes` CLI 在 `-p` 非交互模式下撞审批墙（`This PowerShell command contains multiple operations.
The following part requires approval`），无法自行批准 → 死循环到超时。

修法：`build_prompt(card, tid)` 必须把**卡标题 + 卡正文**拼进任务提示；TASK.md 的「执行约束」段要明说
「需求正文已在上文，不必（也无法）去查看板」。

## L2：worker 是不是在卡目录里干活

判据：lane 日志 `派单 [... workdir=<路径>]` —— 该路径应当是卡上 `--workspace` 的目录，而不是调用者
（cron/哨兵）的 cwd。

机制：`dispatch-lane.sh` 早期版本全程没有 `cd`，项目目录只写进 TASK.md 正文；卡上的 `--workspace dir:`
被丢弃，claim 已经解析出的 `Workspace: <path>` 也没人用。

修法（两个都要）：

1. 从 claim 输出抽 `^Workspace:` 覆盖 `project_dir`，**仅在 `WF_CARD_WORKSPACE_KIND` 是 `dir`/`worktree`
   或该路径含 `.git` 时**生效——legacy `scratch` 卡的 claim 目录是现建的空目录，沿用它会让 worker
   在空气里干活、必判 EMPTY。目录不存在则 `block`+`reclaim` 后返回。
2. worker 用 `( cd "$project_dir" && claude -p ... --add-dir <TASK.md 所在临时目录> )`：cwd 换到卡目录后，
   TASK.md 在临时目录里必须显式放行，否则读不到。

另注：`mktemp -d` 在 MSYS 下是 `/tmp/tmp.XXXX`，原生 claude 解析不了这个路径，真实落点是
`%TEMP%\tmp.XXXX`——传路径给 claude 一律走 `py_native_path` 之类转成 `C:/...` 形态。

## L3：哨兵 / cron 是否在撒谎

判据（关掉 stdin 复现句柄问题）：

```bash
bash "$HERMES_HOME/scripts/sentinel-<板>.sh" --dry-run 0<&-   # 期待正常 TICK_SUMMARY
python scripts/sentinel_tick.py --dry-run 0<&-                # 同上
```

- 输出 `warning: Making stdin inheritable failed` + `ERROR ... [WinError 6] 句柄无效。` ⇒ `sentinel_tick.py`
  里 `subprocess.run` 缺 `stdin=subprocess.DEVNULL`：cron 以关闭句柄跑脚本时 CreateProcess 直接失败。
  改用 `< /dev/null` 跑就正常——说明是句柄有效性，不是脚本逻辑。
- 同时必须把异常分支的 `return 0` 改成 `return rc`：否则 cron 显示 ok、包装壳照 touch 全局心跳，
  该板哨兵实际已死，属**假绿**。判哨兵死活读项目内 `.hermes/logs/sentinel_state.json` 的 `last_tick`，
  不看全局心跳 mtime。
- `hermes cron list` 的 `Last run: ok` 不作为成功依据：包装壳会把子进程异常打到 stdout 后仍 `exit 0`。

## L4：写 TASK.md 的姿势（命令注入 + 次生崩溃）

`cat > "$task_md" <<EOF`（未加引号 heredoc）会把正文与静态文案里的反引号当命令替换**执行**：实测每轮
派单都次生一次 `hermes`（无子命令 → 起 TUI → `NoConsoleScreenBufferError` 整段 traceback）和
`A: command not found`；卡正文只要带反引号就等于任意命令注入。

正确写法：动态值走 `printf`，静态段用引号 heredoc：

```bash
{ printf '# 任务\n\n%s\n\n## 角色\n%s\n\n' "$prompt" "$agent_name"
  cat <<'EOF'
## 执行约束
...
EOF
} > "$task_md"
```

静态守卫：测试里断言不存在 `cat > "$task_md" <<EOF`、且存在 `printf '# 任务`。

## 收尾：怎么算这次派单真的成了

分开核对三件事：

1. **派到正确地方**：`show` 的认领记录与工作区匹配 lane 派单日志和实际 cwd。
2. **worker 已收尾并产出**：查最终结果的退出码、停止原因、收尾状态和快照差异。产出可以是未提交的工作区指纹变化，不要求 HEAD 前移；轮次数不是成功判据。零差异若非预先声明的只读审计卡，不算开发产出。
3. **产出可放行**：独立核对任务范围、实际文件、构建与测试；派单自动 `done` 不代替验收。仅在另有入库要求时查提交或推送，不为制造验收证据而提交。
