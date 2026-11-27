"""python3 -m unittest discover tests   (no network, no Telegram)"""
import unittest
from datetime import datetime, timedelta, timezone

from jobbot import messages as M
from jobbot.commands import act, command
from jobbot.config import effective
from jobbot.db import DB
from jobbot.filters import experience, judge, masters_asked, scam_signs, source_level, years_asked
from jobbot.listener import handle
from jobbot.models import Job, text_of
from jobbot.runner import select

CFG = {
    "search": {"titles": ["data analyst", "analytics", "power bi"], "exclude": ["data entry"], "queries": [], "max_age_days": 7, "max_per_run": 40},
    "location": {"home": ["uae", "united arab emirates", "dubai", "abu dhabi"], "open_to": ["worldwide", "anywhere", "emea", "middle east"], "strict": False},
    "schedule": {"time": "09:00", "timezone": "Asia/Dubai"},
}
NOW = datetime.now(timezone.utc)


def J(title="Data Analyst", company="Acme", location="Worldwide", remote=True, description="", **kw):
    return Job("Test", title, company, kw.pop("url", f"https://x.test/{company}/{title}".replace(" ", "-")), location, remote, description, kw.pop("posted", NOW), **kw)


class Location(unittest.TestCase):
    def v(self, **kw):
        return judge(J(**kw), CFG["location"])[0]

    def test_uae_jobs_are_kept_onsite_or_remote(self):
        self.assertEqual(self.v(location="Dubai, United Arab Emirates", remote=False), "home")
        self.assertEqual(self.v(location="Remote, UAE", remote=None), "home")
        self.assertEqual(self.v(location="Albania, Andorra, United Arab Emirates, Zambia"), "home")

    def test_remote_open_regions(self):
        for loc in ("Worldwide", "Anywhere in the World", "EMEA", "Remote - Middle East"):
            self.assertEqual(self.v(location=loc), "open", loc)

    def test_remote_limited_to_another_country_is_dropped(self):
        for loc in ("USA", "US Only", "United States (Remote)", "Europe", "Canada, USA", "Remote, EST United States", "Germany"):
            self.assertIsNone(self.v(location=loc), loc)

    def test_free_text_naming_a_european_region_is_dropped(self):
        for loc in ("Opsfleet | AI Engineer | REMOTE (EEA) | Full-time", "Acme | Data Analyst | Remote (DACH)", "Acme | Data Analyst | Remote, Nordics"):
            self.assertIsNone(self.v(location=loc, freeform=True), loc)
        self.assertEqual(self.v(location="Acme | Data Analyst | Remote (EMEA)", freeform=True), "open")
        self.assertEqual(text_of("Acme | Analyst | REMOTE<p>We build things"), "Acme | Analyst | REMOTE\nWe build things")

    def test_onsite_elsewhere_is_dropped(self):
        self.assertIsNone(self.v(location="London", remote=False))
        self.assertIsNone(self.v(location="New York, NY", remote=None))

    def test_remote_without_a_place_is_unclear(self):
        self.assertEqual(self.v(location="Remote"), "unclear")
        self.assertEqual(self.v(location=""), "unclear")

    def test_description_rules_a_job_out(self):
        self.assertIsNone(self.v(description="You must be authorized to work in the United States."))
        self.assertIsNone(self.v(description="Active security clearance required."))
        self.assertIsNone(self.v(description="Open to US citizens."))
        self.assertEqual(self.v(description="You must be eligible to work in the UAE."), "open")
        self.assertEqual(self.v(description="Candidates must be based in Portugal for payroll."), "unclear")

    def test_uae_nationals_only_is_dropped(self):
        self.assertIsNone(self.v(location="Abu Dhabi", remote=False, description="This role is for UAE Nationals only."))

    def test_uae_nationals_wording(self):
        uae = dict(location="Dubai, UAE", remote=False)
        for title in ("Data Analyst (UAE National)", "Graduate Analyst - UAEN", "Business Analyst (Emiratised Role)", "Emirati Graduate Programme - Data", "محلل بيانات - مواطنين"):
            self.assertIsNone(self.v(title=title, **uae), title)
        for text in ("This position is open to UAE Nationals only.", "Candidates must be UAE nationals.", "Must hold a UAE passport.", "Role reserved under the Emiratisation programme.",
                     "This vacancy is part of our Tawteen / Nafis hiring and applicants must be Emirati."):
            self.assertIsNone(self.v(description=text, **uae), text)
        for text in ("UAE nationals are encouraged to apply.", "Preference will be given to UAE nationals.", "We support the national Emiratisation strategy."):
            j = J(description=text, **uae); verdict, note = judge(j, CFG["location"])
            self.assertEqual(verdict, "home", text); self.assertIn("Mentions UAE nationals", note)
        self.assertEqual(judge(J(description="Based in the Emirates Towers office, flying Emirates.", **uae), CFG["location"]), ("home", ""))

    def test_free_text_line(self):
        self.assertIsNone(judge(J(location="Acme | Data Analyst | REMOTE (US only) | Full-time", freeform=True), CFG["location"])[0])
        self.assertEqual(judge(J(location="Acme | Data Analyst | Remote (worldwide)", freeform=True), CFG["location"])[0], "open")
        self.assertEqual(judge(J(location="Acme | Data Analyst | Remote", freeform=True), CFG["location"])[0], "unclear")


