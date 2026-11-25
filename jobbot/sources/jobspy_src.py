"""LinkedIn, Indeed and Bayt through the open-source JobSpy scraper. These sites have no free API, so this is scraping:
it can be rate-limited or break when a site changes. Installed separately (scripts/setup_jobspy.sh)."""
from __future__ import annotations

import time

from ..filters import source_level
from ..models import Job, text_of, when
from . import Skip

NAMES = {"linkedin": "LinkedIn", "indeed": "Indeed", "bayt": "Bayt", "google": "Google Jobs", "glassdoor": "Glassdoor", "naukri": "Naukri"}


def _clean(v):
    return "" if v is None or v != v else v            # NaN != NaN


def _rows(df, remote_search: bool) -> list[Job]:
    out = []
    for r in df.to_dict("records"):
        g = lambda k: _clean(r.get(k))
        lo, hi = g("min_amount"), g("max_amount")
        pay = f"{g('currency') or ''} {int(lo):,}–{int(hi):,} {g('interval') or ''}".strip() if lo and hi else ""
        remote = bool(g("is_remote")) or remote_search
        out.append(Job(NAMES.get(str(g("site")), str(g("site")).title()), str(g("title")), str(g("company")), str(g("job_url")), str(g("location")),
                       remote or None, text_of(str(g("description"))), when(str(g("date_posted")) or None), pay, level=source_level(g("job_level"))))
    return out


def fetch(cfg) -> list[Job]:
    try:
        from jobspy import scrape_jobs
    except ImportError:
        raise Skip("not installed yet: run scripts/setup_jobspy.sh") from None
    c = cfg.get("jobspy", {}); hours = cfg["search"]["max_age_days"] * 24; n = c.get("results_per_search", 25)
    out, errors, tried = [], [], 0
    big = c.get("results_big", n); main = list(cfg["search"]["queries"])
    for q in main + [x for x in c.get("more_queries", []) if x not in main]:
        sites = c.get("sites", ["linkedin"]) if q in main else [s for s in c.get("sites", []) if s != "linkedin"]
        searches = [(site, dict(location=c.get("uae_location", "United Arab Emirates"), country_indeed="united arab emirates"), False) for site in sites]
        if "linkedin" in sites:
            searches += [("linkedin", dict(location=loc, is_remote=True), True) for loc in c.get("remote_locations", [])]
        for site, extra, remote_search in searches:
            tried += 1
            if site == "linkedin" and tried > 1:
                time.sleep(12)                     # LinkedIn answers 429 "blocked" when searches come too close together
            try:
                df = scrape_jobs(site_name=[site], search_term=q, results_wanted=n if site == "linkedin" else big, hours_old=hours, verbose=0, **extra)
                out += _rows(df, remote_search)
            except Exception as e:
                errors.append(f"{site}: {type(e).__name__}: {str(e)[:60]}")
    if errors and len(errors) == tried:
        raise RuntimeError(errors[0])
    fetch.failed = sorted(set(e.split(":")[0] for e in errors))
    return out


fetch.failed = []
