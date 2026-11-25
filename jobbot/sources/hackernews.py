"""The monthly "Ask HN: Who is hiring?" thread. Each top-level comment is one company's post, written as free text,
usually starting "Company | Role | Location | REMOTE ..."."""
from __future__ import annotations

import re

from ..models import Job, text_of, when
from . import get

API = "https://hn.algolia.com/api/v1/search_by_date"


def fetch(cfg) -> list[Job]:
    threads = get(API, {"tags": "story,author_whoishiring", "hitsPerPage": 6}).json()["hits"]
    story = next((h for h in threads if "who is hiring" in h.get("title", "").lower()), None)
    if not story:
        return []
    sid = str(story["objectID"])
    out, page = [], 0
    while page < 5:
        d = get(API, {"tags": f"comment,story_{sid}", "hitsPerPage": 1000, "page": page}).json()
        for c in d["hits"]:
            if str(c.get("parent_id")) != sid or not c.get("comment_text"):
                continue
            text = text_of(c["comment_text"]); head = text.split("\n", 1)[0][:300]
            parts = [p.strip() for p in head.split("|")]
            out.append(Job("Hacker News", head[:140], parts[0][:60] if len(parts) > 1 else "", f"https://news.ycombinator.com/item?id={c['objectID']}",
                           head, bool(re.search(r"\bremote\b", head, re.I)), text, when(c.get("created_at")), freeform=True))
        page += 1
        if page >= d.get("nbPages", 1):
            break
    return out
