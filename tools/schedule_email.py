#!/usr/bin/env python3
"""Scheduled send of AI Brief issues to subscribers (Shashank, December 8, 2026).

"push" puts the issue on the site and sends the test email to Shashank alone (email/pending/DATE.json,
as before). It also writes email/schedule/DATE.json with a send time: 9:00 am Toronto time on the day of
the push by default. Until that time Shashank can change the time or cancel the send himself, on GitHub,
with no Claude session involved: Actions, "Schedule the subscriber email", Run workflow. When the time
comes, this script moves the email from email/pending/ to email/daily/ (the same move "send" makes),
commits it and mails every subscriber through tools/send_email.py.

    python3 tools/schedule_email.py due                       send every email whose time has come (cron)
    python3 tools/schedule_email.py set DATE HH:MM [DAY]      new send time, Toronto time (DAY: YYYY-MM-DD,
                                                              default the next day that time comes)
    python3 tools/schedule_email.py cancel DATE               no scheduled send; "send" or a new time later
    python3 tools/schedule_email.py now DATE                  send now
    python3 tools/schedule_email.py show                      list the schedule

DATE may be "latest": the newest issue still waiting in email/pending/. Every change is committed and
pushed by the workflow. A push made with the workflow's own token starts no other workflow, so this
script sends the email itself rather than leaving it to email.yml.

GitHub runs scheduled workflows late at busy times, usually by a few minutes and sometimes by more than
half an hour, so 9:00 means "at the first check after 9:00". The cron runs every 15 minutes.
"""
import datetime
import json
import os
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Toronto")
ROOT = Path(__file__).resolve().parent.parent
PENDING, DAILY, SCHEDULE = ROOT / "email" / "pending", ROOT / "email" / "daily", ROOT / "email" / "schedule"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import send_email  # noqa: E402


def note(msg):
    send_email.note(msg)


def now():
    return datetime.datetime.now(TZ)


def load(date):
    p = SCHEDULE / f"{date}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def save(date, s, why):
    SCHEDULE.mkdir(parents=True, exist_ok=True)
    s.setdefault("history", []).append({"at": now().isoformat(timespec="minutes"), "change": why})
    (SCHEDULE / f"{date}.json").write_text(json.dumps(s, indent=1) + "\n", encoding="utf-8")


def latest():
    files = sorted(PENDING.glob("*.json"))
    if not files:
        raise SystemExit("No issue is waiting in email/pending/: nothing to schedule.")
    return files[-1].stem


def resolve(date):
    date = latest() if date in ("", "latest") else date
    if (DAILY / f"{date}.json").exists():
        raise SystemExit(f"{date} has already gone to subscribers; its schedule can no longer change.")
    if not (PENDING / f"{date}.json").exists():
        raise SystemExit(f"No test email for {date} in email/pending/: push the issue first.")
    return date


def label(when):
    return when.strftime("%A %B %-d at %-I:%M %p Toronto time")


def set_time(date, hhmm, day=""):
    date = resolve(date)
    h, m = (int(x) for x in hhmm.strip().split(":"))
    if day:
        when = datetime.datetime.combine(datetime.date.fromisoformat(day), datetime.time(h, m), TZ)
    else:
        when = datetime.datetime.combine(now().date(), datetime.time(h, m), TZ)
        if when <= now():
            when += datetime.timedelta(days=1)
    if when <= now():
        raise SystemExit(f"{label(when)} has already passed; pick a later time.")
    s = load(date) or {"date": date}
    s.update(send_at=when.isoformat(timespec="minutes"), status="scheduled")
    save(date, s, f"time set to {label(when)}")
    note(f"{date}: subscribers get it {label(when)} (or at the first check after, within about 15 minutes).")
    return date


def cancel(date):
    date = resolve(date)
    s = load(date) or {"date": date}
    s["status"] = "cancelled"
    save(date, s, "cancelled")
    note(f"{date}: scheduled send cancelled. Subscribers get nothing until a new time is set or Shashank says send.")
    return date


def deliver(date, why):
    """Move the email to email/daily/ (what "send" does), commit, push, then mail every subscriber."""
    src, dst = PENDING / f"{date}.json", DAILY / f"{date}.json"
    DAILY.mkdir(parents=True, exist_ok=True)
    os.replace(src, dst)
    s = load(date) or {"date": date}
    s["status"] = "sent"
    save(date, s, why)
    git("add", "-A", "email")
    git("commit", "-m", f"Send {date} to subscribers ({why})")
    git("push")
    send_email.send(str(dst), os.environ.get("BUTTONDOWN_API_KEY", "").strip(), bool(os.environ.get("SCHEDULE_DRY_RUN")))


def send_now(date):
    date = resolve(date)
    deliver(date, "sent now from GitHub")


def due():
    sent = 0
    for p in sorted(SCHEDULE.glob("*.json")) if SCHEDULE.exists() else []:
        s = json.loads(p.read_text(encoding="utf-8"))
        date = p.stem
        if s.get("status") != "scheduled" or not s.get("send_at"):
            continue
        if (DAILY / f"{date}.json").exists():
            s["status"] = "sent"
            save(date, s, "already sent with \"send\"")
            git("add", "-A", "email")
            git("commit", "-m", f"Schedule {date}: already sent")
            git("push")
            continue
        if not (PENDING / f"{date}.json").exists():
            continue
        if datetime.datetime.fromisoformat(s["send_at"]) <= now():
            deliver(date, f"scheduled for {label(datetime.datetime.fromisoformat(s['send_at']))}")
            sent += 1
    if not sent:
        note("Nothing due.")


def show():
    for p in sorted(SCHEDULE.glob("*.json"))[-7:] if SCHEDULE.exists() else []:
        s = json.loads(p.read_text(encoding="utf-8"))
        when = label(datetime.datetime.fromisoformat(s["send_at"])) if s.get("send_at") else "no time"
        note(f"{p.stem}: {s.get('status')}, {when}")


def git(*args):
    if os.environ.get("SCHEDULE_DRY_RUN"):
        print("git", *args)
        return
    subprocess.run(["git", *args], cwd=ROOT, check=True)


def main(argv):
    if argv[:1] == ["due"]:
        due()
    elif argv[:1] == ["set"] and len(argv) in (3, 4):
        date = set_time(argv[1], argv[2], argv[3] if len(argv) == 4 else "")
        git("add", "-A", "email/schedule")
        git("commit", "-m", f"Schedule {date}: {argv[2]}")
        git("push")
    elif argv[:1] == ["cancel"] and len(argv) == 2:
        date = cancel(argv[1])
        git("add", "-A", "email/schedule")
        git("commit", "-m", f"Schedule {date}: cancelled")
        git("push")
    elif argv[:1] == ["now"] and len(argv) == 2:
        send_now(argv[1])
    elif argv[:1] == ["show"]:
        show()
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
