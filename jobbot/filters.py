"""Which jobs are worth sending: right title, open to someone living in the UAE, not blocked.

judge() gives one of
    home     the job is in the UAE
    open     remote, and the post says it hires worldwide / EMEA / Middle East
    unclear  remote, but it does not say where you must live (sent with a warning unless strict)
    None     dropped; the reason comes back with it
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from .models import Job, norm


def phrase_re(phrases) -> re.Pattern | None:
    ps = [re.escape(p.strip().lower()).replace(r"\ ", r"[\s\-/]+") for p in phrases if p.strip()]
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(ps) + r")(?![a-z0-9])", re.I) if ps else None


# Words in a location field that say nothing about where you must live.
_FILLER = re.compile(r"\b(?:remote|remotely|fully|100%|hybrid|on-?site|only|job|jobs|work|from|home|based|position|role|friendly|first|"
                     r"or|and|the|in|of|time ?zones?|flexible|location|locations|multiple|various|hq|office)\b", re.I)
# Free text (Hacker News): places that mean "not for someone in the UAE" when no worldwide word is there.
_REGION_CS = re.compile(r"\b(?:US|USA|U\.S\.A?\.?|UK|EU|EEA|EFTA|DACH|CEE|NYC|SF|CA|NY|EST|PST|CET|LATAM|APAC)\b")
_REGION = re.compile(r"\b(?:united states|america|americas|canada|europe|european|united kingdom|england|germany|france|spain|"
                     r"european economic area|nordics?|scandinavia|north america|latin america|south america|netherlands|poland|portugal|italy|sweden|switzerland|ireland|india|australia|brazil|mexico|singapore|japan|israel|london|berlin|paris|"
                     r"new york|san francisco|bay area|seattle|boston|austin|toronto|amsterdam|bangalore|us[- ]only|onsite|on-site)\b", re.I)

_NOT_UAE = r"(?!\s*(?i:the\s+)?(?i:uae|u\.a\.e|united arab emirates|dubai|abu dhabi|any|your)\b)"
# Sentences in a description that rule the job out for someone outside that country.
_HARD = [
    (re.compile(r"\b(?:u\.?s\.?|united states|american|canadian|british|eu|european)\s+(?:citizens?|citizenship|nationals?|persons?)\b(?!\s+(?:or|and)\s+(?:anyone|everyone))", re.I), "citizens of another country only"),
    (re.compile(r"\bsecurity clearance\b", re.I), "needs a security clearance"),
    (re.compile(r"\b(?:authori[sz]ed|authori[sz]ation|eligible|eligibility|legally (?:able|permitted|entitled)|legal right|right|permission|permit)\s+to\s+(?:live\s+and\s+)?work\s+in" + _NOT_UAE + r"\s+(?:the\s+)?(U\.S\.A?\.?|U\.K\.?|[A-Z]\w*(?:\s+[A-Z]\w*)?)"), "needs the right to work in {0}"),
    (re.compile(r"\b(?:green card|h-?1b|w-?2 only|c2c)\b", re.I), "US work status required"),
]
# Softer signs: the job is sent, marked to check.
_SOFT = [
    (re.compile(r"\bmust\s+(?:be\s+)?(?:currently\s+)?(?:based|located|residing|resident|reside|live|living)\s+in" + _NOT_UAE + r"\s+(?:the\s+)?(U\.S\.A?\.?|U\.K\.?|[A-Z]\w*(?:\s+[A-Z]\w*)?)"), "says you must live in {0}"),
    (re.compile(r"\b(?:candidates?|applicants?)\s+(?:must|should|need to)\s+be\s+(?:based|located)\s+in" + _NOT_UAE + r"\s+(?:the\s+)?(U\.S\.A?\.?|U\.K\.?|[A-Z]\w*(?:\s+[A-Z]\w*)?)"), "says you must live in {0}"),
]
# Jobs kept for UAE citizens (Emiratisation quotas, Nafis / Tawteen programmes). A golden visa does not qualify.
_NATIONALS = re.compile(r"(?<!\w)(?:u\.?a\.?e\.?\s+nationals?|uaen|emirati[sz]ation|emirati[sz]ed|emiratis?|emaratis?|tawteen|nafis|uae\s+citizens?|"
                        r"uae\s+passport(?:\s+holders?)?|(?:local|gcc)\s+nationals?|nationals\s+only|مواطن\w*|مواطني\w*|[اإ]مارات[يى](?:ين|ون|ة)?|توطين|التوطين)(?!\w)", re.I)
_NATIONALS_ONLY = re.compile(r"\b(?:only|exclusively|strictly|reserved|restricted|must be|must hold|required|requirement|open to|for (?:uae|emirati)|"
                             r"this (?:role|position|job|vacancy|opportunity) is|dedicated|applicants? (?:must|should)|candidates? (?:must|should)|فقط|للمواطنين)\b", re.I)
_NATIONALS_SOFT = re.compile(r"\b(?:prefer|preference|preferred|priority|encourage|encouraged|welcome|also|as well as|and expat|or expat|supports?|committed|commitment|target|strategy|initiative)\w*", re.I)
NATIONALS_NOTE = "Mentions UAE nationals / Emiratisation: check it is open to residents before applying"


def nationals(job: Job) -> str:
    """'only' when a UAE post is kept for UAE nationals, 'mention' when it brings them up without saying only, else ''.
    In the title it always means only ('Data Analyst (UAE National)', 'Emiratised role')."""
    if _NATIONALS.search(job.title):
        return "only"
    found = ""
    for line in re.split(r"\n|(?<=[.;])\s", job.description or ""):
        if _NATIONALS.search(line):
            if _NATIONALS_ONLY.search(line) and not _NATIONALS_SOFT.search(line):
                return "only"
            found = "mention"
    return found

_SCAM = [
    (re.compile(r"\b(?:contact|message|reach|text|dm)\b[^.\n]{0,40}\b(?:telegram|whatsapp)\b", re.I), "asks you to contact them on Telegram/WhatsApp"),
    (re.compile(r"\b(?:registration|training|processing|onboarding)\s+fee\b|\byou\s+(?:must|need to|will|have to)\s+pay\b|\b(?:refundable|security)\s+deposit\b", re.I), "mentions a fee you pay"),
    (re.compile(r"\b(?:gift cards?|crypto wallet|bitcoin payment|western union|money ?gram)\b", re.I), "mentions gift cards / crypto payments"),
    (re.compile(r"\bapply\b[^.\n]{0,60}@(?:gmail|yahoo|outlook|hotmail)\.com", re.I), "applications go to a free e-mail address"),
    (re.compile(r"\bno experience (?:needed|required|necessary)\b[^.\n]{0,80}(?:\$|usd|aed)\s?\d{3,}\s*(?:/|per|a)\s*(?:day|week)", re.I), "big pay for no experience"),
    # 11/25 "Data Analyst", Missbella Services: part-time, 2–3 hours daily, AED 4,000–8,000 a month, freshers can apply
    (re.compile(r"\b[1-4]\s*(?:-|–|—|to)\s*[2-6]\s*(?:hours?|hrs?)\s*(?:daily|a day|per day|/ ?day)\b|\b[1-4]\s*(?:hours?|hrs?)\s*(?:daily|a day|per day)\b", re.I), "a salary for a few hours a day"),
    (re.compile(r"\bfreshers?\b[^.\n]{0,40}\bapply\b(?=[\s\S]{0,1500}\b(?:work from home|100% remote)\b)|\b(?:work from home|100% remote)\b(?=[\s\S]{0,1500}\bfreshers?\b[^.\n]{0,40}\bapply\b)", re.I), "work from home, no experience, anyone can apply"),
]


_JUNIOR = re.compile(r"\b(?:junior|jr|entry[- ]level|graduate|new grad|trainee|intern|internship|apprentice|early[- ]career|fresher|associate)\b", re.I)
_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_YEARS = re.compile(r"(?<![\w.,])(\d{1,2}|" + "|".join(_NUM) + r")\s*(\+)?\s*(?:(?:-|–|—|to)\s*\d{1,2}\s*\+?\s*)?(?:years?|yrs?)\b(\+)?(?![- ]old)", re.I)
_YEARS_MIN = re.compile(r"(?:at least|minimum(?: of)?|min\.?|more than|no less than)\s*$", re.I)
_YEARS_AS = re.compile(r"^['’]?\s*(?:of\s+)?(?:as an?\b|in an?\s+(?:similar|comparable|relevant|related)|working\b|hands[- ]on\b|professional\b|relevant\b|proven\b|industry\b|work\b|background\b)", re.I)
_NOT_YOU = re.compile(r"\b(?:founded|history|clients?|customers?|countries|employees|anniversary|in business|we have|we['’]ve|our (?:company|team|firm))\b", re.I)


def source_level(v) -> str:
    """A site's own experience field ('Senior', ['Mid-level', 'Senior'], 'Any') as junior / mid / senior / open.
    A post open to several levels counts as the lowest one."""
    t = " ".join(v).lower() if isinstance(v, (list, tuple)) else str(v or "").lower()
    if re.search(r"entry|junior|intern|graduate|associate", t): return "junior"
    if "mid" in t: return "mid"
    if re.search(r"senior|lead|principal|director|manager|executive|staff", t): return "senior"
    if re.search(r"any|open|all", t): return "open"
    return ""


def years_asked(text: str) -> int | None:
    """The most years of experience a post asks for ('3-5 years' counts as 3). None when it gives no number.
    A number counts when the word experience is near it, or it is written as a requirement: '4+ years as a Data Engineer',
    'minimum 5 years', 'five years in a similar role'. A company talking about itself ('20 years in business') does not."""
    found = []
    for m in _YEARS.finditer(text or ""):
        n = _NUM.get(m.group(1).lower()) or (int(m.group(1)) if m.group(1).isdigit() else None)
        if not n and m.group(1) != "0":
            continue
        n = n or 0
        s0 = max(text.rfind("\n", 0, m.start()), text.rfind(". ", 0, m.start())) + 1
        e0 = min([x for x in (text.find("\n", m.end()), text.find(". ", m.end())) if x != -1] or [len(text)])
        line = text[s0:e0]; before = text[max(s0, m.start() - 30):m.start()]; after = text[m.end():min(e0, m.end() + 60)]
        near = "experience" in text[max(0, m.start() - 50):m.end() + 70].lower()
        asked = bool(m.group(2) or m.group(3) or _YEARS_MIN.search(before) or _YEARS_AS.search(after.lstrip()))
        if n <= 15 and (near or (asked and not _NOT_YOU.search(line))):
            found.append(n)
    return max(found) if found else None


_MASTERS = re.compile(r"\b(?:master['’]s|masters|master\s+degree|master\s+of\s+(?:science|arts|business|engineering)|m\.?sc|mba|"
                      r"post-?graduate degree|ph\.?d|doctorate)\b", re.I)
_OPTIONAL = re.compile(r"\b(?:prefer(?:red|ably|able)?|plus|advantage|advantageous|desir(?:ed|able)|nice to have|bonus|ideally|optional|asset|"
                       r"or equivalent|equivalent experience|bachelor[^.\n]{0,40}\bor\b|or (?:a )?bachelor)\b", re.I)


def masters_asked(text: str) -> str:
    """'required' when a post asks for a Master's (or higher) degree, 'preferred' when it only says it helps, '' when it
    does not mention one. A line that offers a Bachelor's as an alternative counts as preferred."""
    found = ""
    for line in re.split(r"\n|(?<=[.;])\s", text or ""):
        if _MASTERS.search(line):
            if not _OPTIONAL.search(line):
                return "required"
            found = "preferred"
    return found


