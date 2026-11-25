"""Google for Jobs through the JSearch API on RapidAPI (it gathers LinkedIn, Indeed, Bayt, GulfTalent, company sites...).
Needs RAPIDAPI_KEY in .env. The free plan allows 200 requests a month, so the query list in config.toml is short."""
from __future__ import annotations

import os

from ..models import Job, when
from . import Skip, get


def fetch(cfg) -> list[Job]:
    key = os.environ.get("RAPIDAPI_KEY")
    if not key:
        raise Skip("no RAPIDAPI_KEY in .env")
    days = cfg["search"]["max_age_days"]; out = []
    for q in cfg.get("jsearch", {}).get("queries", []):
        remote = "remote" in q.lower()
        p = {"query": q, "page": 1, "num_pages": 1, "date_posted": "today" if days <= 1 else "3days" if days <= 3 else "week"}
        if remote:
            p["work_from_home"] = "true"
        else:
            p["country"] = "ae"
        d = get("https://jsearch.p.rapidapi.com/search", p, {"X-RapidAPI-Key": key, "X-RapidAPI-Host": "jsearch.p.rapidapi.com"}).json()
        for r in d.get("data", []):
            country = {"AE": "United Arab Emirates"}.get(r.get("job_country"), r.get("job_country") or "")
            where = ", ".join(x for x in (r.get("job_city"), country) if x) or (r.get("job_location") or "")
            out.append(Job(r.get("job_publisher") or "Google Jobs", r.get("job_title", ""), r.get("employer_name", ""), r.get("job_apply_link") or r.get("job_google_link", ""),
                           where, bool(r.get("job_is_remote")) or (remote or None), r.get("job_description") or "", when(r.get("job_posted_at_datetime_utc"))))
    return out