class Selecting(unittest.TestCase):
    def setUp(self):
        self.db = DB(":memory:")

    def test_title_age_duplicates_and_order(self):
        jobs = [J("Data Analyst", "A", "Worldwide"), J("Data Analyst", "A Inc.", "Worldwide", url="https://other.test/1"),        # same job on two sites
                J("Data Entry Analyst", "B"), J("Chef", "C"), J("Power BI Developer", "D", "Dubai", remote=False),
                J("Analytics Lead", "E", posted=NOW - timedelta(days=30)), J("Analytics Lead", "F", "Remote")]
        out, st = select(jobs, CFG, self.db)
        self.assertEqual([j.company for j in out], ["D", "A", "F"])            # UAE first, then open, then unclear
        self.assertEqual((st["title"], st["old"], st["dupes"]), (5, 1, 1))
        self.assertEqual([s for s, _ in out[1].found], ["Test"])

    def test_sent_jobs_are_not_sent_again(self):
        j = J(); j.verdict = "open"; self.db.add(j)
        self.assertEqual(select([J()], CFG, self.db)[0], [])

    def test_a_sent_job_is_not_sent_again_under_another_company_spelling_or_brand(self):
        j = J("Data Scientist (m/f/d)", "Halian"); j.verdict = "home"; self.db.add(j)
        k = J("Data Analyst - Intern", "Bayut"); k.verdict = "home"; self.db.add(k)
        cfg = {**CFG, "search": {**CFG["search"], "same_employer": [["bayut", "dubizzle", "empg"]]}}
        again = [J("Data Scientist (m/f/d)", "Halian | Managed Services, Recruitment Agency", url="https://x.test/9"), J("Data Analyst - Intern", "EMPG LABS", url="https://x.test/8")]
        self.assertEqual(select(again, cfg, self.db)[0], [])
        self.assertEqual(len(select([J("Data Analyst - Intern", "Siemens Energy", url="https://x.test/7")], cfg, self.db)[0]), 1)

    def test_ai_trainer_posts_for_other_languages_are_skipped(self):
        from jobbot.filters import other_language
        sp = ["English", "Arabic"]
        self.assertEqual([other_language(t, sp) for t in ("Zulu Language Specialist - AI Trainer", "AI Trainer - Fluent Marathi Speaker", "Korean AI Training Specialist",
                                                           "Arabic (Emirati) Language Specialist - AI Trainer", "Arabic Linguist - AI Trainer", "AI Trainer (Mathematics & Statistics)", "Native English Speaker - AI Tutor")],
                         ["Zulu", "Marathi", "Korean", None, None, None, None])
        self.assertEqual([other_language(t, sp) for t in ("AI Tutor, Oromo - Temporary", "AI Tutor, Biology - Temporary", "Data Analyst (Tableau)", "English Teacher")], ["Oromo", None, None, None])
        old = J("Data Analyst", "Direct Co", posted=NOW - timedelta(days=60)); old.open_listing = True
        self.assertEqual(len(select([old, J("Data Analyst", "Board Co", posted=NOW - timedelta(days=60))], CFG, DB(":memory:"))[0]), 1)     # an employer's own listing is not too old
        cfg = {**CFG, "search": {**CFG["search"], "titles": ["ai trainer"], "languages": sp}}
        out, _ = select([J("Zulu Language Specialist - AI Trainer", "A"), J("Arabic Linguist - AI Trainer", "B")], cfg, self.db)
        self.assertEqual([j.company for j in out], ["B"])

    def test_blocking_a_company_also_blocks_its_branches(self):
        self.db.block("company", "MedTourEasy")
        out, st = select([J(company="MedTourEasy Jaipur"), J(company="MedTour", url="https://x.test/m")], CFG, self.db)
        self.assertEqual([j.company for j in out], ["MedTour"])

    def test_same_text_under_another_company_name_is_the_same_job(self):
        text = "A Snapshot of Your Day. As a Data Analyst Intern, you will join our Transformation of Industry division and support the EHS team in building intelligent reporting solutions and AI-powered tools that drive digital transformation across the business."
        j = J("Data Analyst Intern", "Siemens Energy", "Dubai", False, description=text); j.verdict = "home"; self.db.add(j)
        again = J("Data Analyst Intern", "Omterra", "Dubai, UAE", False, description="**A Snapshot of Your Day** " + text[23:] + " Apply on our site.", url="https://ae.indeed.test/1")
        other = J("Data Analyst Intern", "Engage", "Dubai", False, description="We are making every property transaction transparent, fast and fair for everyone in the region. As an intern you will clean listings data, build SQL reports and help the growth team measure campaigns each week.", url="https://w.test/2")
        self.assertEqual([x.company for x in select([again, other], CFG, self.db)[0]], ["Engage"])
        a2 = J("Data Analyst Intern", "Acme Group", "Dubai", False, description=text, url="https://a.test/1"); b2 = J("Data Analyst Intern", "Zeta Recruitment", "Dubai", False, description=text, url="https://b.test/2")
        out, st = select([a2, b2], CFG, DB(":memory:")); self.assertEqual((len(out), st["dupes"]), (1, 1))

    def test_blocked_company_and_word(self):
        self.db.block("company", "Acme, Inc."); self.db.block("word", "quick money")
        out, st = select([J(company="ACME"), J(company="Other", description="Make quick money from home"), J(company="Good")], CFG, self.db)
        self.assertEqual([j.company for j in out], ["Good"]); self.assertEqual(st["blocked"], 2)

    def test_strict_drops_unclear(self):
        cfg = effective(CFG, {"strict": True})
        self.assertEqual(select([J(location="Remote")], cfg, self.db)[0], [])

    def test_scam_signs(self):
        self.assertTrue(scam_signs(J(description="Contact our HR on Telegram @hr_manager to start. Registration fee 50 USD.")))
        self.assertFalse(scam_signs(J(description="We pay a competitive salary and cover the visa fee.")))
        missbella = "Job Type: Part-Time Work Mode: 100% Remote / Work From Home Working Hours: 2–3 Hours Daily Salary: AED 4,000–8,000 Monthly Experience: Freshers Can Apply"
        self.assertEqual(len(scam_signs(J(description=missbella))), 2)
        self.assertFalse(scam_signs(J(description="Hybrid: 2 days a week in the office. 8 hours per day. Fresh graduates welcome.")))


