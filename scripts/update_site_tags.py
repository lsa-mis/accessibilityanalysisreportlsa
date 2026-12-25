#!/usr/bin/env python3
"""Turn a Siteimprove site export into data/site-tags.csv.

    python3 scripts/update_site_tags.py ~/Downloads/sites.csv         # preview
    python3 scripts/update_site_tags.py ~/Downloads/sites.csv --pr    # open a pull request

Export the file in Siteimprove (Settings -> Sites -> Export) and pass it in.
The script then:

  1. Keeps private data out. This repository is public and the export names
     every user with access to each site, so "Users with access" is swapped
     for the placeholder text earlier exports carried. A column the script
     has never seen is blanked. Every other byte of the export is preserved.
  2. Checks the file: the right export, one row per site, and not filtered
     or cut short compared with the current file.
  3. Prints what changed.
  4. With --pr, commits the file on a branch cut from the latest main and
     opens a pull request. With --write it only replaces the local file.
     With neither it changes nothing. Either way data/site-tags-checked.json
     goes with the file: it records the date of the export.

An export that matches the committed file exactly changes no tags, but it is
still a check, and the site tags reminder counts from the last check. So
--pr then opens a pull request that changes only data/site-tags-checked.json
(and --write writes only that file).
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSV_RELATIVE = "data/site-tags.csv"
# The date of the last export that was imported, whether or not it changed
# the CSV. The site tags reminder (check_site_tags_age.py) counts from the
# newest commit to either file, so an export that matches the committed file
# exactly still shows that someone checked.
CHECKED_RELATIVE = "data/site-tags-checked.json"
BASE_BRANCH = "main"
BRANCH_PREFIX = "update-site-tags-"

# Only these columns are published as exported. Anything else is replaced,
# so a column Siteimprove adds later stays out of the public repository
# until someone checks it and lists it here.
PUBLISHABLE = {
    "site_id", "site_name", "site_url", "has_content_site", "has_analytics_site",
    "number_of_tags", "tags", "number_of_users_with_access",
    "pages_crawled_in_last_scan", "pages_stored_in_content_site",
    "page_visits_last_month", "site_creation_date",
}
REQUIRED = ("site_id", "site_name", "site_url", "tags")
# Names everyone with access to the site. Siteimprove itself printed this
# text here when the export covered too many sites, so reusing it leaves
# rows that did not change identical to the committed file.
USERS_COLUMN = "users_with_access"
USERS_PLACEHOLDER = "Too many sites selected, narrow your selection to get access detail"

# An export missing this share of the current sites, or with this share of
# sites untagged, was probably filtered or is the wrong report.
MAX_REMOVED_SHARE = 0.2
MAX_UNTAGGED_SHARE = 0.1
LIST_LIMIT = 300

TAG_SPLIT = re.compile(r"[,|;]")  # same rule as the loaders that read the file

Row = dict


class ExportError(Exception):
    """The export (or the repository state) is not safe to proceed with."""


# --------------------------------------------------------------------------
# Reading and rewriting the export without disturbing anything else
# --------------------------------------------------------------------------

def normalize(header: str) -> str:
    """'Site ID' / 'site_id' / 'site id' all name the same column."""
    return header.strip().lower().replace(" ", "_")


def unquote(cell: str) -> str:
    if len(cell) >= 2 and cell[0] == '"' and cell[-1] == '"':
        return cell[1:-1].replace('""', '"')
    return cell


def quote(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def split_records(text: str, delimiter: str) -> list[tuple[list[str], str]]:
    """Split CSV text into (raw cells, line ending) records.

    Cells keep their quotes and escapes, so joining them back reproduces
    the input exactly. That is what lets the script change one column and
    guarantee the rest of the export is untouched.
    """
    unquoted_end = re.compile("[" + re.escape(delimiter) + "\r\n]")
    records: list[tuple[list[str], str]] = []
    cells: list[str] = []
    position, length = 0, len(text)
    while True:
        if text.startswith('"', position):
            search = position + 1
            while True:
                closing = text.find('"', search)
                if closing == -1:
                    raise ExportError(f"Row {len(records) + 1} has a quote that is never closed.")
                if not text.startswith('"', closing + 1):
                    break
                search = closing + 2  # a doubled quote is an escaped quote
            end = closing + 1
        else:
            match = unquoted_end.search(text, position)
            end = match.start() if match else length
        cells.append(text[position:end])
        position = end
        if position >= length:
            records.append((cells, ""))
            return records
        if text.startswith(delimiter, position):
            position += len(delimiter)
            continue
        ending = "\r\n" if text.startswith("\r\n", position) else text[position]
        if ending not in ("\r\n", "\n", "\r"):
            raise ExportError(f"Row {len(records) + 1} has text after a closing quote.")
        records.append((cells, ending))
        cells = []
        position += len(ending)
        if position >= length:
            return records


@dataclass
class Table:
    """One CSV file as raw cells, so it can be written back byte for byte."""

    bom: bytes
    codec: str
    delimiter: str
    records: list[tuple[list[str], str]]

    def columns(self) -> list[str]:
        return [normalize(unquote(cell)) for cell in self.records[0][0]]

    def rows(self) -> list[Row]:
        columns = self.columns()
        return [dict(zip(columns, map(unquote, cells))) for cells, _ in self.records[1:] if cells != [""]]

    def encode(self) -> bytes:
        text = "".join(self.delimiter.join(cells) + ending for cells, ending in self.records)
        return self.bom + text.encode(self.codec)


def parse(raw: bytes) -> Table:
    """Read UTF-16 (Siteimprove's default) or UTF-8, tab- or comma-separated."""
    bom, codec = b"", "utf-8"
    for mark, name in ((b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be"), (b"\xef\xbb\xbf", "utf-8")):
        if raw.startswith(mark):
            bom, codec = mark, name
            break
    try:
        text = raw[len(bom):].decode(codec)
    except UnicodeDecodeError:
        raise ExportError("The file is not readable text. Is it the CSV export from Siteimprove?") from None
    delimiter = "\t" if "\t" in text.split("\n", 1)[0] else ","
    table = Table(bom, codec, delimiter, split_records(text, delimiter))
    if table.encode() != raw:
        raise ExportError("Internal check failed: the file could not be reproduced unchanged.")
    return table


def check_structure(table: Table) -> None:
    columns = table.columns()
    missing = [name for name in REQUIRED if name not in columns]
    if missing:
        raise ExportError(
            "This is not the per-site export: it has no "
            + ", ".join(f"'{name.replace('_', ' ')}'" for name in missing)
            + f" column (found: {', '.join(unquote(cell) for cell in table.records[0][0])}). "
            "In Siteimprove use Settings → Sites → Export on the site list, not the tag-summary report."
        )
    if len(set(columns)) != len(columns):
        raise ExportError("The header names a column twice.")
    id_index = columns.index("site_id")
    seen: dict[str, int] = {}
    for number, (cells, _) in enumerate(table.records[1:], start=2):
        if cells == [""]:
            continue  # blank line
        if len(cells) != len(columns):
            raise ExportError(f"Row {number} has {len(cells)} columns; the header has {len(columns)}.")
        site_id = unquote(cells[id_index]).strip()
        if not site_id.isdigit():
            raise ExportError(f"Row {number}: Site ID {site_id!r} is not a number.")
        if site_id in seen:
            raise ExportError(f"Site ID {site_id} is on rows {seen[site_id]} and {number}.")
        seen[site_id] = number
    if not seen:
        raise ExportError("The export lists no sites.")


def read_like_the_loaders(raw: bytes) -> list[list[str]]:
    """Parse with the csv module exactly as fetch_siteimprove.py and
    asana_sync do, independently of split_records above."""
    text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
    delimiter = "\t" if "\t" in text.split("\n", 1)[0] else ","
    csv.field_size_limit(2**31 - 1)  # the user lists run to tens of thousands of characters
    return [row for row in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter) if row]


def prepare(raw: bytes) -> tuple[bytes, list[Row], list[str]]:
    """Check an export and make it publishable.

    Returns (bytes to commit, its rows, labels of the columns withheld).
    """
    table = parse(raw)
    check_structure(table)
    header = table.records[0][0]
    withheld = {index: (USERS_PLACEHOLDER if name == USERS_COLUMN else "")
                for index, name in enumerate(table.columns()) if name not in PUBLISHABLE}
    for cells, _ in table.records[1:]:
        if cells == [""]:
            continue
        for index, value in withheld.items():
            cells[index] = quote(value)
    cleaned = table.encode()

    # Prove it with a second parser: the same rows, the withheld columns
    # hold only their replacement, and every other cell is unchanged.
    before, after = read_like_the_loaders(raw), read_like_the_loaders(cleaned)
    intact = len(before) == len(after) and before[0] == after[0] and all(
        len(old) == len(new) == len(header)
        and all(new[index] == withheld.get(index, old[index]) for index in range(len(new)))
        for old, new in zip(before[1:], after[1:])
    )
    if not intact:
        raise ExportError("Internal check failed: the cleaned file does not match the export. Nothing was written.")
    return cleaned, table.rows(), [unquote(header[index]) for index in withheld]


def load_rows(raw: bytes) -> list[Row]:
    table = parse(raw)
    check_structure(table)
    return table.rows()


# --------------------------------------------------------------------------
# What changed
# --------------------------------------------------------------------------

def tags_of(row: Row) -> frozenset[str]:
    return frozenset(tag.strip() for tag in TAG_SPLIT.split(row.get("tags", "")) if tag.strip())


def comparable_url(url: str) -> str:
    url = url.strip().lower()
    for prefix in ("https://", "http://", "www."):
        if url.startswith(prefix):
            url = url[len(prefix):]
    return url.rstrip("/")


def plural(count: int, noun: str) -> str:
    return f"{count:,} {noun}" + ("" if count == 1 else "s")


def bullet_list(items: list[str], indent: str = "  ") -> list[str]:
    lines = [f"{indent}- {item}" for item in items[:LIST_LIMIT]]
    if len(items) > LIST_LIMIT:
        lines.append(f"{indent}- …and {len(items) - LIST_LIMIT:,} more")
    return lines


@dataclass
class Summary:
    before: int
    after: int
    added: list[Row]
    removed: list[Row]
    retagged: list[tuple[Row, Row]]
    moved: list[tuple[Row, Row]]      # same site ID, new URL
    recreated: list[tuple[Row, Row]]  # same URL, new site ID
    untagged: list[Row]               # no tags now; new, or had tags before
    untagged_total: int
    pages_changed: int
    tag_counts: list[tuple[str, int, int]]

    def counts_line(self) -> str:
        line = f"{self.after:,} sites"
        if self.before:
            line += f" (previously {self.before:,}): {len(self.added):,} added, {len(self.removed):,} removed"
            line += f", {len(self.retagged):,} retagged"
        return line + "."

    def markdown(self, export_label: str, withheld: list[str], pull_request: bool = False) -> str:
        lines = ["## Summary", "",
                 f"Replaces `{CSV_RELATIVE}` with the {export_label} per-site export from Siteimprove "
                 "(Settings → Sites → Export).", ""]
        if self.before:
            lines.append(f"- **Sites:** {self.after:,} (previously {self.before:,}). "
                         f"{len(self.added):,} added, {len(self.removed):,} removed.")
        else:
            lines.append(f"- **Sites:** {self.after:,}. There was no earlier file to compare with.")
        if self.retagged:
            patterns = Counter(
                " ".join([*(f"+{tag}" for tag in sorted(tags_of(new) - tags_of(old))),
                          *(f"−{tag}" for tag in sorted(tags_of(old) - tags_of(new)))])
                for old, new in self.retagged)
            shown = ", ".join(f"{count} × {pattern}" for pattern, count in patterns.most_common(6))
            more = "" if len(patterns) <= 6 else ", …"
            lines.append(f"- **Retagged:** {plural(len(self.retagged), 'existing site')} ({shown}{more}).")
        if self.tag_counts:
            shown = ", ".join(f"{tag} {old:,} → {new:,}" for tag, old, new in self.tag_counts[:12])
            more = "" if len(self.tag_counts) <= 12 else ", …"
            lines.append(f"- **Sites per tag:** {shown}{more}.")
        if self.moved:
            shown = "; ".join(f"`{old['site_url']}` → `{new['site_url']}`" for old, new in self.moved[:5])
            more = "" if len(self.moved) <= 5 else f"; …and {len(self.moved) - 5:,} more"
            lines.append(f"- **URL changes:** {shown}{more}")
        if self.pages_changed:
            lines.append(f"- **Pages crawled:** updated on {plural(self.pages_changed, 'site')}.")

        notes = []
        if any(normalize(label) == USERS_COLUMN for label in withheld):
            notes.append('"Users with access" holds the placeholder text instead of user names, '
                         "because this repository is public.")
        unknown = [label for label in withheld if normalize(label) != USERS_COLUMN]
        if unknown:
            notes.append("Left blank because the import script does not list them as safe to publish: "
                         + ", ".join(f'"{label}"' for label in unknown) + ".")
        notes.append("Every other field matches the export exactly.")
        lines += ["", " ".join(notes)]

        if self.untagged or self.recreated:
            lines += ["", "## Heads-up", ""]
        if self.untagged:
            lines.append(f"- **{plural(len(self.untagged), 'new or changed site')} "
                         f"{'has' if len(self.untagged) == 1 else 'have'} no tags in Siteimprove.** "
                         "They show untagged until someone tags them there:")
            lines += bullet_list([row["site_url"] for row in self.untagged])
        if self.recreated:
            lines.append(f"- **{plural(len(self.recreated), 'site')} "
                         f"{'was' if len(self.recreated) == 1 else 'were'} re-created in Siteimprove with a new ID**, "
                         "so earlier score history does not carry over:")
            lines += bullet_list([f"`{new['site_url']}` ({old['site_id']} → {new['site_id']})"
                                  for old, new in self.recreated])

        if pull_request:
            for title, rows in ((plural(len(self.added), "added site"), self.added),
                                (plural(len(self.removed), "removed site"), self.removed)):
                if rows:
                    lines += ["", f"<details><summary>{title}</summary>", ""]
                    lines += bullet_list([f"{row['site_url']} — {', '.join(sorted(tags_of(row))) or 'no tags'}"
                                          for row in rows], indent="")
                    lines += ["", "</details>"]
            lines += ["", "## After merging", "",
                      "Tags apply at the next daily refresh. To apply them sooner, run "
                      f"**Actions → Refresh Siteimprove data** on `{BASE_BRANCH}`. "
                      f"`{CHECKED_RELATIVE}` records the date of this export, and the site tags reminder counts from it."]
        return "\n".join(lines) + "\n"


def summarize(old_rows: list[Row], new_rows: list[Row]) -> Summary:
    old = {row["site_id"].strip(): row for row in old_rows}
    new = {row["site_id"].strip(): row for row in new_rows}
    added = [row for key, row in new.items() if key not in old]
    removed = [row for key, row in old.items() if key not in new]
    kept = [(old[key], row) for key, row in new.items() if key in old]
    removed_by_url = {comparable_url(row["site_url"]): row for row in removed}
    before_counts = Counter(tag for row in old_rows for tag in tags_of(row))
    after_counts = Counter(tag for row in new_rows for tag in tags_of(row))
    changed_tags = [(tag, before_counts[tag], after_counts[tag])
                    for tag in set(before_counts) | set(after_counts) if before_counts[tag] != after_counts[tag]]
    return Summary(
        before=len(old_rows),
        after=len(new_rows),
        added=added,
        removed=removed,
        retagged=[(a, b) for a, b in kept if tags_of(a) != tags_of(b)],
        moved=[(a, b) for a, b in kept if a["site_url"] != b["site_url"]],
        recreated=[(removed_by_url[comparable_url(row["site_url"])], row) for row in added
                   if comparable_url(row["site_url"]) in removed_by_url],
        untagged=[row for key, row in new.items() if not tags_of(row) and (key not in old or tags_of(old[key]))],
        untagged_total=sum(1 for row in new_rows if not tags_of(row)),
        pages_changed=sum(1 for a, b in kept
                          if a.get("pages_crawled_in_last_scan") != b.get("pages_crawled_in_last_scan")),
        tag_counts=sorted(changed_tags, key=lambda item: (-abs(item[2] - item[1]), item[0])),
    )


def check_size(summary: Summary) -> None:
    """Refuse exports that would quietly drop a large part of the portfolio."""
    problems = []
    if summary.before and len(summary.removed) > summary.before * MAX_REMOVED_SHARE:
        problems.append(
            f"{len(summary.removed):,} of the {summary.before:,} sites in the current file are missing from "
            "this export. If a search or filter was active in Siteimprove, clear it and export again.")
    if summary.untagged_total > summary.after * MAX_UNTAGGED_SHARE:
        problems.append(f"{summary.untagged_total:,} of the {summary.after:,} sites have no tags, "
                        "so the export may be missing its tag data.")
    if problems:
        raise ExportError(" ".join(problems) + " Re-run with --force if this is expected.")


# --------------------------------------------------------------------------
# Writing the result
# --------------------------------------------------------------------------

def git(*args: str, cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["git", *args], cwd=cwd or ROOT, check=check, capture_output=True)
    except FileNotFoundError:
        raise ExportError("git is not installed.") from None


def gh(*args: str) -> str:
    try:
        return subprocess.run(["gh", *args], cwd=ROOT, check=True, text=True, capture_output=True).stdout.strip()
    except FileNotFoundError:
        raise ExportError("--pr needs the GitHub CLI: https://cli.github.com") from None


def write_local(relative: str, content: bytes) -> Path:
    target = ROOT / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=target.parent, prefix=".site-tags-")
    with os.fdopen(handle, "wb") as stream:
        stream.write(content)
    os.replace(temporary, target)
    return target


def read_local(relative: str) -> bytes | None:
    target = ROOT / relative
    return target.read_bytes() if target.exists() else None


def checked_record(day: date) -> bytes:
    """The content of CHECKED_RELATIVE for an export made on `day`."""
    return (json.dumps({"export_date": day.isoformat()}, indent=2) + "\n").encode()


def recorded_date(record: bytes | None) -> date | None:
    """The export date in a CHECKED_RELATIVE file, or None when there is none to read."""
    try:
        return date.fromisoformat(json.loads(record)["export_date"])
    except (TypeError, ValueError, KeyError):
        return None


def latest_base() -> tuple[str, bytes | None, bytes | None]:
    """Fetch main and return (its commit, the CSV it holds, its record of the last check)."""
    git("fetch", "--quiet", "origin", BASE_BRANCH)
    commit = git("rev-parse", "FETCH_HEAD").stdout.decode().strip()

    def shown(relative: str) -> bytes | None:
        found = git("show", f"{commit}:{relative}", check=False)
        return found.stdout if found.returncode == 0 else None

    return commit, shown(CSV_RELATIVE), shown(CHECKED_RELATIVE)


def unused_branch(name: str) -> str:
    for candidate in (name, *(f"{name}-{number}" for number in range(2, 10))):
        found = git("ls-remote", "--exit-code", "--heads", "origin", f"refs/heads/{candidate}", check=False)
        if found.returncode == 2:  # no such branch
            return candidate
        if found.returncode != 0:
            raise subprocess.CalledProcessError(found.returncode, found.args, found.stdout, found.stderr)
    raise ExportError(f"Branches {name} to {name}-9 already exist on GitHub. Delete the stale ones first.")


def open_pull_request(files: dict[str, bytes], base: str, title: str, commit_body: str, body: str, day: date) -> str:
    """Commit the files (path in the repository -> content) on a new branch
    from `base` and open a pull request.

    Works in a temporary worktree, like publish_progress.py, so the local
    checkout (its branch and any uncommitted work) is left alone.
    """
    open_requests = json.loads(gh("pr", "list", "--state", "open", "--base", BASE_BRANCH, "--limit", "100",
                                  "--json", "url,headRefName"))
    for request in open_requests:
        if request["headRefName"].startswith(BRANCH_PREFIX):
            raise ExportError(f"A site tags update is already open: {request['url']}\n"
                              "Merge or close it, then run this again.")
    branch = unused_branch(f"{BRANCH_PREFIX}{day.isoformat()}")
    with tempfile.TemporaryDirectory(prefix="site-tags-update-") as temporary:
        checkout = Path(temporary) / "checkout"
        git("worktree", "add", "--quiet", "--detach", str(checkout), base)
        try:
            for relative, content in files.items():
                target = checkout / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
                git("add", relative, cwd=checkout)
            git("commit", "--quiet", "-m", f"{title}\n\n{commit_body}", cwd=checkout)
            git("push", "--quiet", "origin", f"HEAD:refs/heads/{branch}", cwd=checkout)
        finally:
            git("worktree", "remove", "--force", str(checkout))
        body_file = Path(temporary) / "body.md"
        body_file.write_text(body, encoding="utf-8")
        created = gh("pr", "create", "--base", BASE_BRANCH, "--head", branch, "--title", title,
                     "--body-file", str(body_file))
    return created.splitlines()[-1] if created else branch


def warn_about_local_changes() -> None:
    """After a pull request: local edits to the files it changes would block pulling it once merged."""
    status = git("status", "--porcelain", "--", CSV_RELATIVE, CHECKED_RELATIVE).stdout.decode()
    for line in status.splitlines():
        path = line[3:]
        undo = f"run `git checkout -- {path}`" if not line.startswith("??") else f"delete {path}"
        print(f"Your local {path} has uncommitted changes: {undo} before you pull the merged update.")


CONFIRM_BODY = """\
## Summary

The {label} per-site export from Siteimprove matches `{csv}` exactly, so the tags on the dashboard are current. \
This pull request changes only `{record}`, which records the date of the export that was checked.

## After merging

Nothing changes on the dashboard. The site tags reminder counts from this check, so an open reminder closes.
"""


def record_check(arguments: argparse.Namespace, base: str, compared_with: str, exported: date, label: str,
                 record: bytes, current_record: bytes | None) -> None:
    """The export matches the committed CSV exactly. The tags are current; what
    is left is to record the check, which is what the site tags reminder counts from."""
    recorded = recorded_date(current_record)
    if recorded is not None and recorded >= exported:
        print(f"Nothing to do: {compared_with} already holds this export, and its check is recorded.")
    elif arguments.pr:
        title = f"Confirm site tags data from {label} Siteimprove export"
        url = open_pull_request(
            {CHECKED_RELATIVE: record}, base, title,
            f"The export matches {CSV_RELATIVE} exactly. This records the check, which the site tags reminder counts from.",
            CONFIRM_BODY.format(label=label, csv=CSV_RELATIVE, record=CHECKED_RELATIVE), exported)
        print(f"{compared_with} already holds this export, so the tags are current.")
        print(f"Pull request opened: {url}")
        print("It only records the check. After it merges, the site tags reminder counts from it.")
        warn_about_local_changes()
    elif arguments.write:
        print(f"{compared_with} already holds this export, so the tags are current. "
              f"Wrote {write_local(CHECKED_RELATIVE, record)}, which records the check. Nothing is committed: commit it.")
    else:
        print(f"{compared_with} already holds this export, so the tags are current. Nothing was written. "
              "Run again with --pr to record the check, which the site tags reminder counts from.")


def run(arguments: argparse.Namespace) -> int:
    export = arguments.export.expanduser()
    if not export.is_file():
        raise ExportError(f"{export} is not a file.")
    cleaned, rows, withheld = prepare(export.read_bytes())
    names_note = (f"\nNote: {export} still lists user names. Delete it once the update is in."
                  if any(normalize(name) == USERS_COLUMN for name in withheld) else "")

    exported = date.fromtimestamp(export.stat().st_mtime)
    label = f"{exported:%b} {exported.day}"
    record = checked_record(exported)
    if arguments.pr:
        base, current, current_record = latest_base()
        compared_with = f"`{BASE_BRANCH}` on GitHub"
    else:
        base, current, current_record = "", read_local(CSV_RELATIVE), read_local(CHECKED_RELATIVE)
        compared_with = f"your local `{CSV_RELATIVE}`"
    if current == cleaned:
        record_check(arguments, base, compared_with, exported, label, record, current_record)
        if names_note:
            print(names_note)
        return 0

    try:
        current_rows = load_rows(current) if current else []
    except ExportError as error:
        raise ExportError(f"The current {CSV_RELATIVE} could not be read. {error}") from None
    summary = summarize(current_rows, rows)
    print(summary.markdown(label, withheld))
    print(f"(Compared with {compared_with}.)\n")
    if not arguments.force:
        check_size(summary)

    if arguments.pr:
        title = f"Update site tags data from {label} Siteimprove export"
        commit_body = summary.counts_line()
        if any(normalize(name) == USERS_COLUMN for name in withheld):
            commit_body += ('\n"Users with access" holds the placeholder text instead of user names,\n'
                            "since this repository is public.")
        url = open_pull_request({CSV_RELATIVE: cleaned, CHECKED_RELATIVE: record}, base, title, commit_body,
                                summary.markdown(label, withheld, pull_request=True), exported)
        print(f"Pull request opened: {url}")
        print("After it merges, the tags apply at the next daily refresh.")
        warn_about_local_changes()
    elif arguments.write:
        print(f"Wrote {write_local(CSV_RELATIVE, cleaned)} and {write_local(CHECKED_RELATIVE, record)}. "
              "Nothing is committed: commit both files.")
    else:
        print("Preview only: nothing was written. Run again with --pr to open a pull request, "
              "or --write to replace the local file.")
    if names_note:
        print(names_note)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check a Siteimprove site export, strip private data, and update data/site-tags.csv.")
    parser.add_argument("export", type=Path, help="the CSV downloaded from Siteimprove (Settings → Sites → Export)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--pr", action="store_true",
                      help=f"commit on a new branch from the latest {BASE_BRANCH} and open a pull request")
    mode.add_argument("--write", action="store_true", help="replace the local data/site-tags.csv, commit nothing")
    parser.add_argument("--force", action="store_true",
                        help="accept an export that drops many sites or leaves many untagged")
    arguments = parser.parse_args(argv)
    try:
        return run(arguments)
    except ExportError as error:
        print(f"Stopped: {error}", file=sys.stderr)
    except subprocess.CalledProcessError as error:
        detail = error.stderr.decode(errors="replace") if isinstance(error.stderr, bytes) else (error.stderr or "")
        print(f"Stopped: `{' '.join(map(str, error.cmd[:3]))}` failed.\n{detail.strip()}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
