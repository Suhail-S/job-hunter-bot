"""Gulf job boards that answer plain requests, no key needed. Both also relay jobs from other boards (Foundit lists many
LinkedIn posts, Tanqeeb lists Naukri Gulf and others), and both state the years of experience a job asks for as a field,
so the experience check works even without the job text."""
from __future__ import annotations

import html as _html
import re
from datetime import datetime, timezone

from ..models import Job, when
from . import get

_NUMS = re.compile(r"\d{1,2}")


def _queries(cfg) -> list[str]:
    main = list(cfg["search"]["queries"])
    return main + [q for q in cfg.get("jobspy", {}).get("more_queries", []) if q not in main]


def min_years(text: str | None) -> int | None:
    """'4-6 Years' -> 4 · 'Up to 5 years' -> 0 · 'More than 3 years' -> 3 · '' -> None (not stated)."""
    t = (text or "").lower()
    n = _NUMS.findall(t)
    if not n:
        return 0 if re.search(r"fresh|no experience|entry", t) else None
    return 0 if re.search(r"up to|less than|under|max", t) and len(n) == 1 else int(n[0])


def foundit(cfg) -> list[Job]:
    out = []
    for q in _queries(cfg):
        start = 0
        while start < 100:
            d = get("https://www.founditgulf.com/middleware/jobsearch", {"sort": 1, "limit": 50, "start": start, "query": q, "locations": "uae"},
                    {"Referer": "https://www.founditgulf.com/srp/results"}).json().get("jobSearchResponse", {})
            rows = [r for r in d.get("data", []) if r.get("title")]
            for r in rows:
                if str(r.get("isJobActive", "True")).lower() == "false":
                    continue
                url = r.get("applyUrl") or r.get("redirectUrl") or ("https://www.founditgulf.com" + (r.get("seoJdUrl") or r.get("jdUrl") or ""))
                j = Job("Foundit Gulf", r["title"], r.get("companyName") or "", url, r.get("locations") or "", None, "", when(r.get("createdAt")))
                j.min_years = min_years(r.get("exp")); out.append(j)
            total = ((d.get("meta") or {}).get("paging") or {}).get("total", 0)
            start += 50
            if not rows or start >= total:
                break
    return out


_CARD = re.compile(r"<[^>]+data-job-name=\"[^>]*>")
_ATTR = re.compile(r'data-job-([a-z-]+)=(?:"([^"]*)"|\'([^\']*)\')')


def tanqeeb(cfg) -> list[Job]:
    out = []
    for q in _queries(cfg):
        for page in (1, 2):
            page_html = get("https://uae.tanqeeb.com/jobs/search", {"keywords": q, "page_no": page}, {"Accept": "text/html"}).text
            cards = _CARD.findall(page_html)
            for card in cards:
                a = {k: _html.unescape(v1 or v2) for k, v1, v2 in _ATTR.findall(card)}
                if a.get("closed") == "1" or a.get("local-only") or re.search(r"emirat|uae", a.get("nationality", ""), re.I):
                    continue                                   # closed, or kept for nationals
                try:
                    posted = datetime.strptime(a.get("date", ""), "%d %B %Y").replace(tzinfo=timezone.utc)
                except ValueError:
                    posted = None
                place = a.get("workplace-location") or a.get("location") or "UAE"
                via = a.get("source") or ""
                j = Job(f"{via} via Tanqeeb" if via and via.lower() != "tanqeeb" else "Tanqeeb", a.get("name", ""), "" if a.get("confidential") == "1" else a.get("company", ""),
                        a.get("share-url") or "https://uae.tanqeeb.com" + a.get("url", ""), place if re.search(r"uae|emirates", place, re.I) else f"{place}, UAE",
                        True if a.get("workplace", "").lower() == "remote" else None, "", posted)
                j.min_years = min_years(a.get("experience"))
                j.masters_hint = "required" if re.search(r"master|mba|phd|doctor", a.get("education", ""), re.I) else ""
                out.append(j)
            if len(cards) < 20:
                break
    return out