class Experience(unittest.TestCase):
    EXP = {"level": "junior", "max_years": 2, "senior_words": ["senior", "sr", "lead", "manager", "head"]}

    def test_years_asked(self):
        self.assertEqual(years_asked("3-5 years of experience with SQL. 1+ years experience with dbt."), 3)
        self.assertEqual(years_asked("At least 2 years of relevant experience"), 2)
        self.assertIsNone(years_asked("Founded 12 years ago. Children 5 years old welcome."))
        # 11/25: "4+ years as a Data Engineer" has no word "experience" near it and was read as "no years stated"
        self.assertEqual(years_asked("Requirements\n4+ years as a Data Engineer, BI Developer, Analytics Engineer or in a comparable role, with ownership of production pipelines"), 4)
        self.assertEqual(years_asked("Minimum 5 years in MIS reporting"), 5); self.assertEqual(years_asked("Five years in a similar role"), 5)
        self.assertEqual(years_asked("3 yrs+ with Power BI"), 3); self.assertEqual(years_asked("2-4 years working with SQL"), 2)
        self.assertIsNone(years_asked("We have 20+ years in business and 300 employees.")); self.assertIsNone(years_asked("A 2 years contract. Budget for 2026."))
        self.assertIsNone(years_asked("Serving clients for 10+ years across 12 countries"))

    def test_junior_search(self):
        why = lambda **kw: experience(J(**kw), self.EXP)
        self.assertIn("senior title", why(title="Senior Data Analyst")); self.assertIn("senior title", why(title="Sr. Data Analyst"))
        self.assertIn("5+ years", why(description="5+ years of experience required"))
        self.assertIsNone(why(description="1-2 years of experience")); self.assertIsNone(why())
        self.assertIsNone(why(title="Junior Data Analyst", description="Ideally 3 years of experience"))     # says junior: kept
        self.assertEqual(why(level=source_level(["Senior"])), "the site lists it as senior")
        self.assertIsNone(why(level=source_level(["Mid-level", "Senior"]))); self.assertEqual(source_level("Any"), "open")
        self.assertIsNone(experience(J(title="Senior Data Analyst"), {"level": "any"}))

    def test_a_sites_entry_level_label_does_not_excuse_many_years(self):
        j = J(description="Minimum 3 years of experience", level=source_level("Entry level"))
        self.assertIn("3+ years", experience(j, self.EXP))

    def test_masters_degree(self):
        self.assertEqual(masters_asked("Master’s Degree from a top business or engineering school.\nA first relevant experience is preferred."), "required")
        self.assertEqual(masters_asked("Bachelor's degree required. A Master's degree is a plus."), "preferred")
        self.assertEqual(masters_asked("Bachelor's or Master's degree in Statistics"), "preferred")
        self.assertEqual(masters_asked("MSc in Data Science or equivalent experience"), "preferred")
        self.assertEqual(masters_asked("Bachelor’s degree in Business. You will master SQL dashboards."), "")
        j = J(description="Minimum 5 years of relevant experience.\nMBA required."); experience(j, {"level": "any"}); j.verdict = "home"
        db = DB(":memory:"); text = M.plain(M.job(db.job(db.add(j))))
        self.assertIn("Asks ⚠️ 5+ years of experience · ⚠️ Master's degree required", text)
        k = J(company="NoText"); k.verdict = "home"; self.assertIn("Asks not known", M.plain(M.job(db.job(db.add(k)))))
        m = J(company="Plain", description="SQL and Excel."); experience(m, {"level": "any"}); m.verdict = "home"
        self.assertIn("Asks no years of experience stated · no Master's degree asked", M.plain(M.job(db.job(db.add(m)))))

    def test_years_from_a_sites_own_field(self):
        from jobbot.sources.gulf import min_years
        self.assertEqual([min_years(x) for x in ("4-6 Years", "Up to 5 years", "More than 3 years", "", "Fresh graduate", "1 year")], [4, 0, 3, None, 0, 1])
        j = J(); j.min_years = 4; self.assertIn("4+ years", experience(j, self.EXP))
        k = J(company="K"); k.min_years = 1; k.masters_hint = "required"; self.assertIsNone(experience(k, self.EXP)); k.verdict = "home"
        db = DB(":memory:"); self.assertIn("Asks 1+ years of experience · ⚠️ Master's degree required", M.plain(M.job(db.job(db.add(k)))))
        a = J(url="https://www.linkedin.com/jobs/view/123/?trk=x"); self.assertEqual(a.url, "https://www.linkedin.com/jobs/view/123")

    def test_select_puts_junior_first_and_counts_senior(self):
        cfg = {**CFG, "experience": self.EXP}
        out, st = select([J("Data Analyst", "A"), J("Junior Data Analyst", "B"), J("Lead Data Analyst", "C")], cfg, DB(":memory:"))
        self.assertEqual([j.company for j in out], ["B", "A"]); self.assertEqual(st["senior"], 1)


