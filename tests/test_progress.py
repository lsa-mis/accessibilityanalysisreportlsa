import copy
import csv
import gzip
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import encrypt_data
import fetch_siteimprove as fetch
import progress_history as history
import publish_progress as publication
import requests
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes
import base64


def observation(timestamp="2026-11-05T07:15:00+00:00"):
    return {
        "generated_at": timestamp, "in_progress": False, "collection_complete": True,
        "sites": [{
            "id": 1, "url": "https://example.umich.edu/site/", "site_name": "Example",
            "tags": ["tag:WP-Sites"], "target_percentage": 98, "pages": 10,
            "scan_status": "ok", "issues_available": True, "pdfs_available": True,
            "pdf_count": 1, "pdfs_with_issues": 1, "pdf_total_issues": 4,
            "by_level": {level: {"issues": 2, "occurrences": 10} for level in history.LEVELS},
        }],
    }


class HistoryTests(unittest.TestCase):
    def test_normalization_and_reporting_date(self):
        data = history.normalize(observation("2026-11-05T02:00:00Z"), "fixture")
        self.assertEqual(data["reporting_date"], "2026-11-04")
        self.assertEqual(data["sites"][0]["key"], "id:1")
        self.assertTrue(data["sites"][0]["issues_reliable"])

    def test_dst_local_dates(self):
        for timestamp, date in [("2026-03-08T07:00:00Z", "2026-03-08"), ("2026-11-01T07:00:00Z", "2026-11-01")]:
            self.assertEqual(history.normalize(observation(timestamp), "test")["reporting_date"], date)

    def test_missing_failed_estimated_and_legacy(self):
        for change in [
            {"target_percentage": None}, {"target_estimated": True},
            {"scan_status": "failed"}, {"errors": ["API failure"]},
        ]:
            data = observation()
            data["sites"].append({**copy.deepcopy(data["sites"][0]), "id": 2, **change})
            row = history.normalize(data, "fixture")["sites"][1]
            self.assertFalse(row["eligible"])
            self.assertTrue(row["reasons"])
        data = observation()
        del data["sites"][0]["issues_available"]
        row = history.normalize(data, "old", historical=True)["sites"][0]
        self.assertTrue(row["eligible"])
        self.assertFalse(row["issues_reliable"])

    def test_zero_is_not_missing(self):
        data = observation()
        data["sites"][0]["target_percentage"] = 0
        data["sites"][0]["by_level"]["A"]["occurrences"] = 0
        normalized = history.normalize(data, "test")
        self.assertTrue(normalized["sites"][0]["eligible"])
        self.assertTrue(normalized["sites"][0]["issues_reliable"])

    def test_reject_incomplete_duplicate_and_naive_time(self):
        for mutate in [
            lambda x: x.update(in_progress=True),
            lambda x: x.update(generated_at="2026-11-05T07:00:00"),
            lambda x: x["sites"].append(copy.deepcopy(x["sites"][0])),
        ]:
            data = observation()
            mutate(data)
            with self.assertRaises(ValueError):
                history.normalize(data, "test")

    def test_exclusions_and_unknown_identity(self):
        data = observation()
        data["sites"].append({**copy.deepcopy(data["sites"][0]), "id": 2, "tags": ["tag:Development"]})
        self.assertEqual(len(history.normalize(data, "test")["sites"]), 1)
        data["sites"][0]["id"] = None
        self.assertEqual(history.normalize(data, "test")["sites"][0]["key"], "url:example.umich.edu/site")

    def test_historical_authentication_artifacts_are_excluded(self):
        data = observation()
        for i, url in enumerate(["https://weblogin.umich.edu/SSO", "https://example.invalid/test_login", "https://user:password@example.invalid/"], 2):
            data["sites"].append({**copy.deepcopy(data["sites"][0]), "id": i, "url": url})
        self.assertEqual(len(history.normalize(data, "git:test", historical=True)["sites"]), 1)

    def test_archive_repeatable_and_multiple_observations(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            first = history.append_snapshot(observation(), directory, "fixture")
            raw = first.read_bytes()
            history.append_snapshot(observation(), directory, "fixture")
            self.assertEqual(raw, first.read_bytes())
            repeated = history.append_snapshot(observation(), directory, "another-commit")
            self.assertEqual(repeated, first)
            self.assertEqual(len(list(directory.glob("*.json.gz"))), 1)
            history.append_snapshot(observation("2026-11-05T09:00:00Z"), directory, "fixture2")
            index = json.loads((directory / "index.json").read_text())
            self.assertEqual(len(index["entries"]), 2)
            self.assertEqual(json.loads(gzip.decompress(raw))["schema_version"], 1)

    def rules(self, timestamp="2026-11-05T07:15:00+00:00", **changes):
        # One rule per level, 10 occurrences each on site 1: adds up to observation().
        rows = [{"rule_id": 50 + i, "title": f" Rule for {level} \n", "level": level, "sites": [[1, 10, 3]]}
                for i, level in enumerate(history.LEVELS)]
        return {"generated_at": timestamp, "rules": rows, **changes}

    def test_rule_counts_are_archived_per_site(self):
        data = history.normalize(observation(), "fixture", rules=self.rules())
        self.assertEqual(data["sites"][0]["rule_occurrences"], {"50": 10, "51": 10, "52": 10, "53": 10, "54": 10})
        self.assertEqual(data["rules"]["50"], {"title": "Rule for A", "level": "A"})
        without = history.normalize(observation(), "fixture")
        self.assertNotIn("rules", without)
        self.assertNotIn("rule_occurrences", without["sites"][0])

    def test_rule_counts_stay_unavailable_unless_verified(self):
        wrong_total = self.rules()
        wrong_total["rules"][0]["sites"] = [[1, 9, 3]]
        totals_only = self.rules()
        for rule in totals_only["rules"]:
            del rule["sites"]
        malformed = self.rules()
        malformed["rules"][0]["sites"] = [[1, None, 3]]
        for rules in [wrong_total, totals_only, malformed, self.rules("2026-11-05T09:00:00+00:00"), {}]:
            data = history.normalize(observation(), "fixture", rules=rules)
            self.assertNotIn("rules", data)
            self.assertNotIn("rule_occurrences", data["sites"][0])
        unverified = observation()
        del unverified["sites"][0]["issues_available"]
        self.assertNotIn("rule_occurrences", history.normalize(unverified, "fixture", rules=self.rules())["sites"][0])
        # A site with verified counts and no failing rule has an empty map, not a missing one.
        clean = observation()
        for level in clean["sites"][0]["by_level"].values():
            level.update(issues=0, occurrences=0)
        empty = self.rules()
        for rule in empty["rules"]:
            rule["sites"] = []
        self.assertEqual(history.normalize(clean, "fixture", rules=empty)["sites"][0]["rule_occurrences"], {})

    def test_rule_count_backfill_replaces_the_observation_once(self):
        def git(command, **_):
            return "commit\n" if command[1] == "log" else json.dumps(self.rules()).encode()
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            first = history.append_snapshot(observation(), directory, "fixture")
            other = history.append_snapshot(observation("2026-11-06T07:15:00+00:00"), directory, "fixture")
            original = json.loads(gzip.decompress(first.read_bytes()))
            with patch.object(history.subprocess, "check_output", side_effect=git):
                self.assertEqual(history.backfill_rule_counts(directory), 1)
                self.assertEqual(history.backfill_rule_counts(directory), 0)
            self.assertFalse(first.exists())
            self.assertTrue(other.exists(), "an observation without matching rule data is left alone")
            index = json.loads((directory / "index.json").read_text())
            self.assertEqual([entry["rule_counts"] for entry in index["entries"]], [True, False])
            enriched = json.loads(gzip.decompress((directory / Path(index["entries"][0]["path"]).name).read_bytes()))
            self.assertEqual(enriched.pop("rules")["54"]["level"], "BP")
            self.assertEqual(len(enriched["sites"][0].pop("rule_occurrences")), 5)
            self.assertEqual(enriched, original)

    def test_departments_and_ambiguity(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "mapping.csv"
            path.write_text("site_id,url,department\n1,https://www.example.umich.edu/site/,History\n")
            data = history.load_departments(path)
            self.assertEqual(data["by_url"]["example.umich.edu/site"], "History")
            for content in [
                "site_id,url,department\n1,,A\n1,,B\n",
                "site_id,url,department\n,https://example.edu/,A\n,https://www.example.edu,B\n",
                "site_id,url,department\n,,A\n",
                "site_id,url,department\n1\n",
                "site_id,url,department\n1,,A,extra\n",
            ]:
                path.write_text(content)
                with self.assertRaises(ValueError):
                    history.load_departments(path)

    def test_normalized_url_default_ports_and_credentials(self):
        self.assertEqual(history.normalized_url("https://www.example.edu:443/site/"), "example.edu/site")
        self.assertEqual(history.normalized_url("http://example.edu:8080/site/"), "example.edu:8080/site")
        with self.assertRaises(ValueError):
            history.normalized_url("https://user:password@example.edu/site")


class FetchTests(unittest.TestCase):
    def response_error(self, status):
        response = requests.Response()
        response.status_code = status
        return requests.HTTPError(response=response)

    def collection(self, temporary, **replaced):
        """Everything fetch.main() needs, patched: one site and no site export.
        Pass a name from the fetch module to replace what it returns or raises."""
        environment = {"SITEIMPROVE_EMAIL": "fixture", "SITEIMPROVE_API_KEY": "fixture",
                       "SITEIMPROVE_OUTPUT_DIR": str(temporary)}
        patches = [patch.dict(os.environ, environment), patch.object(fetch, "ping"),
                   patch.object(fetch, "paginate", return_value=[{"id": 1, "url": "https://example.edu", "pages": 10}]),
                   patch.object(fetch, "load_site_tag_csv", return_value=({}, {}, {})),
                   patch.object(fetch, "load_inventory_rows", return_value=[])]
        for name, value in replaced.items():
            if isinstance(value, BaseException):
                patches.append(patch.object(fetch, name, side_effect=value))
            else:
                patches.append(patch.object(fetch, name, return_value=value))
        return patches

    def run_collection(self, temporary, **replaced):
        """fetch.main() with collection(); returns what it printed to stderr."""
        log = io.StringIO()
        patches = self.collection(temporary, **replaced)
        try:
            for item in patches:
                item.start()
            with redirect_stderr(log):
                fetch.main()
        finally:
            for item in reversed(patches):
                item.stop()
        return log.getvalue()

    def stopped_collection(self, temporary, **replaced):
        """fetch.main() with collection(), which must stop with "Collection
        incomplete" for its one site; returns what it printed to stderr."""
        log = io.StringIO()
        patches = self.collection(temporary, **replaced)
        try:
            for item in patches:
                item.start()
            with redirect_stderr(log), self.assertRaisesRegex(RuntimeError, "Collection incomplete: 1 site"):
                fetch.main()
        finally:
            for item in reversed(patches):
                item.stop()
        return log.getvalue()

    def healthy(self, **changes):
        return {"fetch_site_target": {"site_target_percentage": 98, "accessibility_dci_target_score": 99},
                "fetch_site_issues": [], "fetch_site_detail": {}, "fetch_site_pdfs": None,
                "fetch_misspelling_counts": {}, "fetch_crawl_status": {}, **changes}

    def test_never_scanned_site_400_is_unavailable_not_a_failure(self):
        # Siteimprove answers 400 for sites it has never scanned (0 pages, no status).
        with patch.object(fetch, "get", side_effect=self.response_error(400)):
            self.assertEqual(fetch.fetch_site_target(None, 1), {"_error": "target 400"})
            self.assertEqual(fetch.fetch_crawl_status(None, 1), {})
        with patch.object(fetch, "paginate", side_effect=self.response_error(400)):
            self.assertIsNone(fetch.fetch_site_issues(None, 1), "unavailable issues must be None, never zero")
            self.assertIsNone(fetch.fetch_site_pdfs(None, 1))

    def test_auth_rate_limit_and_server_errors_still_fail(self):
        for code in (401, 429, 500, 503):
            with patch.object(fetch, "get", side_effect=self.response_error(code)):
                with self.assertRaises(requests.HTTPError):
                    fetch.fetch_site_target(None, 1)
                with self.assertRaises(requests.HTTPError):
                    fetch.fetch_crawl_status(None, 1)
            with patch.object(fetch, "paginate", side_effect=self.response_error(code)):
                with self.assertRaises(requests.HTTPError):
                    fetch.fetch_site_issues(None, 1)
                with self.assertRaises(requests.HTTPError):
                    fetch.fetch_site_pdfs(None, 1)

    def test_issue_error_is_never_zero(self):
        for code in (400, 403, 404):
            with patch.object(fetch, "paginate", side_effect=self.response_error(code)):
                self.assertIsNone(fetch.fetch_site_issues(None, 1))
        with patch.object(fetch, "paginate", side_effect=self.response_error(503)):
            with self.assertRaises(requests.HTTPError):
                fetch.fetch_site_issues(None, 1)

    def test_malformed_success_cannot_be_zero_issues(self):
        for payload in ({"error": "invalid payload"}, ["not", "an", "envelope"]):
            with patch.object(fetch, "get", return_value=payload):
                with self.assertRaisesRegex(ValueError, "expected items array"):
                    fetch.paginate(None, "/sites")
        for value in (None, -1, 1.5, True, "many", float("inf")):
            with self.assertRaisesRegex(ValueError, "occurrence count"):
                fetch.aggregate_site_issues([{"conformance": "A", "occurrences": value}])
            # Nor can a failing check affect zero pages because its page count is missing.
            with self.assertRaisesRegex(ValueError, "page count"):
                fetch.aggregate_site_issues([{"conformance": "A", "occurrences": 3, "pages": value}])
        self.assertEqual(fetch.aggregate_site_issues([{"conformance": "A", "occurrences": 3, "pages": 0}])["max_pages_affected"], 0)
        self.assertEqual([fetch.count_or_none(value) for value in (0, 7, 7.0, "7")], [0, 7, 7, 7])

    def test_other_counts_from_the_api_are_whole_numbers_or_unknown(self):
        for total, expected in ((7, 7), (0, 0), ("7", 7), (None, None), (-1, None), (1.5, None), (True, None), ("many", None)):
            with self.subTest(spelling_total=total), patch.object(fetch, "get", return_value={"total_items": total}):
                self.assertEqual(fetch.fetch_misspelling_counts(None, 1),
                                 {"misspellings": expected, "potential_misspellings": expected, "misspelling_pages": expected})
        with patch.object(fetch, "get", return_value=["not", "an", "envelope"]):
            self.assertEqual(set(fetch.fetch_misspelling_counts(None, 1).values()), {None})
        # A site's page count: unknown rather than read as 1, -1 or 2.
        for pages, expected in ((10, 10), (0, 0), (True, None), (-1, None), (2.5, None), ("lots", None), (None, None)):
            with self.subTest(pages=pages):
                row = fetch.shape_site_row({"id": 1, "pages": pages}, {}, fetch.aggregate_site_issues([]))
                self.assertEqual(row["pages"], expected)

    def test_a_malformed_issue_row_fails_its_site_and_the_log_names_it(self):
        row = {"rule_id": 9, "conformance": "aa", "occurrences": 4, "pages": None, "help": {"title": "Rule 9"}}
        with tempfile.TemporaryDirectory() as temporary:
            log = self.stopped_collection(temporary, **self.healthy(fetch_site_issues=[row]))
            self.assertFalse((Path(temporary) / "sites.json").exists(), "nothing is written")
        self.assertIn("! skipping site 1 (https://example.edu): ValueError: Malformed Siteimprove issue: "
                      "missing or invalid page count", log)

    @staticmethod
    def page(items, total_items=None, total_pages=None):
        """One page as Siteimprove sends it; a total left out is not stated."""
        stated = {"total_items": total_items, "total_pages": total_pages}
        return {"items": list(items), **{key: value for key, value in stated.items() if value is not None}}

    def read_list(self, *pages):
        """fetch.paginate("/sites") against these pages, two to a page.
        Returns what it returned and the page numbers it asked for."""
        with patch.object(fetch, "PAGE_SIZE", 2), patch.object(fetch, "get", side_effect=list(pages)) as get, \
                redirect_stderr(io.StringIO()):
            try:
                return fetch.paginate(None, "/sites"), self.asked(get)
            except ValueError as problem:
                problem.asked = self.asked(get)
                raise

    @staticmethod
    def asked(get):
        return [int(re.search(r"page_size=2&page=(\d+)$", call.args[1])[1]) for call in get.call_args_list]

    def test_a_whole_list_is_read_page_by_page(self):
        page = self.page
        self.assertEqual(self.read_list(page("ab", 5, 3), page("cd", 5, 3), page("e", 5, 3)), (list("abcde"), [1, 2, 3]))
        self.assertEqual(self.read_list(page("", 0, 0)), ([], [1]), "an empty list is a whole list")
        self.assertEqual(self.read_list(page("", 0, 1)), ([], [1]), "also when it says it has one page")
        self.assertEqual(self.read_list(page("ab", 2, 1)), (list("ab"), [1]))
        # Only one of the two totals: the other still says where the list ends.
        self.assertEqual(self.read_list(page("ab", total_pages=2), page("c", total_pages=2)), (list("abc"), [1, 2]))
        self.assertEqual(self.read_list(page("ab", total_items=3), page("c", total_items=3)), (list("abc"), [1, 2]))
        # No totals at all: only a page that is not full can be the whole list.
        self.assertEqual(self.read_list(page("a")), (["a"], [1]))
        with self.assertRaisesRegex(ValueError, "a full page without total_pages or total_items"):
            self.read_list(page("ab"))

    def test_a_list_cut_short_is_an_error_never_a_shorter_list(self):
        page = self.page
        cut_short = {
            "page 2 of 3 came back empty": [page("ab", 5, 3), page("", 5, 3)],
            "page 2 came back empty": [page("ab", total_items=5), page("", total_items=5)],
            # The last page empty: only the page count says where the list ends, and an
            # empty last page means the list lost items while it was read.
            "page 2 of 2 came back empty": [page("ab", total_pages=2), page("", total_pages=2)],
            "page 3 of 3 came back empty": [page("ab", 5, 3), page("cd", 5, 3), page("", 5, 3)],
            "4 items received, total_items is 5": [page("ab", 5, 2), page("cd", 5, 2)],
            # Items in a list that says it has no pages, whatever its item count says.
            "page 1 has items, total_pages is 0": [page("a", 1, 0)],
            "3 items received, total_items is 2": [page("ab", 2, 2), page("c", 2, 2)],
            "1 items received, total_items is 9": [page("a", 9, 1)],
            "page 1 gave total_pages 3 and total_items 5, page 2 gave 2 and 4": [page("ab", 5, 3), page("cd", 4, 2)],
            "page 1 gave total_pages 2 and total_items 3, page 2 gave None and None": [page("ab", 3, 2), page("c")],
        }
        for message, pages in cut_short.items():
            with self.subTest(message=message):
                with self.assertRaisesRegex(fetch.ListDidNotAddUp, re.escape(f"/sites did not add up: {message}")) as raised:
                    self.read_list(*pages, *pages)
                self.assertEqual(raised.exception.asked, [*range(1, len(pages) + 1)] * fetch.LIST_READS,
                                 "read again from the first page before giving up")
        with self.assertRaisesRegex(fetch.ListDidNotAddUp, re.escape("/sites did not add up: page 1 has items, total_pages is 0")):
            self.read_list(page("a", total_pages=0), page("a", total_pages=0))
        for value in (-1, 1.5, True, "several"):
            for key in ("total_items", "total_pages"):
                with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, f"{key} is ") as raised:
                    self.read_list({"items": ["a"], "total_items": 1, "total_pages": 1, key: value})
                self.assertNotIsInstance(raised.exception, fetch.ListDidNotAddUp, "a malformed page is not read again")

    def test_a_list_that_changed_while_it_was_read_is_read_again(self):
        page, log = self.page, io.StringIO()
        with patch.object(fetch, "PAGE_SIZE", 2), redirect_stderr(log), patch.object(fetch, "get", side_effect=[
                page("ab", 3, 2), page("", 3, 2),  # a crawl finished part-way through
                page("ab", 4, 2), page("cd", 4, 2)]) as get:
            result = fetch.paginate(None, "/sites"), self.asked(get)
        self.assertEqual(result, (list("abcd"), [1, 2, 1, 2]))
        self.assertIn("reading a list again: Siteimprove list /sites did not add up: page 2 of 2 came back empty",
                      log.getvalue())

    def test_a_list_that_does_not_add_up_stops_the_collection(self):
        problem = fetch.ListDidNotAddUp("Siteimprove list /sites did not add up: 100 items received, total_items is 240")
        with tempfile.TemporaryDirectory() as temporary:
            (Path(temporary) / "sites.json").write_text("last-good")
            with self.assertRaisesRegex(ValueError, "100 items received"):
                self.run_collection(temporary, paginate=problem)  # the list of sites itself
            self.assertEqual((Path(temporary) / "sites.json").read_text(), "last-good")
        # One site's issues or PDFs: not "unavailable" (None), so the site fails and the run with it.
        with patch.object(fetch, "paginate", side_effect=problem):
            for read in (fetch.fetch_site_issues, fetch.fetch_site_pdfs):
                with self.assertRaises(fetch.ListDidNotAddUp):
                    read(None, 1)
        with tempfile.TemporaryDirectory() as temporary:
            log = self.stopped_collection(temporary, **self.healthy(fetch_site_issues=problem))
            self.assertFalse((Path(temporary) / "sites.json").exists(), "nothing is written")
        self.assertIn("! skipping site 1 (https://example.edu): ListDidNotAddUp: Siteimprove list /sites did not add up: "
                      "100 items received, total_items is 240", log)

    def test_pdf_missing_counts_are_unknown_not_zero(self):
        result = fetch.summarize_pdfs([{"url": "https://example.invalid/test.pdf"}])
        self.assertEqual(result["pdf_count"], 1)
        self.assertIsNone(result["pdf_total_issues"])
        self.assertIsNone(result["pdfs_with_issues"])

    def test_pdf_unavailable_is_not_empty(self):
        with patch.object(fetch, "paginate", side_effect=self.response_error(403)):
            self.assertIsNone(fetch.fetch_site_pdfs(None, 1))

    def test_failed_collection_preserves_both_latest_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            for name in ("sites.json", "rules.json"):
                (directory / name).write_text("last-good")
            with patch.dict(os.environ, {"SITEIMPROVE_EMAIL": "fixture", "SITEIMPROVE_API_KEY": "fixture", "SITEIMPROVE_OUTPUT_DIR": temporary}), \
                 patch.object(fetch, "ping"), patch.object(fetch, "paginate", return_value=[{"id": 1, "url": "https://example.edu"}]), \
                 patch.object(fetch, "load_site_tag_csv", return_value=({}, {}, {})), patch.object(fetch, "load_inventory_rows", return_value=[]), \
                 patch.object(fetch, "fetch_site_target", side_effect=RuntimeError("fixture failure")):
                with self.assertRaisesRegex(RuntimeError, "Collection incomplete"):
                    fetch.main()
            for name in ("sites.json", "rules.json"):
                self.assertEqual((directory / name).read_text(), "last-good")

    def read_timeout(self, url):
        # requests attaches the request (not a response) to timeouts.
        return requests.exceptions.ReadTimeout("read timed out", request=requests.Request("GET", url).prepare())

    def test_timeouts_are_retried_and_name_the_slow_url(self):
        url = "https://api.example.invalid/v2/sites/1/a11y/issue_kinds/confirmed/issues?page_size=100&page=1"
        session = Mock()
        session.get.side_effect = self.read_timeout(url)
        log = io.StringIO()
        with patch.object(fetch.time, "sleep"), redirect_stderr(log):
            with self.assertRaises(requests.exceptions.ReadTimeout):
                fetch.get(session, url)
        self.assertEqual(session.get.call_count, fetch.MAX_RETRIES)
        session.get.assert_called_with(url, timeout=fetch.REQUEST_TIMEOUT)
        retries = log.getvalue().splitlines()
        self.assertEqual(len(retries), fetch.MAX_RETRIES - 1)
        self.assertEqual(retries[0], f"  retry 1 after {fetch.RETRY_BACKOFF_SECONDS}s "
                                     "(network: ReadTimeout on /v2/sites/1/a11y/issue_kinds/confirmed/issues)")

    def test_skipped_site_names_the_url_that_timed_out(self):
        url = "https://api.example.invalid/v2/sites/1/a11y/overview/site_target/overview"
        log = io.StringIO()
        with tempfile.TemporaryDirectory() as temporary:
            with patch.dict(os.environ, {"SITEIMPROVE_EMAIL": "fixture", "SITEIMPROVE_API_KEY": "fixture", "SITEIMPROVE_OUTPUT_DIR": temporary}), \
                 patch.object(fetch, "ping"), patch.object(fetch, "paginate", return_value=[{"id": 1, "url": "https://example.edu"}]), \
                 patch.object(fetch, "load_site_tag_csv", return_value=({}, {}, {})), patch.object(fetch, "load_inventory_rows", return_value=[]), \
                 patch.object(fetch, "fetch_site_target", side_effect=self.read_timeout(url)), redirect_stderr(log):
                with self.assertRaisesRegex(RuntimeError, "Collection incomplete: 1 site"):
                    fetch.main()
        self.assertIn("! skipping site 1 (https://example.edu): ReadTimeout on /v2/sites/1/a11y/overview/site_target/overview",
                      log.getvalue())

    def test_successful_collection_records_quality(self):
        with tempfile.TemporaryDirectory() as temporary:
            with patch.dict(os.environ, {"SITEIMPROVE_EMAIL": "fixture", "SITEIMPROVE_API_KEY": "fixture", "SITEIMPROVE_OUTPUT_DIR": temporary}), \
                 patch.object(fetch, "ping"), patch.object(fetch, "paginate", return_value=[{"id": 1, "url": "https://example.edu", "pages": 10}]), \
                 patch.object(fetch, "load_site_tag_csv", return_value=({}, {}, {})), patch.object(fetch, "load_inventory_rows", return_value=[]), \
                 patch.object(fetch, "fetch_site_target", return_value={"site_target_percentage": 98, "accessibility_dci_target_score": 99}), \
                 patch.object(fetch, "fetch_site_issues", return_value=[]), patch.object(fetch, "fetch_site_detail", return_value={}), \
                 patch.object(fetch, "fetch_site_pdfs", return_value=None), patch.object(fetch, "fetch_misspelling_counts", return_value={}), \
                 patch.object(fetch, "fetch_crawl_status", return_value={}):
                fetch.main()
            data = json.loads((Path(temporary) / "sites.json").read_text())
            rules = json.loads((Path(temporary) / "rules.json").read_text())
            self.assertEqual(rules["generated_at"], data["generated_at"], "the archive joins the two files on this timestamp")
            self.assertTrue(data["collection_complete"])
            self.assertTrue(data["sites"][0]["issues_available"])
            self.assertIsNone(data["sites"][0]["pdf_count"])
            self.assertFalse(data["sites"][0]["pdfs_available"])


    def test_rule_rollup_records_sites_on_global_rows_only(self):
        def issue(rule_id, occurrences, pages):
            return {"rule_id": rule_id, "conformance": "AA", "occurrences": occurrences, "pages": pages,
                    "help": {"title": f"Rule {rule_id}"}}
        per_site_issues = [
            ({"id": 1}, [issue(10, 3, 2), issue(20, 5, 4)]),
            ({"id": 2}, [issue(10, 7, 1), issue(30, 2, 2)]),
        ]
        rollup = fetch.build_rule_rollup(per_site_issues, {2: ["tag:LSA"]})
        rules = {row["rule_id"]: row for row in rollup["rules"]}
        self.assertEqual(rules[10]["sites"], [[2, 7, 1, None], [1, 3, 2, None]], "no passed counts: points unknown")
        self.assertEqual(rules[20]["sites"], [[1, 5, 4, None]])
        self.assertIsNone(rules[10]["points_note"])
        for row in rollup["rules"]:
            self.assertEqual(sum(site[1] for site in row["sites"]), row["total_occurrences"])
            self.assertEqual(len(row["sites"]), row["sites_affected"])
            occurrences = [site[1] for site in row["sites"]]
            self.assertEqual(occurrences, sorted(occurrences, reverse=True))
            self.assertNotIn("_per_site", row)
        self.assertEqual(set(rollup["by_tag"]), {"tag:LSA"})
        expected_keys = {"rule_id", "title", "description", "conformance", "level", "difficulty",
                         "sites_affected", "total_occurrences", "max_pages"}
        for row in rollup["by_tag"]["tag:LSA"]:
            self.assertEqual(set(row), expected_keys)
        tag_rules = {row["rule_id"]: row for row in rollup["by_tag"]["tag:LSA"]}
        self.assertEqual(tag_rules[10]["total_occurrences"], 7)
        self.assertEqual(tag_rules[10]["sites_affected"], 1)

    def test_points_match_every_row_of_siteimprove_exports(self):
        # Every row of Siteimprove's Issues table exports ("Points you can gain") for American
        # Culture, Psychology and the College Site of LSA, December 2026, with each check's
        # failed and passed counts from the API at the same time (the API diagnostic).
        path = Path(__file__).resolve().parent / "fixtures" / "siteimprove-points.csv"
        with path.open(encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(len(rows), 75)
        matched = 0
        for row in rows:
            rule_id = int(row["rule_id"])
            points = fetch.points_you_can_gain(rule_id, row["conformance"], int(row["failed"]), int(row["passed"]))
            with self.subTest(site=row["site"], check=row["check"]):
                if rule_id in fetch.NO_POINTS_RULES:
                    # Colour contrast: no count-based formula reproduces Siteimprove's value.
                    self.assertIsNone(points)
                else:
                    self.assertEqual(points, float(row["siteimprove_points"]))
                    matched += 1
        self.assertEqual(matched, 69, "every non-contrast row matches Siteimprove to the hundredth")

    def test_contrast_points_come_from_the_target_gap(self):
        # AA contrast (rule 69) gets what's left of target score - score after the site's
        # other A, AA and ARIA points. Scores are the API's for the three exported sites.
        path = Path(__file__).resolve().parent / "fixtures" / "siteimprove-points.csv"
        with path.open(encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        scores = {"American Culture": (78.97, 85.96, 0.0), "Psychology": (74.76, 82.76, 0.01), "College Site of LSA": (65.51, 74.76, None)}
        for site, (score, target, expected) in scores.items():
            mine = [r for r in rows if r["site"] == site]
            issues = [{"rule_id": int(r["rule_id"]), "conformance": r["conformance"], "occurrences": int(r["failed"])} for r in mine]
            fetch.add_points(issues, {int(r["rule_id"]): int(r["passed"]) for r in mine},
                             {"accessibility_dci_score": score, "accessibility_dci_target_score": target})
            with self.subTest(site=site):
                # Siteimprove shows 0.00 for all three; the API rounds both scores, so ±0.01.
                # LSA's leftover (-1.56) isn't one check's worth, so it stays unknown.
                self.assertEqual(next(i for i in issues if i["rule_id"] == 69)["points_you_can_gain"], expected)

        def contrast(score, target, passed={2: 10424, 69: 363828}):
            issues = [{"rule_id": 2, "conformance": "a", "occurrences": 1212},
                      {"rule_id": 69, "conformance": "aa", "occurrences": 164}]
            fetch.add_points(issues, passed, None if target is None else
                             {"accessibility_dci_score": score, "accessibility_dci_target_score": target})
            return issues[1]["points_you_can_gain"]
        # Image missing alt text is worth 1.198 here, so the leftover is target - score - 1.198.
        self.assertEqual(contrast(80, 81.72), 0.52)
        self.assertEqual(contrast(80, 81.16), 0.0, "a little below 0 is rounding")
        self.assertEqual(contrast(80, 82.80), 1.58, "capped at one check's worth")
        self.assertIsNone(contrast(80, 81.00), "too far below 0")
        self.assertIsNone(contrast(80, 83.00), "more than one check's worth")
        self.assertIsNone(contrast(80, 0), "no site target yet")
        self.assertIsNone(contrast(80, None))
        self.assertIsNone(contrast(80, 81.72, passed=None), "no passed counts, no points")

    def test_points_edge_cases(self):
        # Colour contrast and the WCAG 2.2-only check get no points, with a reason.
        self.assertIsNone(fetch.points_you_can_gain(69, "aa", 164, 363828))
        self.assertIsNone(fetch.points_you_can_gain(113, "aa", 29154, 160962))
        self.assertTrue(fetch.NO_POINTS_RULES[69])
        self.assertTrue(fetch.NO_POINTS_RULES[113])
        # A check that never passed is worth its full share.
        self.assertEqual(fetch.points_you_can_gain(60, "si", 1, 0), 0.53)
        self.assertEqual(fetch.points_you_can_gain(84, "a", 3, 0), 1.58)
        # Unknown passed counts or bad input give no points, never a guess.
        self.assertIsNone(fetch.points_you_can_gain(2, "a", 1212, None))
        self.assertIsNone(fetch.points_you_can_gain(2, "a", 0, 10))
        self.assertIsNone(fetch.points_you_can_gain(2, None, 5, 10))

    def test_page_and_fetch_share_the_not_in_target_note(self):
        # The page keeps its own copy for data written before the fetch added the note.
        page = (Path(__file__).resolve().parents[1] / "problems-core.js").read_text(encoding="utf-8")
        self.assertIn(f"const NOT_IN_TARGET = {json.dumps(fetch.NOT_IN_TARGET_NOTE)};", page)

    def test_points_reach_the_rule_rollup(self):
        issues = [{"rule_id": 2, "conformance": "a", "occurrences": 1212, "pages": 688, "help": {"title": "Image"}},
                  {"rule_id": 69, "conformance": "aa", "occurrences": 164, "pages": 146, "help": {"title": "Contrast"}},
                  {"rule_id": 57, "conformance": "aria", "occurrences": 473354, "pages": 3609, "help": {"title": "Landmark"}},
                  {"rule_id": 53, "conformance": "si", "occurrences": 934, "pages": 872, "help": {"title": "Headings"}},
                  {"rule_id": 111, "conformance": "aaa", "occurrences": 180574, "pages": 3609, "help": {"title": "Target size"}}]
        fetch.add_points(issues, {2: 10424, 69: 363828, 57: 7531, 53: 2910, 111: 9542})
        # Only the site target's checks (A, AA, ARIA) get points; best practices and AAA
        # have Siteimprove points too (0.44, 1.57), but fixing them raises the score and the
        # target score alike, so they don't close the gap.
        self.assertEqual([i["points_you_can_gain"] for i in issues], [1.2, None, 0.53, None, None])
        rules = {row["rule_id"]: row for row in fetch.build_rule_rollup([({"id": 7}, issues)])["rules"]}
        self.assertEqual(rules[2]["sites"], [[7, 1212, 688, 1.2]])
        self.assertEqual(rules[69]["sites"], [[7, 164, 146, None]])
        self.assertIn("colour contrast", rules[69]["points_note"])
        self.assertIsNone(rules[2]["points_note"])
        self.assertEqual(rules[53]["points_note"], fetch.NOT_IN_TARGET_NOTE)
        self.assertEqual(rules[111]["points_note"], fetch.NOT_IN_TARGET_NOTE)
        fetch.add_points(issues, None)
        self.assertEqual([i["points_you_can_gain"] for i in issues], [None] * 5, "no passed counts, no points")

    def test_passed_counts_are_best_effort(self):
        good = [{"rule_id": 2, "occurrences": 10}, {"rule_id": 2, "occurrences": 5}, {"rule_id": 3, "occurrences": 0}]
        with patch.object(fetch, "paginate", return_value=good):
            self.assertEqual(fetch.fetch_site_passed(None, 1), {2: 15, 3: 0})
        for failure in (self.response_error(503), self.response_error(404), requests.exceptions.ReadTimeout(), ValueError("bad page"),
                        fetch.ListDidNotAddUp("3 items received, total_items is 4")):
            with patch.object(fetch, "paginate", side_effect=failure), redirect_stderr(io.StringIO()):
                self.assertIsNone(fetch.fetch_site_passed(None, 1), "a points problem must never stop the collection")

    def test_a_passed_count_that_cannot_be_read_is_unknown_not_zero(self):
        # Dropping the row would leave check 2 out, and a check with no passed
        # count reads as "never passed": the full weight of the check, as points.
        issues = [{"rule_id": 2, "conformance": "aa", "occurrences": 10}]
        fetch.add_points(issues, {})
        self.assertEqual(issues[0]["points_you_can_gain"], round(fetch.POINTS_PER_WCAG_CHECK, 2),
                         "what a dropped row would publish")
        unreadable = ({"rule_id": 2, "occurrences": None}, {"rule_id": 2}, {"occurrences": 4}, {"rule_id": 2, "occurrences": -1},
                      {"rule_id": 2, "occurrences": 1.5}, {"rule_id": 2, "occurrences": True},
                      {"rule_id": 2, "occurrences": "many"}, "not a row",
                      # A check ID no failing check can have, or that cannot be a key at all.
                      {"rule_id": "", "occurrences": 4}, {"rule_id": "two", "occurrences": 4}, {"rule_id": True, "occurrences": 4},
                      {"rule_id": -2, "occurrences": 4}, {"rule_id": 2.5, "occurrences": 4},
                      {"rule_id": [2], "occurrences": 4}, {"rule_id": {"id": 2}, "occurrences": 4})
        for row in unreadable:
            log = io.StringIO()
            with self.subTest(row=row), redirect_stderr(log), \
                    patch.object(fetch, "paginate", return_value=[{"rule_id": 5, "occurrences": 40}, row]):
                passed = fetch.fetch_site_passed(None, 7)
                self.assertIsNone(passed)
                self.assertIn("no points for site 7", log.getvalue())
                fetch.add_points(issues, passed)
                self.assertIsNone(issues[0]["points_you_can_gain"])


    def test_check_ids_are_matched_as_whole_numbers(self):
        # The same checks with their IDs sent as text: matched, and given the points
        # they get with numbers (the figures of test_contrast_points_come_from_the_target_gap).
        with patch.object(fetch, "paginate", return_value=[{"rule_id": "2", "occurrences": 10424}, {"rule_id": 69, "occurrences": 363828}]):
            passed = fetch.fetch_site_passed(None, 1)
        self.assertEqual(passed, {2: 10424, 69: 363828})
        issues = [{"rule_id": "2", "conformance": "a", "occurrences": 1212}, {"rule_id": "69", "conformance": "aa", "occurrences": 164}]
        fetch.add_points(issues, passed, {"accessibility_dci_score": 80, "accessibility_dci_target_score": 81.72})
        self.assertEqual([issue["points_you_can_gain"] for issue in issues], [1.2, 0.52])
        # A failing check whose ID can't be read gets no points, and doesn't stop the site.
        unusable = [{"rule_id": [2], "conformance": "a", "occurrences": 1212}, {"rule_id": "", "conformance": "a", "occurrences": 5}]
        fetch.add_points(unusable, {2: 10424})
        self.assertEqual([issue["points_you_can_gain"] for issue in unusable], [None, None])


    def test_a_failing_check_whose_id_cannot_be_read_is_left_out_of_the_check_lists(self):
        rows = [{"rule_id": [2], "conformance": "aa", "occurrences": 4, "pages": 2, "help": {"title": "Unreadable"}},
                {"rule_id": "9", "conformance": "a", "occurrences": 3, "pages": 1, "help": {"title": "Rule 9"}}]
        with tempfile.TemporaryDirectory() as temporary:
            self.run_collection(temporary, **self.healthy(fetch_site_issues=rows, fetch_site_passed={9: 100}))
            site = json.loads((Path(temporary) / "sites.json").read_text())["sites"][0]
            rules = json.loads((Path(temporary) / "rules.json").read_text())["rules"]
        self.assertEqual((site["issues"], site["issue_types"]), (7, 2), "the site's totals still count it")
        self.assertEqual([rule["rule_id"] for rule in rules], [9], "an ID sent as text is stored as its number")
        self.assertEqual(rules[0]["sites"][0][:3], [1, 3, 1])
        self.assertIsNotNone(rules[0]["sites"][0][3], "the readable check keeps its points")

    def test_contrast_points_stay_unknown_beside_a_check_whose_id_cannot_be_read(self):
        # Rule 2's points (1.198) would leave -0.2 of this target gap: not one check's worth,
        # so contrast stays unknown. Read as 0, an unreadable ID would hand contrast all 1.0.
        target = {"accessibility_dci_score": 80, "accessibility_dci_target_score": 81.0}
        passed = {2: 10424, 69: 363828}
        for rule_id in (2, [2], "", "two"):
            with self.subTest(rule_id=rule_id):
                issues = [{"rule_id": rule_id, "conformance": "a", "occurrences": 1212}, {"rule_id": 69, "conformance": "aa", "occurrences": 164}]
                fetch.add_points(issues, passed, target)
                self.assertIsNone(issues[1]["points_you_can_gain"])
        # With a readable check whose points leave one check's worth, contrast still gets it.
        issues = [{"rule_id": 2, "conformance": "a", "occurrences": 1212}, {"rule_id": 69, "conformance": "aa", "occurrences": 164}]
        fetch.add_points(issues, passed, {"accessibility_dci_score": 80, "accessibility_dci_target_score": 81.72})
        self.assertEqual(issues[1]["points_you_can_gain"], 0.52)


class PublicationTests(unittest.TestCase):
    def test_encrypted_history_and_shared_salt(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data = root / "data"
            history.append_snapshot(observation(), data / "history", "test")
            (data / "sites.json").write_text(json.dumps(observation()))
            for name in ("rules.json", "departments.json", "refresh-status.json"):
                (data / name).write_text("{}")
            output = root / "published"
            with patch.object(encrypt_data, "ROOT", root), patch.dict(os.environ, {"DASHBOARD_PASSWORD": "fixture-only"}), patch.object(sys, "argv", ["encrypt_data.py", str(output)]):
                encrypt_data.main()
            resources = [json.loads(p.read_text()) for p in output.rglob("*.enc.json")]
            self.assertEqual(len({p["salt"] for p in resources}), 1)
            self.assertFalse(list(output.rglob("*.gz")))
            self.assertFalse([p for p in output.rglob("*.json") if not p.name.endswith(".enc.json")])
            for payload in resources:
                key = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=base64.b64decode(payload["salt"]), iterations=payload["iterations"]).derive(b"fixture-only")
                plain = AESGCM(key).decrypt(base64.b64decode(payload["iv"]), base64.b64decode(payload["ct"]), None)
                if payload.get("compression"):
                    plain = gzip.decompress(plain)
                self.assertIsInstance(json.loads(plain), dict)

    def test_publication_preserves_history_and_last_good_on_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            origin, repo, collection = root / "origin.git", root / "repo", root / "collection"
            def run(*args, cwd=None):
                subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)
            run("init", "--bare", "--initial-branch=main", str(origin))
            run("clone", str(origin), str(repo))
            data = repo / "data"
            data.mkdir()
            (data / "site-departments.csv").write_text("site_id,url,department\n")
            history.append_snapshot(observation("2026-11-04T07:00:00Z"), data / "history", "earlier")
            (data / "sites.json").write_text(json.dumps(observation("2026-11-04T07:00:00Z")))
            (data / "rules.json").write_text("{}")
            run("add", ".", cwd=repo)
            run("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-m",
                "fixture\n\nCo-authored-by: Copilot App <223556219+Copilot@users.noreply.github.com>", cwd=repo)
            run("push", "origin", "main", cwd=repo)
            collection.mkdir()
            (collection / "sites.json").write_text(json.dumps(observation()))
            (collection / "rules.json").write_text("{}")
            history.append_snapshot(observation(), collection / "history", "new")
            env = {"GITHUB_SERVER_URL": "https://example.invalid", "GITHUB_REPOSITORY": "fixture/repo", "GITHUB_RUN_ID": "1"}
            original_git = publication.git
            contested = False

            def concurrent_push(*args, **kwargs):
                nonlocal contested
                if args[:2] == ("push", "origin") and not contested:
                    contested = True
                    sibling = root / "concurrent"
                    run("clone", str(origin), str(sibling))
                    history.append_snapshot(observation("2026-11-04T09:00:00Z"), sibling / "data/history", "concurrent")
                    (sibling / "data/site-departments.csv").write_text("site_id,url,department\n1,,History\n")
                    run("add", "data", cwd=sibling)
                    run("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-m",
                        "concurrent fixture\n\nCo-authored-by: Copilot App <223556219+Copilot@users.noreply.github.com>", cwd=sibling)
                    run("push", "origin", "main", cwd=sibling)
                return original_git(*args, **kwargs)

            with patch.object(publication, "ROOT", repo), patch.dict(os.environ, env):
                with patch.object(publication, "git", side_effect=concurrent_push):
                    publication.publish(collection, True)
                publication.publish(collection, False)
            latest = subprocess.check_output(["git", "show", "origin/main:data/sites.json"], cwd=repo)
            self.assertEqual(json.loads(latest)["generated_at"], observation()["generated_at"])
            index = json.loads(subprocess.check_output(["git", "show", "origin/main:data/history/index.json"], cwd=repo))
            self.assertTrue(contested)
            self.assertEqual(len(index["entries"]), 3)
            status = json.loads(subprocess.check_output(["git", "show", "origin/main:data/refresh-status.json"], cwd=repo))
            self.assertFalse(status["success"])
            mapping = json.loads(subprocess.check_output(["git", "show", "origin/main:data/departments.json"], cwd=repo))
            self.assertEqual(mapping["by_id"]["1"], "History")


if __name__ == "__main__":
    unittest.main()
