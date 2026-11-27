"""More places that answer plain requests with no key: Workable's job search (every company that hires through Workable,
many UAE start-ups among them), Amazon's own careers search, and two boards that list only work-from-anywhere jobs."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from ..models import Job, text_of, when
from . import get

UAE = "United Arab Emirates"


def _queries(cfg) -> list[str]:
    main = list(cfg["search"]["queries"])
    return main + [q for q in cfg.get("jobspy", {}).get("more_queries", []) if q not in main]


def workable(cfg) -> list[Job]:
    out = []
    searches = [({"query": q, "location": UAE}, False) for q in _queries(cfg)] + [({"query": q, "workplace": "remote"}, True) for q in cfg["search"]["queries"]]
    for params, remote_search in searches:
        for r in get("https://jobs.workable.com/api/v1/jobs", params).json().get("jobs", []):
            if r.get("state") not in (None, "published"):
                continue
            where = "; ".join(r.get("locations") or []) or ", ".join(x for x in ((r.get("location") or {}).get("city"), (r.get("location") or {}).get("countryName")) if x)
            text = "\n".join(text_of(r.get(k)) for k in ("description", "requirementsSection") if r.get(k))
            out.append(Job("Workable", r.get("title", ""), (r.get("company") or {}).get("title", ""), r.get("url", ""), where,
                           True if r.get("workplace") == "remote" else (None if not remote_search else True), text, when(r.get("created")), open_listing=True))
    return out


def amazon(cfg) -> list[Job]:
    out = []
    for q in cfg["search"]["queries"]:
        d = get("https://www.amazon.jobs/en/search.json", {"base_query": q, "loc_query": UAE, "country": "ARE", "result_limit": 100, "sort": "recent"}).json()
        for r in d.get("jobs", []):
            try:
                posted = datetime.strptime(r.get("posted_date", ""), "%B %d, %Y").replace(tzinfo=timezone.utc)
            except ValueError:
                posted = None
            where = (r.get("normalized_location") or r.get("location") or "").replace(", ARE", f", {UAE}").replace("AE, ", f"{UAE}, ")
            text = "\n".join(text_of(r.get(k)) for k in ("description", "basic_qualifications", "preferred_qualifications") if r.get(k))
            out.append(Job("Amazon careers", r.get("title", ""), "Amazon", "https://www.amazon.jobs" + r.get("job_path", ""), where or UAE, None, text, posted, open_listing=True))
    return out


def workingnomads(cfg) -> list[Job]:
    return [Job("Working Nomads", r.get("title", ""), r.get("company_name", ""), r.get("url", ""), r.get("location", ""), True, text_of(r.get("description")), when(r.get("pub_date")))
            for r in get("https://www.workingnomads.com/api/exposed_jobs/").json()]


_ITEM = re.compile(r"<item>(.*?)</item>", re.S)


def _tag(item: str, tag: str) -> str:
    m = re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", item, re.S)
    v = m.group(1).strip() if m else ""
    return v[9:-3].strip() if v.startswith("<![CDATA[") else v


def anywhere(cfg) -> list[Job]:
    """realworkfromanywhere.com lists only jobs with no country limit. Its feed is not valid XML, so it is read by pattern."""
    out = []
    for item in _ITEM.findall(get("https://www.realworkfromanywhere.com/rss.xml", timeout=60).text):
        title, company = _tag(item, "title"), _tag(item, "author")
        if company and title.endswith(f" at {company}"):
            title = title[: -len(f" at {company}")]
        try:
            posted = parsedate_to_datetime(_tag(item, "pubDate"))
        except (TypeError, ValueError):
            posted = None
        out.append(Job("Real Work From Anywhere", title, company, _tag(item, "link"), "Anywhere in the World", True, text_of(_tag(item, "description")), posted))
    return out