class FakeTelegram:
    chat_id = "42"; owner_id = "42"; log = None

    def __init__(self): self.sent, self.buttons, self.toasts = [], [], []
    def send(self, text, buttons=None, reply_to=None, chat_id=None): self.sent.append(M.plain(text)); self.last_buttons = buttons; return {"message_id": 900 + len(self.sent)}
    def set_buttons(self, msg_id, buttons, chat_id=None): self.buttons.append((msg_id, buttons))
    def answer(self, cid, text=""): self.toasts.append(text)
    def delete(self, ids, chat_id=None): self.deleted = list(ids); return len(ids)
    def edit(self, msg_id, text, buttons=None, chat_id=None): self.edits = getattr(self, "edits", []) + [(msg_id, M.plain(text), buttons)]


class Talking(unittest.TestCase):
    def setUp(self):
        self.db = DB(":memory:"); self.tg = FakeTelegram()
        j = J(company="Scam Co", description="Line one<br>ignored"); j.verdict = "open"
        self.jid = self.db.add(j); self.db.set_msg(self.jid, 500)

    def say(self, text, reply_to=None, chat=42, user=None):
        m = {"chat": {"id": chat}, "from": {"id": user or chat}, "message_id": 1, "text": text}
        if reply_to:
            m["reply_to_message"] = {"message_id": reply_to}
        handle(self.tg, self.db, CFG, {"update_id": 1, "message": m})
        return self.tg.sent[-1] if self.tg.sent else None

    def test_block_button_then_undo(self):
        handle(self.tg, self.db, CFG, {"callback_query": {"id": "c", "data": f"block:{self.jid}", "from": {"id": 42}, "message": {"chat": {"id": 42}, "message_id": 500}}})
        self.assertTrue(self.db.is_blocked("scam co")); self.assertEqual(self.tg.toasts, ["Blocked Scam Co"])
        self.assertIn("undo", self.tg.buttons[-1][1]["inline_keyboard"][2][0]["text"])
        self.assertEqual(select([J(company="Scam Co", title="Analytics Lead")], CFG, self.db)[0], [])
        handle(self.tg, self.db, CFG, {"callback_query": {"id": "c", "data": f"unblock:{self.jid}", "from": {"id": 42}, "message": {"chat": {"id": 42}, "message_id": 500}}})
        self.assertFalse(self.db.is_blocked("Scam Co"))

    def test_strangers_are_ignored(self):
        self.assertIsNone(self.say("block Good Company", chat=7)); self.assertEqual(self.db.blocks(), [])
        handle(self.tg, self.db, CFG, {"callback_query": {"id": "c", "data": f"block:{self.jid}", "from": {"id": 7}, "message": {"chat": {"id": 7}, "message_id": 500}}})
        self.assertFalse(self.db.is_blocked("Scam Co"))
        self.assertIsNone(self.say("block Good Company", chat=42, user=7))        # someone else writing in the owner's chat (a group)
        handle(self.tg, self.db, CFG, {"callback_query": {"id": "c", "data": f"block:{self.jid}", "from": {"id": 7}, "message": {"chat": {"id": 42}, "message_id": 500}}})
        handle(self.tg, self.db, CFG, {"message_reaction": {"chat": {"id": 42}, "user": {"id": 7}, "message_id": 500, "old_reaction": [], "new_reaction": [{"type": "emoji", "emoji": "👎"}]}})
        self.assertFalse(self.db.is_blocked("Scam Co")); self.assertEqual(self.tg.sent, [])

    def test_clear_keeps_saved_jobs_unless_all(self):
        j = J("Analytics Lead", "Other"); j.verdict = "open"; other = self.db.add(j); self.db.set_msg(other, 501)
        for mid in (500, 501, 600):
            self.db.remember_msg(mid)
        self.db.set_status(self.jid, "saved")
        self.assertIn("Cleared", self.say("clear")); self.assertEqual(sorted(self.tg.deleted), [1, 501, 600])
        self.assertEqual(self.db.job(self.jid)["msg_id"], 500); self.assertIsNone(self.db.job(other)["msg_id"])
        self.say("clear all"); self.assertIn(500, self.tg.deleted); self.assertTrue(self.db.seen(J(company="Scam Co")))

    def test_same_job_on_two_sites_is_one_post(self):
        a = J("Data Analyst (m/f/d) | Acme | Dubai", "Acme LLC", "Dubai", False, url="https://bayt.test/1"); a.source = "Bayt"
        b = J("Data Analyst", "ACME", "Dubai, UAE", False, description="1 year of experience", url="https://linkedin.test/2"); b.source = "LinkedIn"
        c = J("Data Analyst", "Zeta", "Dubai", False, url="https://indeed.test/3")
        out, st = select([a, b, c], {**CFG, "experience": {"level": "junior", "max_years": 2, "senior_words": []}}, DB(":memory:"))
        self.assertEqual(len(out), 2); self.assertEqual(st["dupes"], 1)
        both = next(j for j in out if len(j.found) == 2)
        self.assertEqual(sorted(s for s, _ in both.found), ["Bayt", "LinkedIn"]); self.assertTrue(both.description)
        row_id = self.db.add(both); self.assertIn("Found on", M.plain(M.job(self.db.job(row_id))))

    def test_reply_tag_and_reaction_act_on_one_job(self):
        self.say("applied", reply_to=500); self.assertEqual(self.db.job(self.jid)["status"], "applied")
        self.say(f"/save #{self.jid}"); self.assertEqual(self.db.job(self.jid)["status"], "saved")
        self.assertIn("Saved · 1", self.say("saved"))
        handle(self.tg, self.db, CFG, {"message_reaction": {"chat": {"id": 42}, "user": {"id": 42}, "message_id": 500, "old_reaction": [], "new_reaction": [{"type": "emoji", "emoji": "👀"}]}})
        self.assertIn("Line one", self.tg.sent[-1])

    def test_not_interested_removes_the_post_and_it_is_never_sent_again(self):
        self.db.remember_msg(500)
        handle(self.tg, self.db, CFG, {"callback_query": {"id": "c", "data": f"hide:{self.jid}", "from": {"id": 42}, "message": {"chat": {"id": 42}, "message_id": 500}}})
        self.assertEqual(self.tg.deleted, [500]); self.assertEqual(self.tg.toasts, ["Removed · not interested"]); self.assertEqual(self.tg.sent, [])
        row = self.db.job(self.jid); self.assertEqual((row["status"], row["msg_id"]), ("hidden", None))
        self.assertFalse(self.db.is_blocked("Scam Co")); self.assertTrue(self.db.seen(J(company="Scam Co")))
        self.assertEqual(M.job_buttons(row, False)["inline_keyboard"][1][1]["text"], "👎 Not interested")

    def test_stats_screen_lists_and_undo_buttons(self):
        tap = lambda data: handle(self.tg, self.db, CFG, {"callback_query": {"id": "c", "data": data, "from": {"id": 42}, "message": {"chat": {"id": 42}, "message_id": 700}}})
        j = J("Analytics Lead", "Other"); j.verdict = "open"; other = self.db.add(j); self.db.set_msg(other, 501)
        self.db.set_status(self.jid, "applied"); self.db.set_status(other, "hidden"); self.db.forget_msgs([501]); self.db.block("company", "Bad Corp")
        text = self.say("/stats"); self.assertIn("Applied 1", text); self.assertIn("Not interested 1", text); self.assertIn("Blocked 1 companies", text)
        self.assertEqual(self.tg.last_buttons["inline_keyboard"][0][0]["callback_data"], "s:l:applied:0")
        tap("s:l:applied:0"); mid, shown, keys = self.tg.edits[-1]
        self.assertEqual(mid, 700); self.assertIn("Applied · 1", shown); self.assertIn("#1", shown); self.assertEqual(keys["inline_keyboard"][0][0]["callback_data"], f"s:u:applied:0:{self.jid}")
        tap(f"s:u:applied:0:{self.jid}"); self.assertEqual(self.db.job(self.jid)["status"], ""); self.assertIn("Nothing here yet", self.tg.edits[-1][1])
        self.assertIn("✅ Applied", self.tg.buttons[-1][1]["inline_keyboard"][0][-1]["text"])          # the job's own post shows it as not applied again
        tap("s:l:rejected:0"); self.assertIn("Analytics Lead", self.tg.edits[-1][1])
        tap(f"s:u:rejected:0:{other}"); row = self.db.job(other)
        self.assertEqual(row["status"], ""); self.assertIsNotNone(row["msg_id"]); self.assertIn("Analytics Lead", self.tg.sent[-1])     # posted again
        tap("s:l:blocked:0"); bid = self.tg.edits[-1][2]["inline_keyboard"][0][0]["callback_data"]; self.assertIn("Bad Corp", self.tg.edits[-1][1])
        tap(bid); self.assertFalse(self.db.is_blocked("Bad Corp")); tap("s:home"); self.assertIn("Blocked 0 companies", self.tg.edits[-1][1])
        tap("s:u:nonsense:0:1"); self.assertIn("out of date", self.tg.toasts[-1])
        handle(self.tg, self.db, CFG, {"callback_query": {"id": "c", "data": "s:home", "from": {"id": 7}, "message": {"chat": {"id": 42}, "message_id": 700}}})
        self.assertEqual(len([e for e in self.tg.edits if "Stats" in e[1]]), 1)                        # a stranger's tap does nothing

    def test_typed_commands(self):
        self.assertIn("Blocked", self.say("block Bad Corp")); self.assertIn("Bad Corp", self.say("blocks"))
        self.assertIn("Unblocked", self.say("unblock bad corp"))
        self.say("title add fraud analyst"); self.say("title remove power bi"); self.say("max 10")
        eff = effective(CFG, self.db.settings())
        self.assertIn("fraud analyst", eff["search"]["titles"]); self.assertNotIn("power bi", eff["search"]["titles"]); self.assertEqual(eff["search"]["max_per_run"], 10)
        self.say("age 21"); self.assertEqual(effective(CFG, self.db.settings())["search"]["max_age_days"], 21)
        self.say("level junior"); self.say("years 3")
        self.assertEqual((effective(CFG, self.db.settings())["experience"]["level"], effective(CFG, self.db.settings())["experience"]["max_years"]), ("junior", 3))
        self.assertIn("Paused", self.say("pause")); self.assertIn("PAUSED", self.say("status"))
        self.assertIn("Commands", self.say("/help@my_bot")); self.assertIn("unknown command", self.say("dance"))

    def test_messages_render(self):
        row = self.db.job(self.jid); text = M.plain(M.job(row))
        self.assertIn("Data Analyst #1", text); self.assertIn("Company Scam Co", text)
        self.assertEqual(M.job_buttons(row, False)["inline_keyboard"][0][0]["text"], "Apply ↗")
        self.assertIn("more", M.plain(act(self.db, "more", row).text).lower() + "more")
        self.assertEqual(text_of("<p>a &amp; b</p><p>c</p>"), "a & b\nc")