def experience(job: Job, exp_cfg: dict) -> str | None:
    """Sets job.level, job.years and job.masters. Returns why the job is too senior, or None when it fits."""
    job.years = years_asked(job.description); job.masters = masters_asked(job.description) or job.masters_hint
    if job.min_years is not None:                             # the site's own field: the higher of the two counts
        job.years = max(job.years or 0, job.min_years)
    says_junior = bool(_JUNIOR.search(job.title))            # only the title counts: a site's "Entry level" label is often wrong (11/25: three such posts asked for 3 years)
    if says_junior:
        job.level = "junior"
    if exp_cfg.get("level", "any") != "junior":
        return None
    senior = phrase_re(exp_cfg.get("senior_words", []))
    m = senior.search(job.title) if senior else None
    if m:
        return f"senior title ({m.group(0)})"
    if job.level == "senior":
        return "the site lists it as senior"
    if job.years is not None and job.years > exp_cfg.get("max_years", 2) and not says_junior:
        return f"asks for {job.years}+ years"
    return None


def scam_signs(job: Job) -> list[str]:
    text = f"{job.title}\n{job.description}"
    return [why for rx, why in _SCAM if rx.search(text)]


_LANG_ROLE = re.compile(r"\b([A-Z][a-zA-Z]{3,})(?:\s*\([^)]*\))?\s+(?i:language\s+\w+|speakers?|linguists?|voice\s+actors?|translators?|transcribers?)\b"
                        r"|\b(?i:fluent|native)\s+(?i:in\s+)?([A-Z][a-zA-Z]{3,})\b")


