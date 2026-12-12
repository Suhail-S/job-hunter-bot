# Job hunter bot

Searches job sites once a day and sends the new data / analytics jobs to Telegram: jobs in the UAE, and remote jobs
that someone living in the UAE can take. Each job arrives as one message with buttons to apply, track it, or block
the company.

## Example run

A dry run from the terminal (`./jobbot.sh run --dry-run`): it searches and prints, sends nothing and remembers nothing.
In normal use the same jobs arrive in Telegram, one message each, with the buttons described under [Using it](#using-it).

**1. It reads every site, then filters** by title, seniority, age and location:

![Search stage](docs/screenshots/search.png)

**2. What is left is what would be sent:**

![Results](docs/screenshots/results.png)

## Install

Needs Python 3.11 or newer on Linux or macOS, and a Telegram account.

```sh
git clone https://github.com/Suhail-S/job-hunter-bot.git && cd job-hunter-bot
pip install -r requirements.txt      # just `requests`
./jobbot.sh run --dry-run            # try it before connecting Telegram
```

## Set up (once)

1. In Telegram, talk to **@BotFather**: `/newbot`, pick a name, copy the token it gives you.
2. `cp .env.example .env` and paste the token after `TELEGRAM_BOT_TOKEN=`.
3. `./jobbot.sh setup` and then send the new bot any message. It replies "Job hunter is connected".
   For a **group** instead of a private chat: create the group, add the bot, make it an admin, and send a message
   in the group while setup is waiting.
4. `scripts/install_cron.sh` starts the daily search (09:00 Dubai time, change it in `config.toml`).

Optional:

- LinkedIn, Indeed and Bayt: `sudo apt install python3-venv`, then `scripts/setup_jobspy.sh`.
- Google for Jobs: a free key from rapidapi.com (search "JSearch") in `.env` as `RAPIDAPI_KEY=`.

## Using it

Send `help` to the bot for the full list. The main ones:

| You do | What happens |
| --- | --- |
| Tap **Apply ↗** | opens the post |
| Tap **✅ Applied** / **⭐ Save** | tracked; `applied` and `saved` list them |
| Tap **👎 Not interested** | removes the post from the chat; it is never sent again |
| Tap **🚫 Block company** | that company is never sent again (tap again to undo) |
| `block Acme Corp` | block a company by name |
| `blockword some phrase` | skip every post containing it (a recruiter's name, a phone number) |
| `run` | search right now |
| `stats` | counts of applied, not interested and blocked, with buttons that open each list (undo, restore, unblock) |
| `status`, `last`, `sites` | what happened in the last search |
| `title add ...`, `exclude add ...`, `max 30`, `strict on` | change what is searched |
| `pause` / `resume` | stop and restart the daily search |
| `clear` / `clear all` | delete the messages in the chat (`clear` keeps jobs you saved or applied to) |

Reply to a job's message with `applied`, `save`, `more` or `block`, or react to it: 👍 applied, ❤ save, 👎 block, 👀 full text.

Only the Telegram account that ran setup is obeyed (`TELEGRAM_OWNER_ID` in `.env`); anyone else gets no answer.
The same job on several sites is sent once, with a "Found on" line linking each site.

Icons: 🇦🇪 in the UAE · 🌍 remote and open to the UAE · ❔ remote, but the post does not say where you must live.

## What is searched

RemoteOK, Remotive, We Work Remotely, Arbeitnow, Jobicy, Himalayas, the Hacker News "Who is hiring?" thread, and the
career pages listed in `config.toml` under `[companies]` work out of the box, as do Workable's job search, Amazon careers, Working Nomads, Real Work From Anywhere, Foundit Gulf and Tanqeeb (UAE boards
that also relay Naukri Gulf, GulfTalent, LinkedIn and Bayt posts). LinkedIn / Indeed / Bayt and Google for
Jobs need the optional steps above.

A job is sent when its title matches `[search] titles`, it is at most `max_age_days` old, it is not blocked, it was
not sent before, and it passes the experience and location checks.

Experience: with `level = "junior"` in `config.toml` (or `level junior` in Telegram) senior titles, posts the site marks as
senior, and posts asking for more than `max_years` years are skipped; `level any` turns that off.

Location:

- in the UAE: always (unless the post says UAE nationals only);
- remote and marked worldwide / EMEA / Middle East: yes;
- remote but limited to another country, or asking for citizenship, a clearance or the right to work elsewhere: no;
- remote with no place named: sent with ❔ (`strict on` drops these).

## From the terminal

    ./jobbot.sh run --dry-run          # search and print, send nothing, remember nothing
    ./jobbot.sh run --dry-run --why    # also list what was dropped and why
    ./jobbot.sh say "blocks"           # any bot command
    python3 -m unittest discover tests

Data lives in `data/jobs.db`; the cron log is `data/cron.log`.
