"""One function per site. Each takes the config and returns a list of Job; raising Skip means "not set up", any other
exception is reported in the daily summary without stopping the other sites."""
from __future__ import annotations

import time

import requests

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"


class Skip(Exception):
    """This source is switched on but cannot run (missing key or library)."""


def get(url: str, params: dict | None = None, headers: dict | None = None, timeout: int = 45) -> requests.Response:
    last = None
    for attempt in range(2):
        try:
            r = requests.get(url, params=params, headers={"User-Agent": UA, "Accept": "application/json, */*", **(headers or {})}, timeout=timeout)
            if r.status_code in (429, 500, 502, 503, 504) and attempt == 0:
                time.sleep(3); continue
            r.raise_for_status()
            return r
        except requests.RequestException as e:
            last = e
            if attempt == 0:
                time.sleep(2)
    raise last


def registry() -> dict:
    from . import ats, boards, gulf, hackernews, jobspy_src, jsearch, more
    return {
        "remoteok": ("RemoteOK", boards.remoteok), "remotive": ("Remotive", boards.remotive),
        "weworkremotely": ("We Work Remotely", boards.weworkremotely), "arbeitnow": ("Arbeitnow", boards.arbeitnow),
        "jobicy": ("Jobicy", boards.jobicy), "himalayas": ("Himalayas", boards.himalayas),
        "hackernews": ("Hacker News", hackernews.fetch), "companies": ("Company pages", ats.fetch),
        "jobspy": ("LinkedIn / Indeed / Bayt", jobspy_src.fetch), "foundit": ("Foundit Gulf", gulf.foundit), "tanqeeb": ("Tanqeeb", gulf.tanqeeb), "jsearch": ("Google for Jobs", jsearch.fetch),
        "workable": ("Workable", more.workable), "amazon": ("Amazon careers", more.amazon),
        "workingnomads": ("Working Nomads", more.workingnomads), "anywhere": ("Real Work From Anywhere", more.anywhere),
    }
