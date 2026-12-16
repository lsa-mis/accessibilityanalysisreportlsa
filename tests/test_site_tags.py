"""Checks for the site-tags import (update_site_tags.py) and the stale-file reminder."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
import check_site_tags_age as reminder
import fetch_siteimprove as fetch
import update_site_tags as tags
from asana_sync import tag_overlay

HEADER = ["Site ID", "Site name", "Site URL", "Has Content site", "Has Analytics site", "Number of tags", "Tags",
          "Number of users with access", "Users with access", "Pages crawled in last scan",
          "Pages stored in content site", "Page visits last month", "Site creation date"]
NAMES = "Ada Lovelace, Grace Hopper"


def quoted(value):
    return '"' + str(value).replace('"', '""') + '"'


def site(site_id, url, site_tags=("LSA", "WP"), name=None, pages=5):
    return {"id": site_id, "url": url, "tags": list(site_tags), "name": name or f"Site {site_id}", "pages": pages}


def export(sites, users=NAMES, extra=()):
    """Bytes shaped like Siteimprove's export: UTF-16 LE with a BOM, tab
    separated, text cells quoted, LF line ends, no final newline."""
    lines = ["\t".join(quoted(label) for label in [*HEADER, *(label for label, _ in extra)])]
    for item in sites:
        cells = [str(item["id"]), quoted(item["name"]), quoted(item["url"]), '"Y"', '"N"',
                 quoted(len(item["tags"])), quoted(", ".join(item["tags"])), '"2"', quoted(users),
                 str(item["pages"]), str(item["pages"]), "", '"2026-01-01T00:00:00+00:00"']
        lines.append("\t".join(cells + [quoted(value) for _, value in extra]))
    return b"\xff\xfe" + "\n".join(lines).encode("utf-16-le")


def published(sites):
    """What the repository should hold for these sites: the export with the names withheld."""
    return export(sites, users=tags.USERS_PLACEHOLDER)


def rows(sites):
    return tags.load_rows(published(sites))


class PrepareTests(unittest.TestCase):
    def test_names_are_withheld_and_nothing_else_changes(self):
        sites = [site(1, "https://example.umich.edu/a/"),
                 site(2, "https://example.umich.edu/b/", ["LSA", "AEM", "Humanities"])]
        cleaned, parsed, withheld = tags.prepare(export(sites))
        self.assertEqual(cleaned, published(sites))  # byte for byte: only the user cells differ
        self.assertEqual(withheld, ["Users with access"])
        self.assertNotIn("Lovelace".encode("utf-16-le"), cleaned)
        self.assertEqual([row["site_id"] for row in parsed], ["1", "2"])
        self.assertEqual(parsed[1]["tags"], "LSA, AEM, Humanities")

    def test_awkward_cells_survive_byte_for_byte(self):
        awkward = 'Lab "Alpha"\tBeta\nGamma, Delta'
        text = export([site(1, "https://example.umich.edu/a/", name=awkward),
                       site(2, "https://example.umich.edu/b/")])[2:].decode("utf-16-le")
        for variant in (text, text + "\n", text.replace("\n", "\r\n") + "\r\n"):
            with self.subTest(variant=variant[-12:]):
                raw = b"\xff\xfe" + variant.encode("utf-16-le")
                self.assertEqual(tags.parse(raw).encode(), raw)
                cleaned, parsed, _ = tags.prepare(raw)
                expected = variant.replace(quoted(NAMES), quoted(tags.USERS_PLACEHOLDER))
                self.assertEqual(cleaned, b"\xff\xfe" + expected.encode("utf-16-le"))
                self.assertEqual(len(parsed), 2)
                self.assertEqual(parsed[0]["site_name"].replace("\r\n", "\n"), awkward)

    def test_unknown_columns_are_blanked(self):
        raw = export([site(1, "https://example.umich.edu/a/")], extra=[("Site owner email", "ada@example.invalid")])
        cleaned, parsed, withheld = tags.prepare(raw)
        self.assertEqual(withheld, ["Users with access", "Site owner email"])
        self.assertEqual(parsed[0]["site_owner_email"], "")
        self.assertNotIn("ada@example.invalid".encode("utf-16-le"), cleaned)
        self.assertIn('"Site owner email"', tags.summarize([], parsed).markdown("Dec 1", withheld))

    def test_utf8_comma_exports_are_handled(self):
        sites = [site(1, "https://example.umich.edu/a/", ["LSA", "AEM"])]
        raw = export(sites)[2:].decode("utf-16-le").replace("\t", ",").encode("utf-8")
        cleaned, parsed, _ = tags.prepare(raw)
        self.assertEqual(cleaned, published(sites)[2:].decode("utf-16-le").replace("\t", ",").encode("utf-8"))
        self.assertEqual(parsed[0]["tags"], "LSA, AEM")

    def test_wrong_or_damaged_exports_are_refused(self):
        tag_summary = b"\xff\xfe" + '"Tag name"\t"Sites"\t"Users"\t"Pages"\n"LSA"\t"10"\t"5"\t"99"'.encode("utf-16-le")
        one = [site(1, "https://example.umich.edu/a/")]
        cases = (
            (tag_summary, "not the per-site export"),
            (export(one + [site(1, "https://example.umich.edu/b/")]), "Site ID 1 is on rows 2 and 3"),
            (export(one) + '\n2\t"Short row"'.encode("utf-16-le"), "Row 3 has 2 columns"),
            (export([site("abc", "https://example.umich.edu/a/")]), "is not a number"),
            (export(one) + '\n3\t"Never closed'.encode("utf-16-le"), "never closed"),
            (export([]), "lists no sites"),
            (b"\xff\xfe\x00", "not readable text"),
        )
        for raw, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(tags.ExportError, message):
                tags.prepare(raw)

    def test_fetch_and_asana_loaders_read_the_result(self):
        sites = [site(11, "https://example.umich.edu/a/", ["LSA", "AEM"], pages=7),
                 site(12, "https://example.umich.edu/b/", [], pages=0)]
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "site-tags.csv"
            path.write_bytes(tags.prepare(export(sites))[0])
            with redirect_stderr(io.StringIO()):
                by_id, by_url, _ = fetch.load_site_tag_csv(path)
                overlay_by_id = tag_overlay.load_csv_tags(path.as_uri())[0]
            inventory = fetch.load_inventory_rows(path)
        self.assertEqual(by_id, {11: ["LSA", "AEM"], 12: []}, "a site without tags is still a site the file knows")
        self.assertEqual(by_url, {"https://example.umich.edu/a": ["LSA", "AEM"], "https://example.umich.edu/b": []})
        # The Asana overlay reads the tagged rows only.
        self.assertEqual(overlay_by_id, {11: ["LSA", "AEM"]})
        self.assertEqual([(row["site_id"], row["pages"], row["tags"]) for row in inventory],
                         [(11, 7, ["LSA", "AEM"]), (12, 0, [])])

    def test_the_exports_page_count_is_a_count_or_unknown(self):
        sites = [site(13, "https://example.umich.edu/c/", pages='"1,234"'), site(14, "https://example.umich.edu/d/", pages="-3"),
                 site(15, "https://example.umich.edu/e/", pages="2.5"), site(16, "https://example.umich.edu/f/", pages="")]
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "site-tags.csv"
            path.write_bytes(published(sites))
            inventory = fetch.load_inventory_rows(path)
        self.assertEqual([row["pages"] for row in inventory], [1234, None, None, None])

    def lookups(self, sites):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "site-tags.csv"
            path.write_bytes(published(sites))
            log = io.StringIO()
            with redirect_stderr(log):
                return fetch.load_site_tag_csv(path), log.getvalue()

    def test_an_untagged_site_does_not_borrow_a_namesakes_tags(self):
        # Two sites with one name; only the first has tags, and one of them
        # ("Development" here) is a tag the pages hide sites by.
        lookups, _ = self.lookups([site(21, "https://example.umich.edu/one/", ["LSA", "Development"], name="Field Station"),
                                   site(22, "https://example.umich.edu/two/", [], name="Field Station"),
                                   site(23, "https://example.umich.edu/three/", ["LSA", "WP"], name="Seed Library")])

        def found(site_id, url, name):
            return fetch.lookup_csv_tags({"id": site_id, "url": url, "site_name": name}, *lookups)
        self.assertEqual(found(22, "https://example.umich.edu/two/", "Field Station"), [], "its own row says: no tags")
        self.assertEqual(found(21, "https://example.umich.edu/one/", "Field Station"), ["LSA", "Development"])
        # Not in the file by ID: the address still finds the right row, tagged or not.
        self.assertEqual(found(92, "https://example.umich.edu/two/", "Field Station"), [])
        self.assertEqual(found(91, "https://example.umich.edu/one", "Field Station"), ["LSA", "Development"])
        # Not in the file by ID or address: a name two rows share does not say which site is meant.
        self.assertEqual(found(93, "https://example.umich.edu/new/", "Field Station"), [])
        self.assertEqual(found(94, "https://example.umich.edu/new/", "seed library"), ["LSA", "WP"], "a name one row has still matches")
        self.assertEqual(found(95, "https://example.umich.edu/new/", "Arboretum"), [])

    def test_rows_that_disagree_about_an_address_or_a_name_are_not_used(self):
        same_tags = [site(31, "https://example.umich.edu/a/", ["LSA", "WP"], name="Twin"),
                     site(32, "https://example.umich.edu/b/", ["WP", "LSA"], name="Twin")]
        (_, by_url, by_name), log = self.lookups(same_tags)
        self.assertEqual(by_name, {"twin": ["LSA", "WP"]}, "rows that agree are no problem")
        self.assertNotIn("not used", log)
        different = [site(41, "https://example.umich.edu/a/", ["LSA", "WP"], name="One"),
                     site(42, "https://example.umich.edu/a/", ["LSA", "AEM"], name="Two"),
                     site(43, "https://example.umich.edu/c/", [], name="Two")]
        (by_id, by_url, by_name), log = self.lookups(different)
        self.assertEqual(by_id, {41: ["LSA", "WP"], 42: ["LSA", "AEM"], 43: []}, "an ID is never shared")
        self.assertEqual(by_url, {"https://example.umich.edu/c": []})
        self.assertEqual(by_name, {"one": ["LSA", "WP"]})
        self.assertIn("3 rows, 2 with tags; matched 3 by id, 1 by url, 1 by name "
                      "(2 URL(s) or name(s) shared by rows with different tags are not used)", log)


class SummaryTests(unittest.TestCase):
    OLD = [site(1, "https://example.umich.edu/kept/", ["LSA", "WP", "WP-Sites"]),
           site(2, "https://example.umich.edu/german/", ["LSA", "AEM"]),
           site(3, "https://example.umich.edu/gone/"),
           site(4, "https://example.umich.edu/rebuilt/")]
    NEW = [site(1, "https://example.umich.edu/kept/", ["LSA", "RSE"], pages=9),
           site(2, "https://example.umich.edu/germanic/", ["LSA", "AEM"]),
           site(5, "https://EXAMPLE.umich.edu/rebuilt", ["LSA", "WP"]),
           site(6, "https://example.umich.edu/new/", [])]

    def test_changes_are_classified(self):
        summary = tags.summarize(rows(self.OLD), rows(self.NEW))
        self.assertEqual((summary.before, summary.after), (4, 4))
        self.assertEqual([row["site_id"] for row in summary.added], ["5", "6"])
        self.assertEqual([row["site_id"] for row in summary.removed], ["3", "4"])
        self.assertEqual([old["site_id"] for old, _ in summary.retagged], ["1"])
        self.assertEqual([(old["site_url"], new["site_url"]) for old, new in summary.moved],
                         [("https://example.umich.edu/german/", "https://example.umich.edu/germanic/")])
        self.assertEqual([(old["site_id"], new["site_id"]) for old, new in summary.recreated], [("4", "5")])
        self.assertEqual([row["site_id"] for row in summary.untagged], ["6"])
        self.assertEqual((summary.untagged_total, summary.pages_changed), (1, 1))
        self.assertEqual(summary.tag_counts, [("WP", 3, 1), ("LSA", 4, 3), ("RSE", 0, 1), ("WP-Sites", 1, 0)])
        self.assertEqual(summary.counts_line(), "4 sites (previously 4): 2 added, 2 removed, 1 retagged.")

    def test_description_tells_reviewers_what_changed(self):
        body = tags.summarize(rows(self.OLD), rows(self.NEW)).markdown("Dec 1", ["Users with access"],
                                                                      pull_request=True)
        for expected in ("the Dec 1 per-site export",
                         "**Sites:** 4 (previously 4). 2 added, 2 removed.",
                         "1 existing site (1 × +RSE −WP −WP-Sites)",
                         "WP 3 → 1, LSA 4 → 3",
                         "`https://example.umich.edu/german/` → `https://example.umich.edu/germanic/`",
                         "placeholder text instead of user names",
                         "**1 new or changed site has no tags in Siteimprove.**",
                         "`https://EXAMPLE.umich.edu/rebuilt` (4 → 5)",
                         "<details><summary>2 added sites</summary>",
                         "https://example.umich.edu/gone/ — LSA, WP",
                         "## After merging"):
            self.assertIn(expected, body)
        preview = tags.summarize(rows(self.OLD), rows(self.NEW)).markdown("Dec 1", ["Users with access"])
        self.assertNotIn("<details>", preview)
        self.assertNotIn("After merging", preview)

    def test_filtered_or_untagged_exports_are_refused(self):
        ten = [site(number, f"https://example.umich.edu/{number}/") for number in range(1, 11)]
        tags.check_size(tags.summarize(rows(ten), rows(ten[:8])))  # losing a fifth is allowed
        with self.assertRaisesRegex(tags.ExportError, "3 of the 10 sites"):
            tags.check_size(tags.summarize(rows(ten), rows(ten[:7])))
        bare = [site(number, f"https://example.umich.edu/{number}/", []) for number in range(1, 4)]
        with self.assertRaisesRegex(tags.ExportError, "3 of the 3 sites have no tags"):
            tags.check_size(tags.summarize([], rows(bare)))


class CommandTests(unittest.TestCase):
    OLD = [site(1, "https://example.umich.edu/a/"), site(2, "https://example.umich.edu/b/")]
    NEW = [site(1, "https://example.umich.edu/a/"), site(2, "https://example.umich.edu/b/", ["LSA", "RSE"]),
           site(3, "https://example.umich.edu/c/")]
    BRANCH = "update-site-tags-2026-12-01"

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.origin, self.repo, self.download = root / "origin.git", root / "repo", root / "sites.csv"
        self.git("init", "--quiet", "--bare", "--initial-branch=main", str(self.origin), cwd=root)
        self.git("init", "--quiet", "--initial-branch=main", str(self.repo), cwd=root)
        for setting in (("user.name", "Fixture"), ("user.email", "fixture@example.invalid"),
                        ("commit.gpgsign", "false")):
            self.git("config", *setting)
        self.git("remote", "add", "origin", str(self.origin))
        self.csv = self.repo / tags.CSV_RELATIVE
        self.csv.parent.mkdir()
        self.csv.write_bytes(published(self.OLD))
        self.git("add", ".")
        self.git("commit", "--quiet", "-m", "fixture")
        self.git("push", "--quiet", "origin", "main")
        self.main_commit = self.git("rev-parse", "HEAD")
        self.download.write_bytes(export(self.NEW))
        downloaded = datetime(2026, 12, 1, 12).timestamp()
        os.utime(self.download, (downloaded, downloaded))
        self.open_requests, self.created = [], []

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.repo, check=True, capture_output=True,
                              text=True).stdout.strip()

    def fake_gh(self, *args):
        if args[:2] == ("pr", "list"):
            return json.dumps(self.open_requests)
        if args[:2] == ("pr", "create"):
            options = dict(zip(args[2::2], args[3::2]))
            options["body"] = Path(options["--body-file"]).read_text(encoding="utf-8")
            self.created.append(options)
            return "https://example.invalid/pull/7"
        raise AssertionError(f"unexpected gh call: {args}")

    def run_command(self, *arguments):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(tags, "ROOT", self.repo), patch.object(tags, "gh", self.fake_gh), \
                redirect_stdout(out), redirect_stderr(err):
            code = tags.main([str(self.download), *arguments])
        return code, out.getvalue(), err.getvalue()

    def remote_branches(self):
        return sorted(line.split("refs/heads/")[1] for line in self.git("ls-remote", "--heads", "origin").splitlines())

    def test_preview_changes_nothing(self):
        code, out, _ = self.run_command()
        self.assertEqual(code, 0)
        self.assertIn("**Sites:** 3 (previously 2). 1 added, 0 removed.", out)
        self.assertIn("Preview only", out)
        self.assertIn("still lists user names", out)
        self.assertNotIn("Lovelace", out)
        self.assertEqual(self.csv.read_bytes(), published(self.OLD))
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(self.remote_branches(), ["main"])

    def test_write_replaces_only_the_local_files(self):
        code, out, _ = self.run_command("--write")
        self.assertEqual(code, 0)
        self.assertIn("Nothing is committed", out)
        self.assertEqual(self.csv.read_bytes(), published(self.NEW))
        self.assertEqual(sorted(path.name for path in self.csv.parent.iterdir()), ["site-tags-checked.json", "site-tags.csv"])
        self.assertEqual(json.loads((self.repo / tags.CHECKED_RELATIVE).read_text()), {"export_date": "2026-12-01"})
        self.assertEqual(self.git("status", "--porcelain"), "M data/site-tags.csv\n?? data/site-tags-checked.json")
        self.assertEqual(self.git("rev-parse", "HEAD"), self.main_commit)
        code, out, _ = self.run_command("--write")
        self.assertEqual(code, 0)
        self.assertIn("Nothing to do", out)

    def test_pull_request_is_one_commit_changing_only_the_tag_files(self):
        code, out, err = self.run_command("--pr")
        self.assertEqual(code, 0, err)
        self.assertIn("Pull request opened: https://example.invalid/pull/7", out)
        request = self.created[0]
        self.assertEqual((request["--base"], request["--head"]), ("main", self.BRANCH))
        self.assertEqual(request["--title"], "Update site tags data from Dec 1 Siteimprove export")
        self.assertIn("**Sites:** 3 (previously 2). 1 added, 0 removed.", request["body"])
        self.assertIn("## After merging", request["body"])

        def origin(*args):
            return self.git(*args, cwd=self.origin)
        self.assertEqual(self.remote_branches(), ["main", self.BRANCH])
        self.assertEqual(origin("rev-parse", "main"), self.main_commit)
        self.assertEqual(origin("rev-parse", f"{self.BRANCH}^"), self.main_commit)
        self.assertEqual(origin("diff", "--name-only", "main", self.BRANCH).splitlines(),
                         [tags.CHECKED_RELATIVE, tags.CSV_RELATIVE])
        committed = subprocess.check_output(["git", "show", f"{self.BRANCH}:{tags.CSV_RELATIVE}"], cwd=self.origin)
        self.assertEqual(committed, published(self.NEW))
        record = subprocess.check_output(["git", "show", f"{self.BRANCH}:{tags.CHECKED_RELATIVE}"], cwd=self.origin)
        self.assertEqual(json.loads(record), {"export_date": "2026-12-01"}, "the day the export was downloaded")
        message = origin("log", "-1", "--format=%B", self.BRANCH)
        self.assertIn("3 sites (previously 2): 1 added, 0 removed, 1 retagged.", message)
        self.assertIn("placeholder text instead of user names", message)
        self.assertNotIn("Lovelace", message + request["body"] + out)

        # The checkout the command ran from is exactly as it was.
        self.assertEqual(self.csv.read_bytes(), published(self.OLD))
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD"), "main")
        self.assertEqual(self.git("branch", "--format=%(refname:short)"), "main")
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)

    def test_an_export_that_changed_nothing_still_records_the_check(self):
        self.download.write_bytes(export(self.OLD))
        downloaded = datetime(2026, 12, 1, 12).timestamp()
        os.utime(self.download, (downloaded, downloaded))
        # A preview says so and writes nothing.
        code, out, _ = self.run_command()
        self.assertEqual(code, 0)
        self.assertIn("already holds this export, so the tags are current. Nothing was written.", out)
        self.assertEqual(self.git("status", "--porcelain"), "")
        # --pr opens a pull request that changes only the record, which the reminder counts from.
        code, out, err = self.run_command("--pr")
        self.assertEqual(code, 0, err)
        self.assertIn("Pull request opened: https://example.invalid/pull/7", out)
        request = self.created[0]
        self.assertEqual(request["--title"], "Confirm site tags data from Dec 1 Siteimprove export")
        self.assertIn("matches `data/site-tags.csv` exactly", request["body"])
        self.assertEqual(self.git("diff", "--name-only", "main", self.BRANCH, cwd=self.origin), tags.CHECKED_RELATIVE)
        self.assertEqual(self.git("status", "--porcelain"), "", "the local checkout is left alone")
        # Once that is merged, the same export has nothing left to do.
        self.git("update-ref", "refs/heads/main", f"refs/heads/{self.BRANCH}", cwd=self.origin)
        code, out, _ = self.run_command("--pr")
        self.assertEqual(code, 0)
        self.assertIn("Nothing to do", out)
        self.assertEqual(len(self.created), 1)
        # An older download than the one recorded is no news either.
        older = datetime(2026, 11, 20, 12).timestamp()
        os.utime(self.download, (older, older))
        code, out, _ = self.run_command("--pr")
        self.assertIn("Nothing to do", out)
        self.assertEqual(len(self.created), 1)

    def test_pull_request_is_built_from_main_not_local_edits(self):
        self.csv.write_bytes(published(self.NEW))  # say, left over from --write
        code, out, err = self.run_command("--pr")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.created), 1)
        self.assertIn("uncommitted changes", out)
        self.assertEqual(self.git("status", "--porcelain"), "M data/site-tags.csv")

    def test_second_request_is_refused_while_one_is_open(self):
        self.open_requests = [{"url": "https://example.invalid/pull/7", "headRefName": "update-site-tags-2026-11-01"},
                              {"url": "https://example.invalid/pull/8", "headRefName": "some-feature"}]
        code, _, err = self.run_command("--pr")
        self.assertEqual(code, 1)
        self.assertIn("already open: https://example.invalid/pull/7", err)
        self.assertEqual(self.created, [])
        self.assertEqual(self.remote_branches(), ["main"])

    def test_branch_name_left_from_an_earlier_run_is_not_reused(self):
        self.git("push", "--quiet", "origin", f"main:refs/heads/{self.BRANCH}")
        code, _, err = self.run_command("--pr")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.created[0]["--head"], f"{self.BRANCH}-2")
        self.assertEqual(self.git("rev-parse", f"{self.BRANCH}", cwd=self.origin), self.main_commit)

    def test_filtered_export_is_refused_unless_forced(self):
        self.download.write_bytes(export(self.OLD[:1]))
        code, _, err = self.run_command("--pr")
        self.assertEqual(code, 1)
        self.assertIn("1 of the 2 sites in the current file are missing", err)
        self.assertEqual(self.created, [])
        self.assertEqual(self.remote_branches(), ["main"])
        code, _, err = self.run_command("--pr", "--force")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.created), 1)

    def test_damaged_export_stops_with_a_plain_message(self):
        self.download.write_bytes(b"\xff\xfe" + '"Tag name"\t"Sites"\n"LSA"\t"10"'.encode("utf-16-le"))
        code, out, err = self.run_command("--write")
        self.assertEqual(code, 1)
        self.assertIn("Stopped: This is not the per-site export", err)
        self.assertEqual(self.csv.read_bytes(), published(self.OLD))


class ReminderTests(unittest.TestCase):
    NOW = datetime(2026, 12, 1, 17, tzinfo=timezone.utc)
    STALE, FRESH = "2026-10-23T16:29:26Z", "2026-12-01T14:32:29Z"
    REMINDER = {"number": 7, "title": "Refresh site-tags.csv (last updated 2026-10-23)"}

    def check(self, updated, issues, dry_run=False, assignees=(), checked="null"):
        """`updated`: the last commit to the CSV; `checked`: to the record of the last check."""
        calls = []

        def fake_gh(*args):
            calls.append(args)
            if args[0] == "api":
                return checked if f"path={reminder.CHECKED_RELATIVE}&" in args[1] else updated
            return json.dumps(issues) if args[:2] == ("issue", "list") else ""

        with patch.object(reminder, "gh", fake_gh):
            message = reminder.check(30, list(assignees), dry_run, now=self.NOW)
        return message, [call for call in calls if call[:2] != ("issue", "list") and call[0] != "api"]

    def test_stale_file_opens_one_assigned_issue(self):
        message, changes = self.check(self.STALE, [{"number": 3, "title": "Unrelated"}], assignees=["octocat"])
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0][:4],
                         ("issue", "create", "--title", "Refresh site-tags.csv (last updated 2026-10-23)"))
        body = changes[0][changes[0].index("--body") + 1]
        self.assertIn("**2026-10-23**, 39 days ago", body)
        self.assertIn("python3 scripts/update_site_tags.py ~/Downloads/sites.csv --pr", body)
        self.assertEqual(changes[0][-2:], ("--assignee", "octocat"))
        self.assertIn("Opened a reminder issue", message)

    def test_open_reminder_is_not_repeated(self):
        message, changes = self.check(self.STALE, [self.REMINDER])
        self.assertEqual(changes, [])
        self.assertIn("Reminder #7 is already open", message)

    def test_refreshed_file_closes_the_reminder(self):
        message, changes = self.check(self.FRESH, [self.REMINDER])
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0][:3], ("issue", "close", "7"))
        self.assertIn("imported on 2026-12-01", changes[0][-1])
        self.assertIn("Closed reminder #7", message)

    def test_an_export_that_changed_nothing_counts_as_an_import(self):
        # The CSV is old, but a recent import found it current and recorded the check.
        message, changes = self.check(self.STALE, [self.REMINDER], checked=self.FRESH)
        self.assertEqual(changes[0][:3], ("issue", "close", "7"))
        self.assertIn("last imported 0 days ago (2026-12-01)", message)
        self.assertEqual(self.check(self.STALE, [], checked=self.FRESH)[1], [], "no new reminder either")
        # The newer of the two counts, whichever it is.
        self.assertEqual(self.check(self.FRESH, [], checked=self.STALE)[1], [])
        self.assertIn("Opened", self.check(self.STALE, [], checked="2026-10-01T09:00:00Z")[0])
        with self.assertRaisesRegex(SystemExit, "no commits"):
            self.check("null", [])

    def test_fresh_file_boundary_and_dry_run_touch_nothing(self):
        self.assertEqual(self.check(self.FRESH, []), (
            "The site export was last imported 0 days ago (2026-12-01); the limit is 30. Nothing to do.", []))
        self.assertEqual(self.check("2026-11-01T17:00:00Z", [])[1], [])  # exactly 30 days is not stale yet
        message, changes = self.check(self.STALE, [], dry_run=True)
        self.assertEqual(changes, [])
        self.assertIn("Dry run: would open a reminder issue", message)
        message, changes = self.check(self.FRESH, [self.REMINDER], dry_run=True)
        self.assertEqual(changes, [])
        self.assertIn("Dry run: would close reminder #7", message)


if __name__ == "__main__":
    unittest.main()
