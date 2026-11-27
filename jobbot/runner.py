"""The daily search: read every site, keep what fits, send what is new."""
from __future__ import annotations

import fcntl
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from . import messages as M
from .config import DATA, effective, load_config
from .db import DB
from .filters import NATIONALS_NOTE, Blocklist, nationals, other_language, experience, fresh, judge, phrase_re, scam_signs, title_ok
from .models import Job, clean_title, norm, same_company, same_text, shingles
from .sources import Skip, registry

ORDER = {"home": 0, "open": 1, "unclear": 2}


def log(msg: str):
    print(f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def collect(cfg: dict) -> tuple[list[Job], dict]:
    """Every enabled site, side by side. One site failing never stops the others."""
    reg = registry(); on = [k for k, v in cfg.get("sources", {}).items() if v and k in reg]
    per = {}

    def one(key):
        name, fn = reg[key]; t = time.time()
        try:
            jobs = fn(cfg)
            failed = getattr(fn, "failed", [])
            per[name] = {"n": len(jobs), "error": ("no answer from " + ", ".join(failed[:6])) if failed else "", "secs": round(time.time() - t, 1)}
            return jobs
        except Skip as e:
            per[name] = {"n": 0, "error": str(e), "skipped": True, "secs": 0}
        except Exception as e:
            per[name] = {"n": 0, "error": f"{type(e).__name__}: {str(e)[:100]}", "secs": round(time.time() - t, 1)}
        return []

    with ThreadPoolExecutor(8) as ex:
        jobs = [j for batch in ex.map(one, on) for j in batch]
    return jobs, per


def select(jobs: list[Job], cfg: dict, db: DB, why: list | None = None) -> tuple[list[Job], dict]:
    """The jobs to send, best first, and the counts for the summary. `why` collects (job, reason) for everything dropped."""
    import jobbot.models as _m
    _m.ALIASES[:] = [{norm(x) for x in g} for g in cfg["search"].get("same_employer", [])]
    s = cfg["search"]; inc = phrase_re(s["titles"]); exc = phrase_re(s["exclude"]); blocks = Blocklist(db.block_rows())
    st = {"read": len(jobs), "title": 0, "old": 0, "blocked": 0, "location": 0, "seen": 0, "senior": 0, "dupes": 0, "closed": 0}
    drop = lambda j, reason: why.append((j, reason)) if why is not None else None
    keep, too_senior_keys = [], set()
    for j in jobs:
        if not j.title or not title_ok(j.title if not j.freeform else j.title.partition("|")[2] or j.title, inc, exc):     # free text: skip the company name before the first |
            continue
        lang = other_language(j.title, s.get("languages", ["English"]))
        if lang:                                     # "Zulu Language Specialist - AI Trainer": a language you do not speak
            continue
        st["title"] += 1
        if not fresh(j, s.get("max_age_open_days", 120) if j.open_listing else s["max_age_days"]):
            st["old"] += 1; continue
        too_senior = experience(j, cfg.get("experience", {}))
        if too_senior:
            st["senior"] += 1; too_senior_keys.add(j.key); drop(j, too_senior); continue
        hit = blocks.hit(j)
        if hit:
            st["blocked"] += 1; drop(j, f"blocked {hit}"); continue
        verdict, note = judge(j, cfg["location"])
        if verdict is None or (verdict == "unclear" and cfg["location"].get("strict")):
            st["location"] += 1; drop(j, note or "location unclear (strict)"); continue
        j.verdict = verdict
        j.notes = ([note] if note else []) + [f"Possible scam: {x}" for x in scam_signs(j)] + relay_note(j)
        keep.append(j)
    keep.sort(key=lambda j: (ORDER[j.verdict], j.level != "junior", -(j.posted.timestamp() if j.posted else 0)))     # within a group, junior posts first
    out, by_title = [], {}
    for j in keep:
        if j.key in too_senior_keys:                 # the same job on a site that shows its text asked for too much experience
            st["senior"] += 1; drop(j, "too senior on another site"); continue
        if db.seen(j):
            st["seen"] += 1; continue
        twins = by_title.setdefault(clean_title(j.title), [])
        mine = shingles(j.description) if j.description else None
        twin = next((k for k in twins if (j.url and k.url == j.url) or k.key == j.key or same_company(k.company, j.company)
                     or (mine and k.description and same_text(mine, shingles(k.description)))), None)
        if twin is None:
            j.found = [(j.source, j.url)]; twins.append(j); out.append(j); continue
        st["dupes"] += 1                             # same job on another site: one post, both sites named
        if j.source not in [s for s, _ in twin.found]:
            twin.found.append((j.source, j.url))
        if not twin.description and j.description:
            twin.description, twin.years = j.description, j.years
        twin.level = twin.level or j.level; twin.salary = twin.salary or j.salary
    return out, st


RELAY_NOTE = "Copied from LinkedIn by Tanqeeb: I could not check that the original post is still up"


def relay_note(j: Job) -> list[str]:
    """Tanqeeb hides the LinkedIn link behind its login, so a post LinkedIn has deleted cannot be told from a live one."""
    return [RELAY_NOTE] if all(site == "LinkedIn via Tanqeeb" for site, _ in (j.found or [(j.source, j.url)])) else []


def with_details(new: list[Job], cfg: dict, db: DB, cap: int, st: dict, remember: bool, why: list | None = None) -> list[Job]:
    """Reads the full post of LinkedIn jobs among the first `cap` and drops the ones that turn out too senior or not open
    to you. Jobs beyond the cap are left as they are; they are read on the day their turn comes."""
    from .sources.detail import add_detail, needs_detail, only_linkedin
    out, fetched, ok, li_ok, fails = [], 0, True, True, 0
    for j in new:
        if len(out) < cap and ok and fetched < 80 and needs_detail(j, linkedin=li_ok):
            try:
                add_detail(j); fetched += 1; time.sleep(1.5)
            except Exception as e:
                # LinkedIn refusing (429) must not stop the reading of Bayt, Tanqeeb and company pages
                if only_linkedin(j):
                    li_ok = False; log(f"  LinkedIn stopped answering after {fetched} posts: its remaining posts go out unread")
                else:
                    fails += 1; ok = fails < 3; log(f"  could not read {j.url[:60]}: {type(e).__name__}")
            else:
                reason = "no longer accepting applications" if j.closed else experience(j, cfg.get("experience", {}))
                kind = "closed" if j.closed else "senior"
                if not reason and db.seen(j):                # now that its text is known: the same post was already sent under another name
                    reason, kind = "same job already sent", "seen"
                if not reason and j.description:             # ...or is about to be, earlier in this same batch
                    mine = shingles(j.description)
                    twin = next((k for k in out if k.description and clean_title(k.title) == clean_title(j.title) and same_text(mine, shingles(k.description))), None)
                    if twin is not None:
                        if j.source not in [x for x, _ in twin.found]:
                            twin.found.append((j.source, j.url))
                        st["dupes"] += 1
                        if remember:
                            db.skip(j, "same job as another post in this batch")
                        continue
                if not reason:
                    verdict, note = judge(j, cfg["location"])
                    if verdict is None:
                        reason, kind = note, "location"
                if reason:
                    st[kind] += 1
                    if why is not None:
                        why.append((j, reason))
                    if remember:
                        db.skip(j, reason)
                    continue
                j.notes = [n for n in j.notes if not n.startswith("Possible scam") and n not in (NATIONALS_NOTE, RELAY_NOTE)] + ([note] if note else []) + [f"Possible scam: {x}" for x in scam_signs(j)] + relay_note(j)
        if len(out) < cap and needs_detail(j):       # the site refused: sent anyway, but say it was not checked
            j.notes.append("Could not read the full post: it may be closed or ask for more experience")
        out.append(j)
    if fetched:
        log(f"  read {fetched} posts in full, kept {len(out)} of {len(new)}")
    return out


def run(dry_run: bool = False, force: bool = False, limit: int | None = None, show_why: bool = False) -> int:
    DATA.mkdir(parents=True, exist_ok=True)
    lock = open(DATA / "run.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log("a search is already running"); return 1
    db = DB(DATA / "jobs.db"); settings = db.settings()
    if settings.get("paused") and not (force or dry_run):
        log("paused: no search"); return 0
    cfg = effective(load_config(), settings)
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    jobs, per = collect(cfg)
    for name, s in sorted(per.items()):
        log(f"  {name}: {s['n']} posts in {s['secs']}s" + (f" · {s['error']}" if s["error"] else ""))
    why = [] if show_why else None
    new, st = select(jobs, cfg, db, why)
    cap = limit or cfg["search"]["max_per_run"]
    new = with_details(new, cfg, db, cap, st, remember=not dry_run, why=why)
    new.sort(key=lambda j: (ORDER[j.verdict], j.level != "junior", -(j.posted.timestamp() if j.posted else 0)))
    chosen, waiting = new[:cap], max(0, len(new) - cap)
    st.update(max=cap, sources_ok=sum(1 for s in per.values() if s["n"]), errors={n: s["error"] for n, s in per.items() if s["error"] and not s.get("skipped")})
    log(f"read {st['read']} · title match {st['title']} · too senior {st['senior']} · closed {st['closed']} · old {st['old']} · blocked {st['blocked']} · wrong location {st['location']} · same job on two sites {st['dupes']} · already sent {st['seen']} · new {len(new)}")

    if dry_run:
        for j in chosen:
            print(f"\n{M.ICON[j.verdict]} {j.title} · {j.company}\n   {j.location or 'no location'} · {' + '.join(s for s, _ in j.found)} · {j.posted:%Y-%m-%d}" if j.posted else f"\n{M.ICON[j.verdict]} {j.title} · {j.company}\n   {j.location or 'no location'} · {' + '.join(s for s, _ in j.found)}")
            print(f"   {j.url}" + "".join(f"\n   ! {n}" for n in j.notes))
        for j, reason in (why or []):
            print(f"  dropped: {j.title[:60]} · {j.company[:25]} · {j.source} -> {reason}")
        print("\n" + M.plain(M.summary(chosen, st, waiting)))
        return 0

    from .telegram import Telegram, TelegramError
    tg = Telegram(); tg.log = db.remember_msg
    if not tg.chat_id:
        log("TELEGRAM_CHAT_ID is not set: run ./jobbot.sh setup"); return 1
    gap = 3.2 if tg.chat_id.startswith("-") else 1.1          # Telegram allows 20 messages a minute in a group, about 1 a second in a private chat
    sent = []
    for j in chosen:
        jid = db.add(j)
        try:
            m = tg.send(M.job(db.job(jid)), M.job_buttons(db.job(jid), False))
        except TelegramError as e:
            db.drop(jid); log(f"send failed, stopping: {e}"); st["errors"]["Telegram"] = str(e); break
        db.set_msg(jid, m["message_id"]); sent.append(j); time.sleep(gap)
    waiting = len(new) - len(sent)
    db.put("last_run", {"at": started, "sent": len(sent), "per_source": per, "stats": {k: v for k, v in st.items() if k != "errors"}})
    try:
        tg.send(M.summary(sent, st, waiting))
    except TelegramError as e:
        log(f"summary not sent: {e}"); return 1
    log(f"sent {len(sent)} jobs, {waiting} waiting")
    return 0


def recheck() -> int:
    """Goes over the jobs still in the chat with today's rules: reads any post that has no text yet, works out again what it
    asks for, and rewrites its message. Jobs that would no longer be sent get a line saying why (they are not removed)."""
    import json
    from .sources.detail import add_detail, needs_detail
    from .telegram import Telegram, TelegramError
    db = DB(DATA / "jobs.db"); cfg = effective(load_config(), db.settings()); tg = Telegram()
    rows = db.c.execute("SELECT * FROM jobs WHERE msg_id IS NOT NULL ORDER BY id").fetchall()
    changed = flagged = 0
    for r in rows:
        j = Job(r["source"], r["title"], r["company"], r["url"], r["location"], None, r["description"] or "", level=r["level"] or "")
        j.min_years, j.masters_hint = r["min_years"], r["masters_hint"] or ""      # what the site's own fields said
        if not j.description and j.min_years is None:    # sent before those fields were stored: keep what was shown
            j.min_years, j.masters_hint = r["years"], r["masters"] or ""
        j.found = json.loads(r["found"]) if r["found"] else [(r["source"], r["url"])]
        if needs_detail(j):
            try:
                add_detail(j); time.sleep(1.5)
            except Exception as e:
                log(f"  #{r['id']} not read: {type(e).__name__}")
        why = "no longer accepting applications" if j.closed else experience(j, cfg["experience"])
        nat = nationals(j) if r["verdict"] == "home" else ""
        why = why or ("UAE nationals only" if nat == "only" else None)
        notes = [n for n in json.loads(r["notes"] or "[]") if not n.startswith(("I would skip", "Could not read")) and n != NATIONALS_NOTE]
        if nat == "mention":
            notes.append(NATIONALS_NOTE)
        notes = [n for n in notes if not n.startswith("Possible scam")] + [f"Possible scam: {x}" for x in scam_signs(j)]
        if why:
            notes.append(f"I would skip this one now: {why}"); flagged += 1
        new = (j.description[:6000], j.years, j.masters, j.level, json.dumps(notes))
        if new == (r["description"], r["years"], r["masters"] or "", r["level"] or "", r["notes"]):
            continue
        db.c.execute("UPDATE jobs SET description=?, years=?, masters=?, level=?, notes=? WHERE id=?", (*new, r["id"])); db.c.commit()
        row = db.job(r["id"])
        try:
            tg.call("editMessageText", chat_id=tg.chat_id, message_id=row["msg_id"], text=M.to_html(M.job(row))[:4096], parse_mode="HTML",
                    link_preview_options={"is_disabled": True}, reply_markup=M.job_buttons(row, db.is_blocked(row["company"])))
            changed += 1; log(f"  #{r['id']} {r['title'][:40]} -> years {j.years}, masters {j.masters or 'no'}" + (f" · {why}" if why else ""))
        except TelegramError as e:
            if "not modified" not in str(e):
                log(f"  #{r['id']} message not updated: {e}")
        time.sleep(1.1)
    log(f"rechecked {len(rows)} jobs in the chat · {changed} messages rewritten · {flagged} would be skipped now")
    return 0
