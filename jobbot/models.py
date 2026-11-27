from __future__ import annotations

import hashlib
import html
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

_TAGS = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")
_BREAK = re.compile(r"<\s*(?:br|/?p|/div|/li|/h\d)\s*/?>", re.I)
_SUFFIX = re.compile(r"\b(inc|llc|ltd|limited|gmbh|corp|corporation|co|company|fz|fze|fzco|fz-llc|plc|sa|bv|pte)\b\.?")


def text_of(s: str | None) -> str:
    """HTML to plain text, one space between words, line breaks kept as ' · ' free text."""
    if not s:
        return ""
    s = html.unescape(str(s))
    s = _BREAK.sub("\n", s)
    s = html.unescape(_TAGS.sub(" ", s))
    return "\n".join(l for l in (_WS.sub(" ", l).strip() for l in s.split("\n")) if l)


def norm(s: str | None) -> str:
    """A name for comparing: lower case, no punctuation, no 'Inc/LLC/FZ'."""
    s = re.sub(r"[^a-z0-9 ]+", " ", (s or "").lower())
    return _WS.sub(" ", _SUFFIX.sub(" ", s)).strip()


def clean_title(t: str) -> str:
    """The title without what sites add around it: 'Data Analyst (m/f/d) | Acme | Dubai' -> 'Data Analyst'."""
    t = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", (t or "").split(" | ")[0])
    return norm(re.sub(r"\s+-\s+(?:dubai|abu dhabi|uae|remote|sharjah)\s*$", " ", t, flags=re.I))


def shingles(text: str | None) -> frozenset:
    """Every run of four words in a text, for telling whether two posts are the same job."""
    w = norm(text).split()
    return frozenset(" ".join(w[i:i + 4]) for i in range(max(0, len(w) - 3)))


def same_text(a: frozenset, b: frozenset) -> bool:
    """Two job texts are the same post when nearly all of the shorter one appears in the other. Copies of one job on
    two sites score 0.99-1.0; different jobs with the same title scored 0.28 at most (measured on 167 pairs, 11/27)."""
    small = min(len(a), len(b))
    return small >= 20 and len(a & b) / small >= 0.8


ALIASES: list[set] = []      # groups of names that are one employer, from config.toml [search] same_employer


def same_company(a: str, b: str) -> bool:
    """'Acme' = 'ACME Inc.' = 'Acme | Globex' (two brands of one employer), plus the groups listed in config.toml."""
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return False
    for group in ALIASES:
        if any(g in na for g in group) and any(g in nb for g in group):
            return True
    if na == nb or (min(len(na), len(nb)) >= 4 and (na in nb or nb in na)):
        return True
    parts = lambda s: {norm(p) for p in re.split(r"[|/,&]| - ", s) if norm(p)}
    return bool(parts(a) & parts(b))


def when(v) -> datetime | None:
    """A datetime from epoch seconds, epoch milliseconds or an ISO string."""
    if v in (None, "", 0):
        return None
    try:
        if isinstance(v, datetime):
            d = v
        elif isinstance(v, (int, float)) or str(v).isdigit():
            n = float(v)
            d = datetime.fromtimestamp(n / 1000 if n > 1e11 else n, timezone.utc)
        else:
            d = datetime.fromisoformat(str(v).strip().replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


@dataclass
class Job:
    source: str                      # "LinkedIn", "RemoteOK", "Careem careers" ...
    title: str
    company: str
    url: str
    location: str = ""               # every location the post names, as one string
    remote: bool | None = None       # None = the source does not say
    description: str = ""            # plain text
    posted: datetime | None = None
    salary: str = ""
    level: str = ""                  # junior / mid / senior / open, when the source or the title says so
    masters: str = ""                # "required" / "preferred" / "": whether the post asks for a Master's degree
    years: int | None = None         # years of experience the post asks for, when it gives a number
    freeform: bool = False           # location is a line of free text (Hacker News), not a location field
    verdict: str = ""                # set by filters.judge: home / open / unclear
    notes: list[str] = field(default_factory=list)
    min_years: int | None = None     # years asked, when the site states it as a field (used when there is no job text)
    masters_hint: str = ""           # same for the degree
    open_listing: bool = False       # read from the employer's own careers system: listed means still open, however old
    closed: bool = False             # the site shows the post but no longer takes applications
    found: list = field(default_factory=list)        # every (site, link) this job was seen on

    def __post_init__(self):
        self.title = _WS.sub(" ", self.title or "").strip()
        self.company = _WS.sub(" ", self.company or "").strip()
        self.location = _WS.sub(" ", self.location or "").strip(" ,;")
        self.url = (self.url or "").strip()
        if "linkedin.com/jobs/view/" in self.url:
            self.url = self.url.split("?")[0].rstrip("/")          # one spelling per post, so the same post from two sites matches

    @property
    def key(self) -> str:
        """The same job posted on two sites gets the same key."""
        base = f"{norm(self.company)}|{clean_title(self.title)}" if self.company else f"|{clean_title(self.title)}|{self.url}"
        return hashlib.sha1(base.encode()).hexdigest()[:16]
