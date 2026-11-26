"""The "stats" screen: how many jobs you applied to, saved, turned down and blocked, with buttons that open each list.
Every list is one message that redraws itself: an undo / restore / unblock button per entry, and arrows to page through.

Button data:  s:home · s:l:<kind>:<page> (open a list) · s:u:<kind>:<page>:<id> (undo one entry, then redraw the list)
"""
from __future__ import annotations

from . import messages as M
from .db import DB

PER = 8
KINDS = {"applied": ("✅", "Applied", "applied"), "saved": ("⭐", "Saved", "saved"), "rejected": ("👎", "Not interested", "hidden"), "blocked": ("🚫", "Blocked", None)}
UNDO = {"applied": "↩ Not applied", "saved": "↩ Unsave", "rejected": "↩ Restore", "blocked": "✅ Unblock"}


def counts(db: DB) -> dict:
    r = db.c.execute("SELECT COUNT(*) n, SUM(status='applied') a, SUM(status='saved') s, SUM(status='hidden') h, SUM(msg_id IS NOT NULL) chat, MIN(sent_at) first FROM jobs").fetchone()
    b = db.blocks()
    return {"sent": r["n"], "applied": r["a"] or 0, "saved": r["s"] or 0, "rejected": r["h"] or 0, "chat": r["chat"] or 0, "since": (r["first"] or "")[:10],
            "companies": sum(x["kind"] == "company" for x in b), "words": sum(x["kind"] == "word" for x in b),
            "skipped": db.c.execute("SELECT COUNT(*) FROM skipped").fetchone()[0]}


def home(db: DB) -> tuple[M.Html, dict]:
    c = counts(db)
    text = M.H(f"📈 {M.b('Stats')}" + (f" · since {M.esc(c['since'])}" if c["since"] else ""),
               f"Sent {M.b(c['sent'])} jobs · {c['chat']} in the chat now",
               f"✅ Applied {M.b(c['applied'])}", f"⭐ Saved {M.b(c['saved'])}", f"👎 Not interested {M.b(c['rejected'])}",
               f"🚫 Blocked {M.b(c['companies'])} companies · {c['words']} words",
               M.i(f"{c['skipped']} more were read in full and never sent (too senior, closed or nationals only)") if c["skipped"] else None)
    btn = lambda kind, n: {"text": f"{KINDS[kind][0]} {KINDS[kind][1]} ({n})", "callback_data": f"s:l:{kind}:0"}
    return text, {"inline_keyboard": [[btn("applied", c["applied"]), btn("rejected", c["rejected"])], [btn("blocked", c["companies"] + c["words"]), btn("saved", c["saved"])]]}


def _rows(db: DB, kind: str) -> list:
    if kind == "blocked":
        return db.c.execute("SELECT rowid AS id, * FROM blocks ORDER BY created_at DESC").fetchall()
    return db.c.execute("SELECT * FROM jobs WHERE status=? ORDER BY status_at DESC, id DESC", (KINDS[kind][2],)).fetchall()


def page(db: DB, kind: str, n: int = 0) -> tuple[M.Html, dict]:
    icon, name, _ = KINDS[kind]; rows = _rows(db, kind); pages = max(1, -(-len(rows) // PER)); n = max(0, min(n, pages - 1))
    part = rows[n * PER:(n + 1) * PER]
    if kind == "blocked":
        lines = [f"{'🏢' if r['kind'] == 'company' else '🔤'} {M.b(r['label'])}" + ("" if r["kind"] == "company" else " · word") for r in part]
        keys = [[{"text": f"{UNDO[kind]} {r['label'][:28]}", "callback_data": f"s:u:{kind}:{n}:{r['id']}"}] for r in part]
    else:
        lines = [M.job_line(r) + (f" · {M.ago(r['status_at'])}" if r["status_at"] else "") for r in part]
        flat = [{"text": f"{UNDO[kind]} {M.tag(r['id'])}", "callback_data": f"s:u:{kind}:{n}:{r['id']}"} for r in part]
        keys = [flat[k:k + 2] for k in range(0, len(flat), 2)]
    nav = ([{"text": "◀", "callback_data": f"s:l:{kind}:{n - 1}"}] if n > 0 else []) + [{"text": "⬅ Stats", "callback_data": "s:home"}] + \
          ([{"text": "▶", "callback_data": f"s:l:{kind}:{n + 1}"}] if n < pages - 1 else [])
    hint = {"applied": "The button under the list takes a job back to not applied.", "saved": "The button removes it from your saved jobs.",
            "rejected": "Restore posts the job in the chat again with all its buttons.", "blocked": "Unblock lets that company's jobs through again from the next search."}[kind]
    text = M.H(f"{icon} {M.b(name)} · {len(rows)}" + (f" · page {n + 1} of {pages}" if pages > 1 else ""), *(lines or ["Nothing here yet"]), M.i(hint) if rows else None)
    return text, {"inline_keyboard": keys + [nav]}


def undo(db: DB, kind: str, ident: int) -> tuple[str, int | None, int | None]:
    """Takes one entry off a list. Returns (pop-up text, job id to post again, job id whose buttons need redrawing)."""
    if kind == "blocked":
        r = db.c.execute("SELECT rowid AS id, * FROM blocks WHERE rowid=?", (ident,)).fetchone()
        if r is None:
            return "Already unblocked", None, None
        db.c.execute("DELETE FROM blocks WHERE rowid=?", (ident,)); db.c.commit()
        return f"Unblocked {r['label']}", None, None
    job = db.job(ident)
    if job is None or job["status"] != KINDS[kind][2]:
        return "Already done", None, None
    db.set_status(ident, "")
    if kind == "rejected":
        return f"Restored {M.tag(ident)} · posted again below", ident, None
    return f"{M.tag(ident)} is no longer {'applied' if kind == 'applied' else 'saved'}", None, ident
