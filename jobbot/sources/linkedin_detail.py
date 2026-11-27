"""LinkedIn search results come without the job text. For the few jobs about to be sent, read each one's public page to get
the description and LinkedIn's own seniority level, so the experience check can work on them too."""
from __future__ import annotations

import re

import requests

from ..filters import source_level
from ..models import Job, text_of
from . import get

_ID = re.compile(r"linkedin\.com/jobs/view/(?:[^/?]*-)?(\d+)")
_DESC = re.compile(r'<div class="show-more-less-html__markup[^"]*"[^>]*>(.*?)</div>', re.S)
_LEVEL = re.compile(r"Seniority level\s*</h3>\s*<span[^>]*>\s*([^<]+?)\s*</span>")


def needs_detail(job: Job) -> bool:
    return not job.description and bool(_ID.search(job.url))


def add_detail(job: Job) -> None:
    """Fills job.description and job.level. Raises when LinkedIn does not answer (rate limit)."""
    try:
        html = get(f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{_ID.search(job.url).group(1)}", timeout=30).text
    except requests.HTTPError as e:
        if e.response is not None and e.response.status_code in (404, 410):     # LinkedIn deleted the post: the link opens
            job.closed = True; return                                           # "Unable to load the page" (4 such sent on 11/27)
        raise
    m = _DESC.search(html)
    job.description = text_of(m.group(1)) if m else ""
    job.closed = 'class="apply-button' not in html          # a post that stopped taking applications is shown without its Apply button
    lines = text_of(html).split("\n")
    who = next((lines[k + 1] for k, l in enumerate(lines[:-1]) if l.startswith("Direct message the job poster")), "")
    if who and len(who) < 60:
        job.description = f"Posted by {who}.\n{job.description}"       # shown in the post, and lets "blockword <name>" block a recruiter
    lv = _LEVEL.search(html)
    if lv and not job.level:
        job.level = source_level(lv.group(1))