LANGUAGES = set("""afrikaans albanian amharic arabic armenian assamese azerbaijani basque belarusian bengali bosnian bulgarian burmese cantonese catalan
cebuano chinese croatian czech danish dutch english estonian farsi filipino finnish french galician georgian german greek gujarati hausa hebrew hindi
hungarian icelandic igbo indonesian irish italian japanese javanese kannada kazakh khmer korean kurdish kyrgyz lao latvian lithuanian macedonian malay
malayalam maltese mandarin marathi mongolian nepali norwegian oromo pashto persian polish portuguese punjabi romanian russian serbian sinhala slovak
slovenian somali spanish swahili swedish tagalog tajik tamil telugu thai tigrinya turkish turkmen ukrainian urdu uzbek vietnamese welsh xhosa yoruba
zulu kabuverdianu""".split())


def other_language(title: str, spoken: list[str]) -> str | None:
    """The language a title is about, when it is not one you speak: 'Zulu Language Specialist - AI Trainer' -> 'Zulu',
    'AI Tutor, Oromo' -> 'Oromo'. Titles in a language you speak, or about no language, give None."""
    ok = {x.lower() for x in spoken} | {"native", "fluent", "bilingual", "multilingual", "language", "foreign"}
    for m in _LANG_ROLE.finditer(title):
        lang = m.group(1) or m.group(2)
        if lang and lang.lower() not in ok:
            return lang
    for word in re.findall(r"[A-Za-z]+", title):
        if word.lower() in LANGUAGES and word.lower() not in ok and word[0].isupper():
            return word
    return None


