"""The dead man's switch for the Morning Brief.

This file fetches nothing, renders nothing and sends nothing. Once a day,
after the scheduled brief window has passed, it asks three questions:

    1. Did today's brief actually get delivered and archived?
    2. Was items.json built fresh today?
    3. Did it contain real stories?

and it fails on purpose when any answer is no - because GitHub emails you
about a workflow that fails and says nothing at all about a workflow that
never ran.

Standard library only. A monitor with dependencies can break on its own.
"""
import json
import os
import sys
from datetime import datetime, timezone

CHECK_AFTER_HOUR_UTC = 5   # 10:00am PKT (after 7:17am and 8:23am PKT runs)
MAX_AGE_HOURS = 12
BRIEF = "briefs/{date}-brief.html"

now = datetime.now(timezone.utc)
today = now.date().isoformat()
wanted = BRIEF.format(date=today)
delivered = os.path.exists(wanted)

with open("items.json", encoding="utf-8") as f:
    data = json.load(f)

built = datetime.fromisoformat(data["built_at"])
if built.tzinfo is None:
    built = built.replace(tzinfo=timezone.utc)

items = len(data.get("items", []))
age_hours = (now - built).total_seconds() / 3600

print("checked at      : " + now.isoformat())
print("items.json built: " + built.isoformat())
print("items.json age  : " + str(round(age_hours, 2)) + " h")
print("items available : " + str(items))
print("brief delivered : " + (wanted if delivered else "NOT FOUND (" + wanted + ")"))

if now.hour < CHECK_AFTER_HOUR_UTC and not delivered:
    print("Before the daily check cutoff (05:00 UTC / 10:00am PKT). Nothing to alarm yet.")
    sys.exit(0)

if not delivered:
    print(
        "::error::NO BRIEF DELIVERED TODAY. Expected " + wanted
        + ". Either GitHub's scheduler dropped both morning runs, Gemini failed, "
        + "or SMTP delivery failed. Check the Actions tab."
    )
    sys.exit(1)

if age_hours > MAX_AGE_HOURS:
    print(
        "::error::Brief exists for today, but items.json is "
        + str(round(age_hours, 1)) + " hours old (limit " + str(MAX_AGE_HOURS) + "h)."
    )
    sys.exit(1)

if items == 0:
    print("::error::items.json holds zero items. Check whether the feed URLs moved.")
    sys.exit(1)

print("OK - " + str(items) + " fresh items, brief delivered and archived at " + wanted)
