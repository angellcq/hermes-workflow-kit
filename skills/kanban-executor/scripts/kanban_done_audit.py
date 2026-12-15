#!/usr/bin/env python3
"""Cross-board backlog audit for Hermes kanban (read-only, stdlib only).

Why: `hermes kanban --board X list/show --json` costs ~2-5s per call, so looping it over
tens of cards blows any command timeout, and a cron watchdog pinned to ONE board never
sees the other boards at all. This reads every board's sqlite DB directly and answers:
which `done` cards are sitting unarchived, and which of them have zero post-completion
comments (= no independent verification on record).

Usage:
    python kanban_done_audit.py                 # all boards
    python kanban_done_audit.py jtdb autorunner # only named boards
    KANBAN_BOARDS_DIR=<path> python kanban_done_audit.py

Exit 0 always (it is a report, not a gate). Verdict lines are prefixed for grep.
"""
import json
import os
import sqlite3
import sys
import time


def boards_dir() -> str:
    env = os.environ.get("KANBAN_BOARDS_DIR")
    if env:
        return env
    home = os.environ.get("HERMES_HOME") or os.path.expandvars(
        r"%LOCALAPPDATA%/hermes")
    return os.path.join(home, "kanban", "boards")


def tables(con):
    return {r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}


def audit(db: str, board: str):
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    t = tables(con)
    if "tasks" not in t:
        raise RuntimeError(f"{board}: no tasks table (tables={sorted(t)})")
    # table names are tasks / task_comments / task_events / task_runs.
    # Never swallow a missing-table error into a count of 0: a bogus 0 reads as
    # "nobody verified these cards" and gets reported as a finding.
    has_comments = "task_comments" in t
    rows = []
    for r in con.execute(
            "SELECT id,title,assignee,status,completed_at,started_at,claim_lock,"
            "claim_expires,worker_pid,result,current_run_id,max_runtime_seconds "
            "FROM tasks WHERE status IN ('done','running','ready','blocked','todo','review')"):
        d = dict(r)
        d["board"] = board
        ca = d.get("completed_at") or 0
        if d["status"] == "done":
            d["post_done_comments"] = (
                con.execute(
                    "SELECT COUNT(*) FROM task_comments "
                    "WHERE task_id=? AND created_at>=?", (d["id"], ca)).fetchone()[0]
                if has_comments else None)
            d["last_comment"] = None
            if has_comments and d["post_done_comments"]:
                d["last_comment"] = con.execute(
                    "SELECT author||': '||substr(body,1,80) FROM task_comments "
                    "WHERE task_id=? AND created_at>=? ORDER BY created_at DESC LIMIT 1",
                    (d["id"], ca)).fetchone()[0]
        elif d["status"] == "running":
            # run history distinguishes a live attempt from a re-dispatch chain
            d["runs"] = [dict(x) for x in con.execute(
                "SELECT id,profile,status,outcome,started_at,ended_at,claim_lock,"
                "substr(error,1,80) err FROM task_runs WHERE task_id=? ORDER BY id",
                (d["id"],))] if "task_runs" in t else []
        rows.append(d)
    con.close()
    return rows


def main():
    now = int(time.time())
    base = boards_dir()
    if not os.path.isdir(base):
        print(f"NO_BOARDS_DIR {base}")
        return 0
    want = set(sys.argv[1:])
    allrows = []
    for slug in sorted(os.listdir(base)):
        if want and slug not in want:
            continue
        db = os.path.join(base, slug, "kanban.db")
        if not os.path.exists(db):
            continue
        try:
            allrows.extend(audit(db, slug))
        except Exception as e:  # a broken board must be visible, not silently skipped
            print(f"BOARD_ERROR {slug}: {e!r}")

    done = [r for r in allrows if r["status"] == "done"]
    unver = [r for r in done if r.get("post_done_comments") == 0]
    recent = [r for r in unver if r["completed_at"] and now - r["completed_at"] <= 12 * 3600]
    print(f"scanned {len({r['board'] for r in allrows})} boards | "
          f"done_unarchived={len(done)} | no_post_done_comment={len(unver)} | "
          f"of_which_last_12h={len(recent)}")
    per = {}
    for r in done:
        k = (r["board"], r.get("post_done_comments") == 0)
        per[k] = per.get(k, 0) + 1
    for (b, bad), n in sorted(per.items(), key=lambda x: -x[1]):
        print(f"  BOARD {b:30} done={n:3} {'NO_VERIFY_TRAIL' if bad else 'has_comment'}")
    for r in sorted(recent, key=lambda x: -(x["completed_at"] or 0)):
        print(f"  VERIFY {r['board']} {r['id']} "
              f"{round((now - r['completed_at']) / 3600, 1)}h "
              f"assignee={r['assignee']} {(r['title'] or '')[:60]!r}")
    for r in [x for x in allrows if x["status"] == "running"]:
        exp = r.get("claim_expires") or 0
        runs = r.get("runs") or []
        tail = runs[-1] if runs else None
        print(f"  RUNNING {r['board']} {r['id']} lock={r.get('claim_lock')} "
              f"ttl_left_min={max(0, round((exp - now) / 60))} runs={len(runs)} "
              f"last_run={'-/-' if tail is None else str(tail['status']) + '/' + str(tail['outcome'])} "
              f"{(r['title'] or '')[:50]!r}")
        for x in runs[-3:]:
            print(f"     run#{x['id']} {x['status']} outcome={x['outcome']} "
                  f"lock={x['claim_lock']} err={x['err']}")
    out = os.path.join(os.environ.get("TMPDIR", base), "kanban_done_audit.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(allrows, fh, ensure_ascii=False, indent=1, default=str)
    print(f"FULL_JSON {out}")
    print("NOTE cross-board done cards are INVISIBLE to a watchdog pinned to one board; "
          "report these numbers, do not archive across boards without user approval.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
