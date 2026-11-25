"""Remote job boards with a free public feed. All of them list remote jobs only."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

from ..filters import source_level
from ..models import Job, text_of, when
from . import get


def _pay(lo, hi, cur="USD") -> str:
    try:
        lo, hi = int(float(lo or 0)), int(float(hi or 0))
    except (TypeError, ValueError):
        return ""
    return f"{cur} {lo:,}–{hi:,}" if lo and hi else f"{cur} {lo or hi:,}" if (lo or hi) else ""


def remoteok(cfg) -> list[Job]:
    rows = get("https://remoteok.com/api").json()
    return [Job("RemoteOK", r.get("position", ""), r.get("company", ""), r.get("url") or r.get("apply_url", ""), r.get("location", ""), True,
                text_of(r.get("description")), when(r.get("date")), _pay(r.get("salary_min"), r.get("salary_max")))
            for r in rows if isinstance(r, dict) and r.get("position")]


def remotive(cfg) -> list[Job]:
    rows = get("https://remotive.com/api/remote-jobs").json().get("jobs", [])
    return [Job("Remotive", r["title"], r.get("company_name", ""), r["url"], r.get("candidate_required_location", ""), True,
                text_of(r.get("description")), when(r.get("publication_date")), r.get("salary") or "") for r in rows]


def weworkremotely(cfg) -> list[Job]:
    root = ET.fromstring(get("https://weworkremotely.com/remote-jobs.rss").content)
    out = []
    for it in root.iter("item"):
        f = lambda tag: (it.findtext(tag) or "").strip()
        company, _, title = f("title").partition(": ")
        if not title:
            company, title = "", f("title")
        try:
            posted = parsedate_to_datetime(f("pubDate"))
        except (TypeError, ValueError):
            posted = None
        out.append(Job("We Work Remotely", title, company, f("link"), " ".join(x for x in (f("region"), f("country")) if x), True, text_of(f("description")), posted))
    return out


def arbeitnow(cfg) -> list[Job]:
    out = []
    for page in (1, 2):
        for r in get("https://www.arbeitnow.com/api/job-board-api", {"page": page}).json().get("data", []):
            out.append(Job("Arbeitnow", r["title"], r.get("company_name", ""), r["url"], r.get("location", ""), bool(r.get("remote")),
                           text_of(r.get("description")), when(r.get("created_at"))))
    return out


def jobicy(cfg) -> list[Job]:
    out = []
    for tag in cfg.get("jobicy", {}).get("tags", ["data"]):
        for r in get("https://jobicy.com/api/v2/remote-jobs", {"count": 50, "tag": tag}).json().get("jobs", []):
            out.append(Job("Jobicy", r["jobTitle"], r.get("companyName", ""), r["url"], r.get("jobGeo", ""), True,
                           text_of(r.get("jobDescription") or r.get("jobExcerpt")), when(r.get("pubDate")),
                           _pay(r.get("salaryMin"), r.get("salaryMax"), r.get("salaryCurrency") or "USD"), level=source_level(r.get("jobLevel"))))
    return out


def himalayas(cfg) -> list[Job]:
    out = []
    for q in cfg["search"]["queries"]:
        for page in (1, 2):
            rows = get("https://himalayas.app/jobs/api/search", {"q": q, "page": page}).json().get("jobs", [])
            for r in rows:
                where = ", ".join(r.get("locationRestrictions") or []) or "Worldwide"     # no restriction listed = hires anywhere
                out.append(Job("Himalayas", r["title"], r.get("companyName", ""), r.get("applicationLink") or r.get("guid", ""), where, True,
                               text_of(r.get("description") or r.get("excerpt")), when(r.get("pubDate")),
                               _pay(r.get("minSalary"), r.get("maxSalary"), r.get("currency") or "USD"), level=source_level(r.get("seniority"))))
            if len(rows) < 20:
                break
    return out
