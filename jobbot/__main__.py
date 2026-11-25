"""python -m jobbot run | listen | setup | say "<command>" """
from __future__ import annotations

import argparse
import sys
import time

from .config import DATA, load_config, load_env, set_env


def setup() -> int:
    """Find the chat to post in (the first chat that writes to the bot), save it, and say hello there."""
    from . import messages as M
    from .db import DB
    from .telegram import Telegram
    tg = Telegram(); me = tg.call("getMe"); cfg = load_config()
    print(f"Bot @{me['username']} is reachable.")
    print(f"Now open https://t.me/{me['username']} and send it any message.")
    print("For a group instead: add the bot to the group, make it an admin, and send a message in the group.")
    import os
    db = DB(DATA / "jobs.db"); end = time.time() + 300; chat = None; owner = os.environ.get("TELEGRAM_OWNER_ID", "")
    while time.time() < end and chat is None:
        for u in tg.updates(db.get("offset"), wait=20):
            db.put("offset", u["update_id"] + 1)
            m = u.get("message")
            sender = str(((m or {}).get("from") or {}).get("id", ""))
            if m and m.get("chat") and (not owner or sender == owner):       # once the bot has an owner, only they can move it
                chat = m["chat"]; owner = sender
    if chat is None:
        print("No message arrived in 5 minutes. Run setup again when ready."); return 1
    set_env("TELEGRAM_CHAT_ID", str(chat["id"])); set_env("TELEGRAM_OWNER_ID", owner); tg.chat_id = str(chat["id"])
    where = "this chat" if chat["type"] == "private" else f"the group {chat.get('title', '')}"
    tg.call("setMyCommands", commands=[{"command": c, "description": d} for c, d in M.MENU])
    tg.send(M.started(where, cfg["schedule"]["time"], cfg["schedule"]["timezone"]))
    print(f"Connected to {where} (chat id {chat['id']}, saved in .env).")
    if chat["type"] != "private":
        print("In a group the bot only sees plain messages and reactions if it is an admin. Slash commands (/status) and buttons always work.")
    print("Next: scripts/install_cron.sh")
    return 0


def main() -> int:
    load_env()
    p = argparse.ArgumentParser(prog="jobbot")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="search now and send what is new")
    r.add_argument("--dry-run", action="store_true", help="print instead of sending; nothing is remembered")
    r.add_argument("--why", action="store_true", help="with --dry-run: also list what was dropped and why")
    r.add_argument("--force", action="store_true", help="search even when paused")
    r.add_argument("--limit", type=int)
    l = sub.add_parser("listen", help="answer messages, buttons and reactions for a while")
    l.add_argument("--for", dest="seconds", type=int, default=55)
    sub.add_parser("setup", help="connect the bot to your chat or group")
    sub.add_parser("recheck", help="re-read the jobs still in the chat with today's rules and rewrite their messages")
    s = sub.add_parser("say", help='run a bot command here in the terminal, e.g. say "block Acme"')
    s.add_argument("text")
    a = p.parse_args()
    if a.cmd == "run":
        from .runner import run
        return run(a.dry_run, a.force, a.limit, a.why)
    if a.cmd == "listen":
        from .listener import listen
        return listen(a.seconds)
    if a.cmd == "setup":
        return setup()
    if a.cmd == "recheck":
        from .runner import recheck
        return recheck()
    from . import messages as M
    from .commands import command
    from .db import DB
    rep = command(DB(DATA / "jobs.db"), load_config(), a.text)
    print(M.plain(rep.text) if rep.text else "(search starts only from Telegram or: ./jobbot.sh run)" if rep.start_run else "")
    return 0


if __name__ == "__main__":
    from .telegram import TelegramError
    try:
        sys.exit(main())
    except TelegramError as e:
        print(f"Telegram: {e}"); sys.exit(1)
