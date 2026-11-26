"""Listens for what you send the bot: messages, button taps, reactions. Cron starts it every minute and it listens for
just under a minute, so a tap is answered within a second or two without a permanently running service."""
from __future__ import annotations

import fcntl
import subprocess
import sys
import time

from . import messages as M
from .commands import Reply, act, command
from .config import DATA, ROOT, load_config
from .db import DB
from .runner import log
from .telegram import Telegram, TelegramError


def search_running() -> bool:
    with open(DATA / "run.lock", "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def start_search():
    out = open(DATA / "cron.log", "a")
    subprocess.Popen([sys.executable, "-m", "jobbot", "run", "--force"], cwd=ROOT, stdout=out, stderr=out, start_new_session=True)


def deliver(tg: Telegram, db: DB, r: Reply, chat, reply_to=None):
    for jid in r.refresh:
        row = db.job(jid)
        if row and row["msg_id"]:
            try:
                tg.set_buttons(row["msg_id"], M.job_buttons(row, db.is_blocked(row["company"])), chat)
            except TelegramError as e:
                log(f"buttons of #{jid} not updated: {e}")
    if r.delete:
        tg.delete(r.delete, chat); db.forget_msgs(r.delete); reply_to = None
    if r.clear:
        ids = db.msgs(keep_tracked=r.clear != "all"); tg.delete(ids, chat); db.forget_msgs(ids)
        left = len(db.msgs(keep_tracked=False))
        r.text = M.H(f"🧹 {M.b('Cleared')} · {len(ids)} messages", M.i((f"{left} saved / applied jobs kept · clear all removes them too. " if left else "") + "Jobs stay in my memory and are not sent again. Telegram does not let me delete messages older than 48 hours."))
        reply_to = None
    if r.start_run:
        if search_running():
            r.text = "A search is already running · results arrive here"
        else:
            start_search(); r.text = M.H(f"🔎 {M.b('Searching now')}", M.i("Results arrive here in a minute or two"))
    if r.text:
        tg.send(r.text, r.buttons, reply_to=reply_to, chat_id=chat)


def stats_tap(tg: Telegram, db: DB, q: dict, msg: dict, chat):
    """A tap on the stats screen or one of its lists: do it, then redraw that same message."""
    from . import stats
    parts = q.get("data", "").split(":"); toast = ""
    try:
        if parts[1] == "home":
            text, buttons = stats.home(db)
        else:
            kind, n = parts[2], int(parts[3])
            if kind not in stats.KINDS:
                raise ValueError(kind)
            if parts[1] == "u":
                toast, again, redraw = stats.undo(db, kind, int(parts[4]))
                if again:                                  # a restored job goes back into the chat as a fresh post
                    row = db.job(again); m = tg.send(M.job(row), M.job_buttons(row, db.is_blocked(row["company"])), chat_id=chat); db.set_msg(again, m["message_id"])
                if redraw:
                    row = db.job(redraw)
                    if row["msg_id"]:
                        tg.set_buttons(row["msg_id"], M.job_buttons(row, db.is_blocked(row["company"])), chat)
            text, buttons = stats.page(db, kind, n)
    except (IndexError, ValueError):
        tg.answer(q["id"], "That button is out of date · send stats again"); return
    tg.answer(q["id"], toast)
    tg.edit(msg["message_id"], text, buttons, chat)


def handle(tg: Telegram, db: DB, cfg: dict, u: dict):
    """One update from Telegram. Only the owner, in the chat set up in .env, is obeyed; everyone else gets no answer at all."""
    owner = tg.chat_id
    mine = lambda chat, user: str((chat or {}).get("id")) == owner and str((user or {}).get("id")) == tg.owner_id
    if "callback_query" in u:
        q = u["callback_query"]; msg = q.get("message") or {}
        if not mine(msg.get("chat"), q.get("from")):
            return
        if q.get("data", "").startswith("s:"):
            stats_tap(tg, db, q, msg, owner); return
        action, _, jid = q.get("data", "").partition(":")
        job = db.job(int(jid)) if jid.isdigit() else None
        if job is None:
            tg.answer(q["id"], "This job is no longer in my list"); return
        r = act(db, action, job)
        tg.answer(q["id"], r.toast)
        if action != "more":
            r.text = ""                      # the button itself shows what happened; no extra message
        deliver(tg, db, r, owner, reply_to=msg.get("message_id"))
    elif "message_reaction" in u:
        x = u["message_reaction"]
        if not mine(x.get("chat"), x.get("user")):
            return
        emo = lambda rs: {e.get("emoji", "").replace("️", "") for e in rs if e.get("type") == "emoji"}
        added = emo(x.get("new_reaction", [])) - emo(x.get("old_reaction", []))
        job = db.job_by_msg(x["message_id"])
        for e in added:
            if job is not None and e in M.REACTIONS:
                deliver(tg, db, act(db, M.REACTIONS[e], job), owner, reply_to=x["message_id"])
    elif "message" in u:
        m = u["message"]; text = m.get("text") or ""
        if not mine(m.get("chat"), m.get("from")) or not text:
            return
        db.remember_msg(m["message_id"])
        job = db.job_by_msg((m.get("reply_to_message") or {}).get("message_id"))
        deliver(tg, db, command(db, cfg, text, job), owner, reply_to=m["message_id"])


def listen(seconds: int = 55) -> int:
    DATA.mkdir(parents=True, exist_ok=True)
    lock = open(DATA / "listen.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return 0                             # the previous minute's listener is still on
    tg = Telegram()
    if not tg.chat_id:
        return 0
    db = DB(DATA / "jobs.db"); tg.log = db.remember_msg; cfg = load_config(); end = time.time() + seconds
    while True:
        left = end - time.time()
        if left <= 1:
            return 0
        try:
            ups = tg.updates(db.get("offset"), wait=int(min(25, left)))
        except TelegramError as e:
            log(f"listen: {e}"); time.sleep(5); continue
        for u in ups:
            db.put("offset", u["update_id"] + 1)          # first, so a message that crashes the handler is not replayed forever
            try:
                handle(tg, db, cfg, u)
            except Exception as e:
                log(f"listen: update {u.get('update_id')} failed: {type(e).__name__}: {e}")
