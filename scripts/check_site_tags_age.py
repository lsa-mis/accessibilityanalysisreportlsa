#!/usr/bin/env python3
"""Remind the team when data/site-tags.csv gets stale.

Site tags come only from a manual Siteimprove export, so nothing refreshes
them unless someone exports again. Run by
.github/workflows/site-tags-reminder.yml: when the last import is older than
the limit this opens one GitHub issue, and after the next import it closes
that issue again.

An import is the newest commit to either data/site-tags.csv or
data/site-tags-checked.json. update_site_tags.py writes the second one with
every import, also when the export matches the committed CSV exactly: such
an export changes no tags, but it shows that someone checked.

    python3 scripts/check_site_tags_age.py --dry-run    # only say what it would do
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSV_RELATIVE = "data/site-tags.csv"
CHECKED_RELATIVE = "data/site-tags-checked.json"
DEFAULT_MAX_AGE_DAYS = 30
# An open issue whose title starts with this is the reminder.
TITLE_PREFIX = "Refresh site-tags.csv"

ISSUE_BODY = """\
The site export was last imported on **{day}**, {age} days ago. The dashboard and the Asana sync take site tags \
only from `{path}`, so sites added or retagged in Siteimprove since then are missing or out of date.

**To refresh it**

1. In Siteimprove, open **Settings → Sites** and choose **Export**. Clear any search or filter first.
2. Run `python3 scripts/update_site_tags.py ~/Downloads/sites.csv --pr`, then merge the pull request it opens. \
If nothing changed in Siteimprove, that pull request only records the check.

This issue closes on its own after the next import. More detail is in \
`docs/site-tags.md`.
"""


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], cwd=ROOT, check=True, text=True, capture_output=True).stdout.strip()


def last_commit(path: str) -> datetime | None:
    """When a file last changed on the default branch, or None if it never did.

    Asked of the GitHub API because a workflow checkout is shallow, so
    `git log` there only knows the newest commit.
    """
    stamp = gh("api", f"repos/{{owner}}/{{repo}}/commits?path={path}&per_page=1",
               "--jq", ".[0].commit.committer.date")
    if not stamp or stamp == "null":
        return None
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def last_updated() -> datetime:
    """When the site export was last imported: the newest commit to the CSV or to the record of the last check."""
    found = [stamp for stamp in (last_commit(CSV_RELATIVE), last_commit(CHECKED_RELATIVE)) if stamp]
    if not found:
        raise SystemExit(f"{CSV_RELATIVE} has no commits on the default branch.")
    return max(found)


def open_reminder() -> int | None:
    issues = json.loads(gh("issue", "list", "--state", "open", "--limit", "200", "--json", "number,title"))
    return next((issue["number"] for issue in issues if issue["title"].startswith(TITLE_PREFIX)), None)


def check(max_age_days: int, assignees: list[str], dry_run: bool, now: datetime | None = None) -> str:
    """Open or close the reminder as needed and return a line saying what happened."""
    updated = last_updated()
    day = updated.date().isoformat()
    age = ((now or datetime.now(timezone.utc)) - updated).days
    reminder = open_reminder()
    state = (f"The site export was last imported {age} day{'' if age == 1 else 's'} ago ({day}); "
             f"the limit is {max_age_days}.")
    if age > max_age_days and reminder is None:
        if dry_run:
            return f"{state} Dry run: would open a reminder issue."
        gh("issue", "create", "--title", f"{TITLE_PREFIX} (last updated {day})",
           "--body", ISSUE_BODY.format(path=CSV_RELATIVE, day=day, age=age),
           *(argument for name in assignees for argument in ("--assignee", name)))
        return f"{state} Opened a reminder issue."
    if age <= max_age_days and reminder is not None:
        if dry_run:
            return f"{state} Dry run: would close reminder #{reminder}."
        gh("issue", "close", str(reminder), "--comment", f"The site export was imported on {day}. Closing.")
        return f"{state} Closed reminder #{reminder}."
    if reminder is not None:
        return f"{state} Reminder #{reminder} is already open."
    return f"{state} Nothing to do."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Open or close the reminder to refresh data/site-tags.csv.")
    parser.add_argument("--max-age-days", type=int,
                        default=int(os.environ.get("SITE_TAGS_MAX_AGE_DAYS") or DEFAULT_MAX_AGE_DAYS),
                        help=f"days before the file counts as stale (default {DEFAULT_MAX_AGE_DAYS})")
    parser.add_argument("--dry-run", action="store_true", help="report the decision without touching any issue")
    arguments = parser.parse_args(argv)
    assignees = [name.strip() for name in os.environ.get("SITE_TAGS_REMINDER_ASSIGNEES", "").split(",")
                 if name.strip()]
    print(check(arguments.max_age_days, assignees, arguments.dry_run))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
