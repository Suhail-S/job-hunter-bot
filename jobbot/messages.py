"""How the bot's Telegram messages look. Same house style as the trading bot:

    line 1    one icon, then the bold subject and the job's tag (#14) as tap-to-copy code
    detail    one fact per line, label first; nothing that is not needed to decide
    source    the post's own words in a collapsed quote
    footers   hints in italic, last

Every builder returns Html; anything dynamic goes through esc(). plain() strips the markup for logs and tests.
"""
from __future__ import annotations

import html as _html
import json
import re
from datetime import datetime, timezone


class Html(str):
    """A message already written as Telegram HTML."""


def esc(s) -> str:
    return _html.escape(str(s), quote=False)


def H(*lines) -> Html:
    return Html("\n".join(str(l) for l in lines if l not in (None, "")))


def b(s) -> str: return f"<b>{esc(s)}</b>"
def i(s) -> str: return f"<i>{esc(s)}</i>"
def code(s) -> str: return f"<code>{esc(s)}</code>"
def quote(s, expandable: bool = True) -> str: return f"<blockquote{' expandable' if expandable else ''}>{esc(s)}</blockquote>"
def link(text, url) -> str: return f'<a href="{_html.escape(str(url), quote=True)}">{esc(text)}</a>'


_TAG = re.compile(r"</?(?:b|i|u|s|code|pre|blockquote|a)(?:\s[^>]*)?>")


def plain(m) -> str:
    return _html.unescape(_TAG.sub("", m)) if isinstance(m, Html) else str(m)


def to_html(m) -> str:
    return str(m) if isinstance(m, Html) else esc(m)


ICON = {"home": "🇦🇪", "open": "🌍", "unclear": "❔"}
KIND = {"home": "in the UAE", "open": "remote, open to the UAE", "unclear": "remote, check location"}
MARK = {"applied": "✅ applied", "saved": "⭐ saved", "hidden": "🙈 hidden"}


def tag(job_id) -> str:
    return f"#{job_id}"


def ago(iso: str | None, now: datetime | None = None) -> str:
    if not iso:
        return ""
    d = datetime.fromisoformat(iso); now = now or datetime.now(timezone.utc)
    h = max(0, (now - d).total_seconds() / 3600)
    return "today" if h < 20 else "yesterday" if h < 44 else f"{round(h / 24)} days ago"


def level_line(r) -> str | None:
    keys = r.keys() if hasattr(r, "keys") else r
    lvl = r["level"] if "level" in keys else ""
    name = {"junior": "🌱 junior / entry", "mid": "mid", "senior": "senior", "open": "open to all levels"}.get(lvl or "", "")
    return f"Level {name}" if name else None


def asks_line(r, max_years: int = 2) -> str:
    """What the post asks of you: years of experience and whether a Master's degree is needed. Always shown, so a post
    that could not be read says so instead of looking like it asks for nothing."""
    keys = r.keys() if hasattr(r, "keys") else r
    text = bool((r["description"] or "").strip())
    yrs = r["years"] if "years" in keys else None; deg = (r["masters"] if "masters" in keys else "") or ""
    if not text and yrs is None and not deg:
        return "Asks <i>not known: this site gave no job text, open the post to check</i>"
    y = (("no years of experience stated" if text else "years not known") if yrs is None else "no minimum experience" if yrs == 0 else
         f"{'⚠️ ' if yrs > max_years else ''}{yrs}+ years of experience")
    d = {"required": "⚠️ Master's degree required", "preferred": "Master's preferred, not required"}.get(deg, "no Master's degree asked" if text else "degree not checked")
    return f"Asks {y} · {d}"


def found_on(r) -> str:
    keys = r.keys() if hasattr(r, "keys") else r
    found = json.loads(r["found"]) if "found" in keys and r["found"] else [[r["source"], r["url"]]]
    return "Found on " + " · ".join(link(s, u) if u else esc(s) for s, u in found)