def title_ok(title: str, include: re.Pattern | None, exclude: re.Pattern | None) -> bool:
    return bool(include and include.search(title)) and not (exclude and exclude.search(title))


def judge(job: Job, loc_cfg: dict) -> tuple[str | None, str]:
    """(verdict, note). verdict None = drop, note says why."""
    home = phrase_re(loc_cfg["home"]); open_to = phrase_re(loc_cfg["open_to"])
    loc = job.location
    if home.search(loc):
        nat = nationals(job)
        if nat == "only":
            return None, "UAE nationals only"
        return "home", NATIONALS_NOTE if nat else ""
    remote = job.remote if job.remote is not None else bool(re.search(r"\bremote|anywhere|worldwide|work from home\b", loc, re.I))
    if not remote:
        return None, f"on-site outside the UAE ({loc[:40] or 'no location'})"

    if open_to.search(loc):
        verdict, note = "open", ""
    elif job.freeform:
        m = _REGION_CS.search(loc) or _REGION.search(loc)
        if m:
            return None, f"remote, limited to {m.group(0)}"
        verdict, note = "unclear", "Does not say where you must live"
    else:
        rest = re.sub(r"[^\w]+", " ", _FILLER.sub(" ", loc)).strip()
        if rest:
            return None, f"remote, limited to {loc[:40]}"
        verdict, note = "unclear", "Does not say where you must live"

    desc = job.description
    for rx, why in _HARD:
        m = rx.search(desc)
        if m:
            return None, why.format(*(g or "" for g in m.groups()))
    for rx, why in _SOFT:
        m = rx.search(desc)
        if m:
            return "unclear", why.format(*(g or "" for g in m.groups())).capitalize()
    return verdict, note


def fresh(job: Job, max_age_days: int, now: datetime | None = None) -> bool:
    if job.posted is None:
        return True
    return (now or datetime.now(timezone.utc)) - job.posted <= timedelta(days=max_age_days)


class Blocklist:
    """Companies (matched on the company name) and words (matched anywhere in the post)."""

    def __init__(self, rows):
        self.companies = {v for k, v in rows if k == "company"}
        self.words = [v for k, v in rows if k == "word"]
        self._words = phrase_re(self.words)

    def hit(self, job: Job) -> str | None:
        c = norm(job.company)
        # the blocked name, or the blocked name followed by a branch: "MedTourEasy" also blocks "MedTourEasy Jaipur"
        if c and any(c == b or c.startswith(b + " ") for b in self.companies):
            return f"company {job.company}"
        if self._words:
            m = self._words.search(f"{job.title}\n{job.company}\n{job.description}\n{job.url}")
            if m:
                return f"word {m.group(0)}"
        return None