if __name__ == "__main__":
    unittest.main()


class FullPost(unittest.TestCase):
    def test_bayt_page_is_read_when_the_job_came_from_bayt_first(self):
        from pathlib import Path
        from jobbot.sources import detail
        html = Path(__file__).with_name("bayt_page.html").read_text(encoding="utf-8")
        real = detail.get
        detail.get = lambda *a, **k: type("R", (), {"text": html})()
        try:
            # 11/25: found on Bayt first, LinkedIn second: no text, so "5 years" was never seen and the post went out
            j = J("MIS & Reporting Analyst | Al-Futtaim Automotive | Dubai", "Al Futtaim Group", "Dubai", False, url="https://www.bayt.com/en/uae/jobs/mis-reporting-analyst-5513543/")
            j.found = [("Bayt", j.url), ("LinkedIn", "https://www.linkedin.com/jobs/view/4494128207")]
            self.assertTrue(detail.needs_detail(j)); self.assertEqual(detail.add_detail(j), "Bayt")
            self.assertIn("5 years of relevant experience", j.description); self.assertIn("Power BI", j.description)
            self.assertEqual(experience(j, {"level": "junior", "max_years": 2, "senior_words": []}), "asks for 5+ years"); self.assertEqual(j.years, 5)
            self.assertFalse(detail.needs_detail(j))
            k = J("Analyst", "Z", "Dubai", False, url="https://indeed.test/1"); self.assertFalse(detail.needs_detail(k))
            k.found = [("Indeed", k.url), ("LinkedIn", "https://www.linkedin.com/jobs/view/5")]; self.assertTrue(detail.needs_detail(k))
        finally:
            detail.get = real
