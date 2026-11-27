"""What the bot does when you write to it, tap a button or react. No Telegram calls in here, so it is easy to test:
command() and act() change the database and return what to say."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import messages as M
from .config import effective
from .db import DB

ONE_JOB = {"applied": "applied", "apply": "applied", "save": "save", "saved": "save", "more": "more", "clear": "clear", "undo": "clear",
           "block": "block", "unblock": "unblock", "skip": "hide", "hide": "hide", "no": "hide"}


@dataclass
class Reply:
    text: object = ""                               # Html or str; empty = say nothing
    toast: str = ""                                 # the short pop-up after a button tap
    refresh: list = field(default_factory=list)     # job ids whose buttons should be redrawn
    start_run: bool = False
    buttons: dict | None = None                     # buttons under the reply
    delete: list = field(default_factory=list)      # message ids to take out of the chat
    clear: str = ""                                 # "kept" = all but saved/applied jobs, "all" = everything


def act(db: DB, action: str, job) -> Reply:
    """One action on one job: from a button, a reaction, a reply or a #tag."""
    jid, name = job["id"], job["company"]
    if action == "applied":
        db.set_status(jid, "applied"); return Reply(f"✅ Applied · {job['title']} {M.tag(jid)}", "Marked as applied", [jid])
    if action == "save":
        db.set_status(jid, "saved"); return Reply(f"⭐ Saved · {job['title']} {M.tag(jid)}", "Saved", [jid])
    if action == "clear":
        db.set_status(jid, ""); return Reply(f"Cleared · {job['title']} {M.tag(jid)}", "Cleared", [jid])
    if action == "more":
        return Reply(M.more(job), "Full description sent")
    if action == "hide":                              # not interested: out of the chat, remembered so it is never sent again
        db.set_status(jid, "hidden")
        return Reply("", "Removed · not interested", delete=[job["msg_id"]] if job["msg_id"] else [])
    if action == "block":
        if not name:
            return Reply("This post names no company. Use blockword with a name or phrase from it.", "No company name on this post")
        db.block("company", name)
        return Reply(M.H(f"🚫 {M.b('Blocked')} · {M.esc(name)}", M.i(f"No more posts from them. Undo: unblock {name}")), f"Blocked {name}", [jid])
    if action == "unblock":
        db.unblock(name); return Reply(f"Unblocked · {name}", f"Unblocked {name}", [jid])
    return Reply(f"unknown action '{action}'")