def job(r) -> Html:
    """One job. r is a row of the jobs table (or a dict with the same keys)."""
    notes = json.loads(r["notes"] or "[]")
    desc = (r["description"] or "").replace("\n", " ")
    return H(f"{ICON.get(r['verdict'], '•')} {link(r['title'], r['url']) if r['url'] else b(r['title'])} {code(tag(r['id']))}",
             f"Company {b(r['company'])}" if r["company"] else None,
             f"Where {esc(r['location'] or 'not stated')} · {KIND.get(r['verdict'], '')}",
             level_line(r),
             asks_line(r),
             f"Pay {esc(r['salary'])}" if r["salary"] else None,
             f"Posted {ago(r['posted'])}" if r["posted"] else None,
             found_on(r),
             *(f"⚠️ {esc(n)}" for n in notes),
             quote(desc[:500] + ("…" if len(desc) > 500 else "")) if desc else None)


def job_buttons(r, blocked: bool) -> dict:
    """Apply opens the post; Applied / Save / Block show what was done; Not interested takes the post out of the chat."""
    st = r["status"]; jid = r["id"]
    row1 = ([{"text": "Apply ↗", "url": r["url"]}] if r["url"] else []) + [
        {"text": "✅ Applied · undo" if st == "applied" else "✅ Applied", "callback_data": f"{'clear' if st == 'applied' else 'applied'}:{jid}"}]
    row2 = [{"text": "⭐ Saved · undo" if st == "saved" else "⭐ Save", "callback_data": f"{'clear' if st == 'saved' else 'save'}:{jid}"}]
    row2.append({"text": "👎 Not interested", "callback_data": f"hide:{jid}"})
    rows = [row1, row2]
    if r["company"]:
        rows.append([{"text": "🚫 Blocked · undo" if blocked else "🚫 Block company", "callback_data": f"{'unblock' if blocked else 'block'}:{jid}"}])
    return {"inline_keyboard": rows}


def more(r) -> Html:
    desc = r["description"] or "The source gave no description."
    return H(f"📄 {b(r['title'])} {code(tag(r['id']))}", f"{esc(r['company'])} · {esc(r['location'] or 'no location')}", quote(desc[:3300], expandable=False),
             link("Open the post", r["url"]) if r["url"] else None)


def summary(sent: list, stats: dict, waiting: int) -> Html:
    n = {k: sum(1 for j in sent if j.verdict == k) for k in ICON}
    errors = [f"⚠️ {esc(name)}: {esc(err[:120])}" for name, err in stats["errors"].items()]
    head = f"🔎 {b('Job search')} · {len(sent)} new" if sent else f"🔎 {b('Job search')} · nothing new today"
    return H(head,
             " · ".join(f"{ICON[k]} {n[k]} {KIND[k]}" for k in ICON if n[k]) if sent else None,
             f"Read {stats['read']:,} posts on {stats['sources_ok']} sites · {stats['title']} matched your titles",
             f"Left out: {stats.get('senior', 0)} too senior · {stats['location']} wrong location · {stats['old']} old · {stats.get('closed', 0)} closed · {stats['blocked']} blocked" if stats["title"] else None,
             f"{waiting} more are waiting for tomorrow (limit {stats['max']} a day · change with {code('max 60')})" if waiting else None,
             *errors,
             i("Under each job: Apply opens it, Applied / Save keep track, Not interested removes the post, Block company hides that company for good. Send help for everything else."))


def job_line(r) -> str:
    return f"{ICON.get(r['verdict'], '•')} {code(tag(r['id']))} {link(r['title'][:60], r['url']) if r['url'] else esc(r['title'][:60])} · {esc(r['company'][:30])}"


def job_list(title: str, icon: str, rows: list, empty: str) -> Html:
    return H(f"{icon} {b(title)} · {len(rows)}", *([job_line(r) for r in rows] or [esc(empty)]),
             i("Reply to a job's message, or add its tag: more #14 · applied #14 · block #14") if rows else None)


def status(d: dict) -> Html:
    last = d.get("last") or {}
    return H(f"📊 {b('Status')}" + (" · PAUSED" if d["paused"] else ""),
             f"Last search {esc(last.get('at', 'never')[:16].replace('T', ' '))} UTC · {last.get('sent', 0)} sent" if last else "No search has run yet",
             f"Next search every day at {esc(d['time'])} ({esc(d['tz'])})",
             f"Sent so far {b(d['sent'])} · applied {b(d['applied'])} · saved {b(d['saved'])}",
             f"Blocked {d['blocked_companies']} companies · {d['blocked_words']} words",
             i(f"Level {d.get('level', 'any')}" + (f" (up to {d.get('years')} years asked)" if d.get("level") == "junior" else "") + f" · titles {d['titles']} · excluded {d['exclude']} · up to {d['max']} a day · strict {'on' if d['strict'] else 'off'}"))


