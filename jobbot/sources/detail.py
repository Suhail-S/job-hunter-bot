"""Search results from LinkedIn and Bayt come without the job text. For the jobs about to be sent, read the public page of
one of the sites the job was seen on, so the experience check (years asked) and the scam check can work on it. Bayt pages are
read first (no rate limit, full text); LinkedIn when there is no Bayt link, since LinkedIn also gives its own seniority level
and whether the post still takes applications. On 11/25 "MIS & Reporting Analyst" (5 years asked) went out unchecked because
it had been found on Bayt first and only the LinkedIn copy was ever read."""
from __future__ import annotations

import json
import re

from ..models import Job, text_of
from . import get
from .linkedin_detail import _ID as _LINKEDIN, add_detail as add_linkedin

_BAYT = re.compile(r"bayt\.com/[^\s\"']*/jobs/", re.I)
_TANQEEB = re.compile(r"tanqeeb\.com/.*/jobs/", re.I)
_SMART = re.compile(r"jobs\.smartrecruiters\.com/([^/]+)/(\d+)", re.I)
_LDJSON = re.compile(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', re.S)
_BAYT_FIELD = re.compile(r'data-jb-field="(description|skills)"[^>]*>(.*?)</div>\s*</div>', re.S)


def links(job: Job) -> list[str]:
    return [u for u in [job.url] + [u for _, u in (job.found or [])] if u]


def only_linkedin(job: Job) -> bool:
    """LinkedIn is the only place this job's text can be read (it is the site that rate-limits)."""
    return not any(_BAYT.search(u) or _TANQEEB.search(u) or _SMART.search(u) for u in links(job))


def needs_detail(job: Job, linkedin: bool = True) -> bool:
    """No text yet, and at least one link we know how to read. linkedin=False: not counting LinkedIn links."""
    return not job.description and any(_BAYT.search(u) or _TANQEEB.search(u) or _SMART.search(u) or (linkedin and _LINKEDIN.search(u)) for u in links(job))


def add_bayt(job: Job, url: str) -> None:
    html = get(url, timeout=30, headers={"Accept": "text/html"}).text
    parts = [text_of(body) for _, body in _BAYT_FIELD.findall(html)]
    job.description = "\n".join(p for p in parts if p)


def add_posting(job: Job, url: str) -> None:
    """A page that carries the standard JobPosting block (Tanqeeb does): take the description from it."""
    html = get(url, timeout=30, headers={"Accept": "text/html"}).text
    for block in _LDJSON.findall(html):
        try:
            d = json.loads(block)
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("@type") == "JobPosting" and d.get("description"):
            job.description = text_of(d["description"]); return


def add_detail(job: Job) -> str:
    """Fills job.description (and, from LinkedIn, job.level and job.closed). Returns the site read. Raises when the site
    does not answer, so the caller can stop reading for today."""
    us = links(job)
    bayt = next((u for u in us if _BAYT.search(u)), None)
    if bayt:
        add_bayt(job, bayt)
        if job.description:
            return "Bayt"
    tq = next((u for u in us if _TANQEEB.search(u)), None)
    if tq:
        add_posting(job, tq)
        if job.description:
            return "Tanqeeb"
    sr = next((m for m in (_SMART.search(u) for u in us) if m), None)
    if sr:
        d = get(f"https://api.smartrecruiters.com/v1/companies/{sr.group(1)}/postings/{sr.group(2)}", timeout=30).json()
        sections = ((d.get("jobAd") or {}).get("sections") or {})
        job.description = "\n".join(text_of((sections.get(k) or {}).get("text")) for k in ("jobDescription", "qualifications") if sections.get(k))
        if job.description:
            return "SmartRecruiters"
    li = next((u for u in us if _LINKEDIN.search(u)), None)
    if li:
        keep = job.url; job.url = li
        try:
            add_linkedin(job)
        finally:
            job.url = keep
        return "LinkedIn"
    return ""