def command(db: DB, cfg: dict, text: str, job=None) -> Reply:
    """A typed message. `job` is the job whose message was replied to, if any."""
    words = text.strip().split()
    if not words:
        return Reply()
    cmd = words[0].lstrip("/").split("@")[0].lower(); args = words[1:]
    tags = [a for a in args if re.fullmatch(r"#\d+", a)]
    if tags:
        job = db.job(int(tags[0][1:])); args = [a for a in args if a not in tags]
        if job is None:
            return Reply(f"No job {tags[0]}")
    rest = " ".join(args).strip()
    settings = db.settings()

    def save(**kw):
        settings.update(kw); db.put("settings", settings)

    if cmd in ONE_JOB and job is not None and not rest:
        return act(db, ONE_JOB[cmd], job)
    if cmd in ("help", "start", "?"):
        return Reply(M.help_text())
    if cmd in ("status", "s"):
        eff = effective(cfg, settings); rows = db.blocks()
        return Reply(M.status({**db.counts(), "last": db.get("last_run"), "paused": settings.get("paused", False), "time": cfg["schedule"]["time"], "tz": cfg["schedule"]["timezone"],
                               "blocked_companies": sum(r["kind"] == "company" for r in rows), "blocked_words": sum(r["kind"] == "word" for r in rows),
                               "titles": len(eff["search"]["titles"]), "exclude": len(eff["search"]["exclude"]), "max": eff["search"]["max_per_run"], "strict": eff["location"]["strict"],
                               "level": eff["experience"]["level"], "years": eff["experience"]["max_years"]}))
    if cmd in ("stats", "stat"):
        from . import stats
        text, buttons = stats.home(db)
        return Reply(text, buttons=buttons)
    if cmd == "last":
        last = db.get("last_run")
        return Reply(M.job_list("Last search", "🔎", db.since(last["at"]) if last else [], "Nothing was sent in the last search"))
    if cmd in ("saved", "save"):
        return Reply(M.job_list("Saved", "⭐", db.with_status("saved"), "Nothing saved yet · tap ⭐ Save under a job"))
    if cmd in ("applied", "apply"):
        return Reply(M.job_list("Applied", "✅", db.with_status("applied"), "Nothing marked yet · tap ✅ Applied under a job"))
    if cmd in ("sites", "sources"):
        return Reply(M.sources(db.get("last_run") or {}))
    if cmd == "clear":
        return Reply(clear="all" if rest.lower() == "all" else "kept")
    if cmd in ("run", "search"):
        return Reply(start_run=True)
    if cmd == "block":
        if not rest:
            return Reply("Block whom? block Acme Corp · block #14 · or tap 🚫 under a job")
        db.block("company", rest)
        return Reply(M.H(f"🚫 {M.b('Blocked')} · {M.esc(rest)}", M.i("Posts from a company with exactly this name are skipped from now on")))
    if cmd == "blockword":
        if len(rest) < 3:
            return Reply("Give a word or phrase of 3 letters or more: blockword quick money")
        db.block("word", rest)
        return Reply(M.H(f"🚫 {M.b('Blocked word')} · {M.esc(rest)}", M.i("Any post with these words in its title, company or text is skipped")))
    if cmd == "unblock":
        if not rest:
            return Reply("Unblock whom? unblock Acme Corp")
        return Reply(f"Unblocked · {rest}" if db.unblock(rest) else f"'{rest}' is not on the list · send blocks to see it")
    if cmd in ("blocks", "blocklist", "blocked"):
        return Reply(M.blocks(db.blocks()))
    if cmd in ("titles", "keywords"):
        eff = effective(cfg, settings)
        return Reply(M.phrases(eff["search"]["titles"], eff["search"]["exclude"]))
    if cmd in ("title", "exclude") and len(args) >= 2 and args[0].lower() in ("add", "remove"):
        phrase = " ".join(args[1:]).lower(); kind = "titles" if cmd == "title" else "exclude"
        add, rem = settings.get(f"add_{kind}", []), settings.get(f"del_{kind}", [])
        if args[0].lower() == "add":
            save(**{f"add_{kind}": sorted(set(add) | {phrase}), f"del_{kind}": [x for x in rem if x != phrase]})
            return Reply(f"Looking for titles with '{phrase}' from the next search" if cmd == "title" else f"Skipping titles with '{phrase}' from the next search")
        save(**{f"add_{kind}": [x for x in add if x != phrase], f"del_{kind}": sorted(set(rem) | {phrase})})
        return Reply(f"No longer looking for '{phrase}'" if cmd == "title" else f"'{phrase}' is allowed again")
    if cmd == "age" and rest.isdigit() and 1 <= int(rest) <= 180:
        save(age=int(rest)); return Reply(f"Posts up to {rest} days old are included from the next search")
    if cmd == "max" and rest.isdigit() and 1 <= int(rest) <= 100:
        save(max=int(rest)); return Reply(f"Up to {rest} jobs per day")
    if cmd == "level" and rest.lower() in ("junior", "entry", "any", "all"):
        lvl = "junior" if rest.lower() in ("junior", "entry") else "any"; save(level=lvl)
        return Reply("Entry-level search · senior titles and posts asking for too many years are skipped" if lvl == "junior" else "Any level · no experience filter")
    if cmd == "years" and rest.isdigit() and int(rest) <= 15:
        save(years=int(rest)); return Reply(f"Posts asking for more than {rest} years of experience are skipped (when level is junior)")
    if cmd == "strict" and rest.lower() in ("on", "off"):
        save(strict=rest.lower() == "on")
        return Reply("Strict on · remote jobs that do not say where you must live are dropped" if rest.lower() == "on" else "Strict off · they are sent, marked ❔")
    if cmd == "pause":
        save(paused=True); return Reply("⏸ Paused · no daily search until you send resume")
    if cmd == "resume":
        save(paused=False); return Reply("▶️ Resumed · searching daily again")
    if cmd in ONE_JOB:
        return Reply(f"Which job? Reply to its message, or add its tag: {cmd} #14")
    return Reply(f"unknown command '{cmd}' · try help")
