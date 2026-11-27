"""Paths, config.toml and .env."""
from __future__ import annotations

import os
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JOBBOT_DATA", ROOT / "data"))
ENV_FILE = ROOT / ".env"
CONFIG_FILE = Path(os.environ.get("JOBBOT_CONFIG", ROOT / "config.toml"))


def load_env(path: Path = ENV_FILE) -> None:
    """KEY=value lines into os.environ; real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.split(" #", 1)[0].strip().strip('"').strip("'")
        if v:
            os.environ.setdefault(k.strip(), v)


def set_env(key: str, value: str, path: Path = ENV_FILE) -> None:
    """Write or replace one KEY=value line in .env (file kept private)."""
    lines = path.read_text().splitlines() if path.exists() else []
    out, done = [], False
    for line in lines:
        if line.split("=", 1)[0].strip() == key:
            out.append(f"{key}={value}"); done = True
        else:
            out.append(line)
    if not done:
        out.append(f"{key}={value}")
    path.write_text("\n".join(out) + "\n")
    path.chmod(0o600)
    os.environ[key] = value


def load_config(path: Path = CONFIG_FILE) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


def effective(cfg: dict, settings: dict) -> dict:
    """config.toml with the changes made from Telegram (title add/remove, exclude, max, strict) applied on top."""
    s = dict(cfg["search"])
    low = lambda xs: [x.lower() for x in xs]
    s["titles"] = [t for t in low(s["titles"]) if t not in settings.get("del_titles", [])] + [t for t in settings.get("add_titles", []) if t not in low(s["titles"])]
    s["exclude"] = [t for t in low(s["exclude"]) if t not in settings.get("del_exclude", [])] + [t for t in settings.get("add_exclude", []) if t not in low(s["exclude"])]
    if settings.get("max"):
        s["max_per_run"] = settings["max"]
    if settings.get("age"):
        s["max_age_days"] = settings["age"]
    loc = dict(cfg["location"])
    if "strict" in settings:
        loc["strict"] = settings["strict"]
    exp = {"level": "any", "max_years": 2, "senior_words": [], **cfg.get("experience", {})}
    if settings.get("level"):
        exp["level"] = settings["level"]
    if settings.get("years") is not None:
        exp["max_years"] = settings["years"]
    return {**cfg, "search": s, "location": loc, "experience": exp}