def sources(last: dict) -> Html:
    rows = [f"{'✅' if not s.get('error') else '⚠️'} {esc(name)} · {s['n']} posts" + (f" · {esc(s['error'][:90])}" if s.get("error") else "") for name, s in sorted(last.get("per_source", {}).items())]
    return H(f"🛰 {b('Sites')} · last search", *(rows or ["No search has run yet"]))


def blocks(rows: list) -> Html:
    comp = [code(r["label"]) for r in rows if r["kind"] == "company"]; words = [code(r["label"]) for r in rows if r["kind"] == "word"]
    return H(f"🚫 {b('Blocked')} · {len(rows)}", ("Companies: " + " · ".join(comp)) if comp else "No company blocked", ("Words: " + " · ".join(words)) if words else None,
             i("unblock NAME takes one off the list") if rows else None)


def phrases(titles: list, exclude: list) -> Html:
    return H(f"🎯 {b('Titles I look for')} · {len(titles)}", " · ".join(code(t) for t in titles), "", b("Titles I skip"), " · ".join(code(t) for t in exclude) or "none")


HELP = [
    ("Now", [("stats", "how many you applied to, turned down and blocked, with buttons to open each list"), ("status", "last search, totals, rules"), ("last", "the jobs from the last search"), ("run", "search right now"),
             ("saved", "jobs you saved"), ("applied", "jobs you applied to"), ("sites", "which sites answered last time")]),
    ("One job", [("applied #14", "mark it applied"), ("save #14", "keep it for later"), ("more #14", "the full description"),
                 ("clear #14", "undo applied / saved"), ("skip #14", "not interested: remove it from the chat"), ("block #14", "block the company that posted it")]),
    ("Blocking", [("block Acme Corp", "never show this company again"), ("blockword crypto trader", "skip any post that contains these words (a recruiter's name, a phone number)"),
                  ("unblock Acme Corp", "take it off the list"), ("blocks", "everything blocked")]),
    ("Rules", [("titles", "the job titles I look for and skip"), ("title add fraud analyst", "look for one more title"), ("title remove tableau", "stop looking for one"),
               ("exclude add senior", "skip titles with this word"), ("exclude remove senior", "allow it again"),
               ("level junior", "entry-level search: skip senior titles and posts asking for too many years"), ("level any", "no experience filter"),
               ("years 2", "the most years of experience a post may ask for"),
               ("age 30", "how many days old a post may be"), ("max 30", "most jobs sent per day"), ("strict on", "drop remote jobs that do not say where you must live"), ("strict off", "send them marked ❔"),
               ("pause", "no daily search"), ("resume", "search daily again")]),
    ("Extras", [("clear", "delete the messages here, except jobs you saved or applied to"), ("clear all", "delete everything here"), ("help", "this list")]),
]

REACTIONS = {"👍": "applied", "❤": "save", "👎": "hide", "👀": "more"}
MENU = [("stats", "Applied, not interested, blocked: counts and lists"), ("status", "Last search, totals, rules"), ("last", "Jobs from the last search"), ("run", "Search right now"), ("saved", "Jobs you saved"),
        ("applied", "Jobs you applied to"), ("blocks", "Everything blocked"), ("help", "All commands")]


def help_text() -> Html:
    lines = [f"📋 {b('Commands')} · tap one to copy it"]
    for name, cmds in HELP:
        lines += ["", b(name)] + [f"{code(c)}  {esc(d)}" for c, d in cmds]
    lines += ["", b("On one job"), "Use the buttons under it, or reply to its message with a command (applied, save, more, block), or use its tag.",
              "Or react to the message: 👍 applied · ❤ save · 👎 not interested · 👀 full description",
              "", b("Icons"), "🇦🇪 in the UAE · 🌍 remote and open to the UAE · ❔ remote, but check where you must live"]
    return Html("\n".join(lines))


def started(where: str, time: str, tz: str) -> Html:
    return H(f"📡 {b('Job hunter is connected')}", f"New jobs arrive in {esc(where)} every day at {esc(time)} ({esc(tz)})",
             i("Send run to search now, or help for the commands."))
