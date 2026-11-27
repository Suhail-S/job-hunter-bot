"""What has been sent, what was done with it, the blocklist and the settings changed from Telegram."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .models import Job, clean_title, norm, same_company, same_text, shingles

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT UNIQUE, url TEXT, source TEXT, title TEXT, company TEXT, location TEXT,
  verdict TEXT, notes TEXT, salary TEXT, description TEXT, posted TEXT, sent_at TEXT, msg_id INTEGER,
  status TEXT DEFAULT '', status_at TEXT);
CREATE INDEX IF NOT EXISTS jobs_url ON jobs(url);
CREATE INDEX IF NOT EXISTS jobs_msg ON jobs(msg_id);
CREATE TABLE IF NOT EXISTS blocks(kind TEXT, value TEXT, label TEXT, created_at TEXT, PRIMARY KEY(kind, value));
CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS msgs(id INTEGER PRIMARY KEY, at TEXT);
CREATE TABLE IF NOT EXISTS skipped(key TEXT PRIMARY KEY, url TEXT, why TEXT, at TEXT);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class DB:
    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.c = sqlite3.connect(str(path), timeout=30)
        self.c.row_factory = sqlite3.Row
        self.c.executescript(SCHEMA)
        self._titles = self._texts = None
        for col in ("title", "company"):
            if col not in {r["name"] for r in self.c.execute("PRAGMA table_info(skipped)")}:
                self.c.execute(f"ALTER TABLE skipped ADD COLUMN {col} TEXT")
        have = {r["name"] for r in self.c.execute("PRAGMA table_info(jobs)")}
        for col, kind in (("level", "TEXT DEFAULT ''"), ("years", "INTEGER"), ("found", "TEXT"), ("masters", "TEXT DEFAULT ''"), ("min_years", "INTEGER"), ("masters_hint", "TEXT DEFAULT ''")):
            if col not in have:
                self.c.execute(f"ALTER TABLE jobs ADD COLUMN {col} {kind}")

    # ---- jobs ----
    def seen(self, job: Job) -> bool:
        if (self.c.execute("SELECT 1 FROM jobs WHERE key=? OR (url=? AND url!='')", (job.key, job.url)).fetchone() is not None
                or self.c.execute("SELECT 1 FROM skipped WHERE key=?", (job.key,)).fetchone() is not None):
            return True
        # the same title from the same employer written another way ("Halian" / "Halian | Managed Services, Recruitment...")
        if self._titles is None:
            self._titles = {}
            for r in self.c.execute("SELECT title, company FROM jobs UNION ALL SELECT title, company FROM skipped WHERE title IS NOT NULL"):
                self._titles.setdefault(clean_title(r["title"]), []).append(r["company"] or "")
        if any(same_company(c, job.company) for c in self._titles.get(clean_title(job.title), [])):
            return True
        # the same title with the same text under another company name: Indeed listed Siemens Energy's intern post as "Omterra" (11/27)
        if job.description:
            if self._texts is None:
                self._texts = {}
                for r in self.c.execute("SELECT title, description FROM jobs WHERE description != ''"):
                    self._texts.setdefault(clean_title(r["title"]), []).append(shingles(r["description"]))
            mine = shingles(job.description)
            return any(same_text(mine, t) for t in self._texts.get(clean_title(job.title), []))
        return False

    def skip(self, job: Job, why: str):
        """A job read in full and found unsuitable: remembered so its page is not fetched again every day."""
        self.c.execute("INSERT OR REPLACE INTO skipped(key,url,why,at,title,company) VALUES(?,?,?,?,?,?)", (job.key, job.url, why, now(), job.title, job.company)); self.c.commit()
        self._titles = None

    def add(self, job: Job) -> int:
        cur = self.c.execute(
            "INSERT INTO jobs(key,url,source,title,company,location,verdict,notes,salary,description,posted,sent_at,level,years,found,masters,min_years,masters_hint) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (job.key, job.url, job.source, job.title, job.company, job.location, job.verdict, json.dumps(job.notes), job.salary,
             job.description[:6000], job.posted.isoformat() if job.posted else None, now(), job.level, job.years, json.dumps(job.found or [(job.source, job.url)]), job.masters, job.min_years, job.masters_hint))
        self.c.commit(); self._titles = self._texts = None
        return cur.lastrowid

    def set_msg(self, job_id: int, msg_id: int):
        self.c.execute("UPDATE jobs SET msg_id=? WHERE id=?", (msg_id, job_id)); self.c.commit()

    def drop(self, job_id: int):
        """A job whose message could not be sent: forget it so the next run tries again."""
        self.c.execute("DELETE FROM jobs WHERE id=?", (job_id,)); self.c.commit()

    def job(self, job_id) -> sqlite3.Row | None:
        return self.c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()

    def job_by_msg(self, msg_id) -> sqlite3.Row | None:
        return self.c.execute("SELECT * FROM jobs WHERE msg_id=?", (msg_id,)).fetchone() if msg_id else None

    def set_status(self, job_id: int, status: str):
        self.c.execute("UPDATE jobs SET status=?, status_at=? WHERE id=?", (status, now(), job_id)); self.c.commit()

    def with_status(self, status: str, limit: int = 30) -> list:
        return self.c.execute("SELECT * FROM jobs WHERE status=? ORDER BY status_at DESC LIMIT ?", (status, limit)).fetchall()

    def since(self, iso: str) -> list:
        return self.c.execute("SELECT * FROM jobs WHERE sent_at>=? ORDER BY id", (iso,)).fetchall()

    def counts(self) -> dict:
        r = self.c.execute("SELECT COUNT(*) n, SUM(status='applied') a, SUM(status='saved') s FROM jobs").fetchone()
        return {"sent": r["n"], "applied": r["a"] or 0, "saved": r["s"] or 0}

    # ---- every message in the chat, for "clear" ----
    def remember_msg(self, msg_id: int):
        self.c.execute("INSERT OR IGNORE INTO msgs VALUES(?,?)", (msg_id, now())); self.c.commit()

    def msgs(self, keep_tracked: bool) -> list[int]:
        """Message ids to delete. keep_tracked leaves the posts of jobs you saved or applied to."""
        kept = {r["msg_id"] for r in self.c.execute("SELECT msg_id FROM jobs WHERE status IN ('saved','applied') AND msg_id IS NOT NULL")} if keep_tracked else set()
        return [r["id"] for r in self.c.execute("SELECT id FROM msgs ORDER BY id") if r["id"] not in kept]

    def forget_msgs(self, ids: list[int]):
        for i in ids:
            self.c.execute("DELETE FROM msgs WHERE id=?", (i,)); self.c.execute("UPDATE jobs SET msg_id=NULL WHERE msg_id=?", (i,))
        self.c.commit()

    # ---- blocklist ----
    def block(self, kind: str, label: str) -> bool:
        value = norm(label) if kind == "company" else label.strip().lower()
        if not value:
            return False
        self.c.execute("INSERT OR REPLACE INTO blocks VALUES(?,?,?,?)", (kind, value, label.strip(), now())); self.c.commit()
        return True

    def unblock(self, label: str) -> int:
        n = self.c.execute("DELETE FROM blocks WHERE value IN (?,?)", (norm(label), label.strip().lower())).rowcount
        self.c.commit()
        return n

    def is_blocked(self, company: str) -> bool:
        return self.c.execute("SELECT 1 FROM blocks WHERE kind='company' AND value=?", (norm(company),)).fetchone() is not None

    def blocks(self) -> list:
        return self.c.execute("SELECT * FROM blocks ORDER BY kind, label").fetchall()

    def block_rows(self) -> list[tuple]:
        return [(r["kind"], r["value"]) for r in self.blocks()]

    # ---- small values ----
    def get(self, k: str, default=None):
        r = self.c.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return json.loads(r["v"]) if r else default

    def put(self, k: str, v):
        self.c.execute("INSERT OR REPLACE INTO kv VALUES(?,?)", (k, json.dumps(v))); self.c.commit()

    def settings(self) -> dict:
        return self.get("settings", {})
