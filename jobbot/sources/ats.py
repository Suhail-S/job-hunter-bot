"""Company career pages hosted on Greenhouse, Lever or Ashby: read straight from the company, no middleman."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from ..models import Job, text_of, when
from . import get


def greenhouse(board: str) -> list[Job]:
    d = get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs", {"content": "true"}, timeout=90).json()
    return [Job(f"{r.get('company_name') or board} careers", r["title"], r.get("company_name") or board.title(), r["absolute_url"],
                (r.get("location") or {}).get("name", ""), None, text_of(r.get("content")), when(r.get("first_published") or r.get("updated_at")))
            for r in d.get("jobs", [])]


def lever(board: str) -> list[Job]:
    out = []
    for r in get(f"https://api.lever.co/v0/postings/{board}", {"mode": "json"}, timeout=90).json():
        cat = r.get("categories") or {}
        where = "; ".join(dict.fromkeys([cat.get("location") or "", *(cat.get("allLocations") or [])]))
        wt = r.get("workplaceType")
        out.append(Job(f"{board.title()} careers", r["text"], board.title(), r["hostedUrl"], where, True if wt == "remote" else None if not wt or wt == "unspecified" else False,
                       r.get("descriptionPlain") or text_of(r.get("description")), when(r.get("createdAt"))))
    return out


def ashby(board: str) -> list[Job]:
    d = get(f"https://api.ashbyhq.com/posting-api/job-board/{board}", timeout=120).json()
    out = []
    for r in d.get("jobs", []):
        if r.get("isListed") is False:
            continue
        where = "; ".join(dict.fromkeys([r.get("location") or "", *[s.get("location", "") for s in r.get("secondaryLocations") or []]]))
        out.append(Job(f"{board.title()} careers", r["title"], board.title(), r["jobUrl"], where, bool(r.get("isRemote")) or None,
                       r.get("descriptionPlain") or text_of(r.get("descriptionHtml")), when(r.get("publishedAt"))))
    return out


def smartrecruiters(board: str) -> list[Job]:
    """A company's UAE openings on SmartRecruiters. The list has no job text; sources/detail.py reads it before sending."""
    d = get(f"https://api.smartrecruiters.com/v1/companies/{board}/postings", {"country": "ae", "limit": 100}).json()
    out = []
    for r in d.get("content", []):
        loc = r.get("location") or {}
        where = ", ".join(x for x in (loc.get("city"), "United Arab Emirates") if x)
        out.append(Job(f"{(r.get('company') or {}).get('name') or board} careers", r.get("name", ""), (r.get("company") or {}).get("name") or board,
                       f"https://jobs.smartrecruiters.com/{board}/{r['id']}", where, True if loc.get("remote") else None, "", when(r.get("releasedDate"))))
    return out


def fetch(cfg) -> list[Job]:
    """Every company page in config.toml. These are the employers' own lists, so a job on them is still open."""
    jobs = _fetch(cfg)
    for j in jobs:
        j.open_listing = True
    return jobs


def _fetch(cfg) -> list[Job]:
    comp = cfg.get("companies", {})
    tasks = [(greenhouse, b) for b in comp.get("greenhouse", [])] + [(lever, b) for b in comp.get("lever", [])] + [(ashby, b) for b in comp.get("ashby", [])] + [(smartrecruiters, b) for b in comp.get("smartrecruiters", [])]
    out, failed = [], []

    def one(t):
        try:
            return t[0](t[1])
        except Exception as e:
            failed.append(f"{t[1]} ({type(e).__name__})")
            return []

    with ThreadPoolExecutor(6) as ex:
        for jobs in ex.map(one, tasks):
            out += jobs
    if failed and len(failed) == len(tasks):
        raise RuntimeError("no company page answered")
    fetch.failed = failed            # read by the runner for the summary
    return out


fetch.failed = []
