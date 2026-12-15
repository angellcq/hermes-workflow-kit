# lane 产物边界核验 / 游离目录归因

**触发**：仓外凭空多出一棵目录树；某个文件的 mtime 对不上任何一次提交；怀疑 lane 把文件写到了错路径。
目标是回答三件事：**什么时候建的、谁建的、能不能直接删**。

## 1. 取创建时间（Windows 只有 Birth 可信）

```bash
stat -c '%n | birth=%w | mtime=%y | ctime=%z' <目录>
```

mtime/ctime 会被后续写入覆盖，只有 **Birth** 是创建时刻；`ls -l` 和资源管理器都看不到它。
父目录和子文件的 Birth 相同（同一秒内连建）⇒ 是某个工具自动补齐父目录，不是人分层建的。

## 2. 归因到具体会话与那一次调用

Claude Code 转录时间戳是 **UTC（`Z`）**，本地 `stat` 是 +08:00 —— 先换算再比对（本地减 8 小时）。

```bash
cd ~/.claude/projects && grep -l '<路径关键词>' */*.jsonl
# 命中后按秒级时间戳对齐，只打印时间窗内的 tool_use：
```

```python
import json
for line in open(session_jsonl, encoding='utf-8'):
    o = json.loads(line)
    ts = o.get('timestamp') or ''
    if ts.startswith('<UTC 前缀>'):
        for c in (o.get('message', {}).get('content') or []):
            if isinstance(c, dict) and c.get('type') == 'tool_use':
                print(ts, c.get('name'), json.dumps(c.get('input'), ensure_ascii=False)[:500])
```

目录 Birth 精确落在某次 `Write`/`Edit` 的 `file_path` 上 = 铁证。判"手滑 vs 故意"：同一轮里相邻调用用的是**正确**路径 ⇒ 手滑；全程都是错路径 ⇒ 派单 prompt 本身就错了。

## 3. 判性质：自动建父目录的残留，不是 clone

| 特征 | 含义 |
|---|---|
| 只有 1 个文件 + 若干层空父目录 + 无 `.git` | `Write`/`Edit` 自动补齐父目录的产物 |
| 有 `.git` / 多文件 / `package.json` 之类 | 真 clone 或 checkout，另按仓库处理 |
| 文件内容与已提交版本只差注释措辞 | 废弃草稿，删掉零信息损失 |

内容比对：`git show <commit>:<path>` 导出到 scratch 再 `diff -u`，不要只比大小。

## 4. 删前两道检查

1. **引用检查**：在父目录与项目 `.hermes/` 里 `grep -rn '<目录名>'`。注意**板名与目录名常一字之差**
   （板 `x-y` vs 目录 `x_y`），`WF_BOARD=` 这类命中是板名不是路径引用，别据此判定"有依赖"。
2. **删除授权**：报"何时、谁、为什么、内容可否丢弃"四件事，等用户一句话再删。

## 5. lane 自己删不掉，别假设它清理过

lane 发现误建后通常尝试自删，并被三条闸门全部拒绝，然后带着残留静默结束：

- `Remove-Item` → `may only access files in the allowed working directories`（工作目录白名单）
- `<允许目录>\..\<兄弟目录>` → `Path contains '..' traversal`（穿越检测）
- `cmd /c rmdir /s /q` → 需人工审批，`-p` 非交互下无人批

**"没收到交付报告" ≠ "什么都没发生"**：转录尾部 `attachment.type=max_turns_reached` + `exitCommitted:false`
= lane 被轮次上限硬截断，收尾报告永远不会发出。这类会话必须自己翻转录尾部（`tail -3 <session>.jsonl`）
才能看到它卡在哪个动作上。

## 6. 预防（比事后归因便宜得多）

- 派单 prompt 里的仓库绝对路径**从用户原文逐字符复制**，不从记忆里敲；路径里的 `_`/`-` 是最常见的错点。
- 卡 body / TASK.md 一律写绝对路径，不写相对路径或"当前仓库"。
- lane 侧写文件前 `pwd` + `git rev-parse --show-toplevel` 双确认；对不上就停，不要建目录继续写。
