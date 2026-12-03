"""Checks for the inventory-section → Asana project mirror (asana_sync.section_mirror)."""

import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import ANY, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from asana_sync import config
from asana_sync import section_mirror as mirror
from asana_sync.asana_client import AsanaClient, AsanaError

INV, WP = "P-inventory", "P-wordpress"
TARGET, PAGES = config.TARGET_PCT_FIELD, config.PAGES_FIELD
INV_FIELDS = {TARGET: {"gid": "F-inv-target", "type": "number"},
              PAGES: {"gid": "F-inv-pages", "type": "number"}}
WP_FIELDS = {TARGET: {"gid": "F-wp-target", "type": "number"},
             PAGES: {"gid": "F-wp-pages", "type": "number"},
             "Public URL": {"gid": "F-wp-url", "type": "text"},
             "Status": {"gid": "F-wp-status", "type": "enum"}}


def cf(gid, number=None, text=None):
    return {"gid": gid, "number_value": number, "text_value": text}


def inventory_task(gid, url, target=None, pages=None, section="S-wordpress", completed=False):
    return {"gid": gid, "name": url, "completed": completed,
            "custom_fields": [cf("F-inv-target", target), cf("F-inv-pages", pages)],
            "memberships": [{"section": {"gid": section}}]}


def wordpress_task(gid, name, url=None, target=None, pages=None):
    return {"gid": gid, "name": name, "completed": False,
            "custom_fields": [cf("F-wp-target", target), cf("F-wp-pages", pages),
                              cf("F-wp-url", text=url), cf("F-wp-status")]}


class FakeAsana:
    """Stands in for AsanaClient: an inventory board and a WordPress project.
    Records the writes it is asked to make instead of making them."""

    def __init__(self, inventory, wordpress, wp_fields=None, dry_run=False):
        self.inventory, self.wordpress = inventory, wordpress
        self.wp_fields = WP_FIELDS if wp_fields is None else wp_fields
        self.dry_run = dry_run
        self.updates, self.creates = [], []

    def resolve_project(self, *, project_gid, project_name, workspace_gid):
        return {"gid": project_gid, "name": "Inventory" if project_gid == INV else "WordPress"}

    def custom_field_map(self, gid):
        return INV_FIELDS if gid == INV else self.wp_fields

    def section_map(self, gid):
        return {"WordPress": "S-wordpress", "AEM": "S-aem"} if gid == INV else {"Intake": "S-intake"}

    def list_tasks(self, gid):
        return self.inventory if gid == INV else self.wordpress

    def batch_update_tasks(self, updates):
        self.updates.extend(updates)
        return len(updates)

    def batch_create_tasks(self, project_gid, tasks, section_gid=None):
        self.creates.extend((project_gid, name, fields, section_gid) for name, fields in tasks)
        return len(tasks)


def run_mirror(fake, new_task_section="", project_gid=WP):
    entry = {"section": "WordPress", "project_gid": project_gid,
             "new_task_section": new_task_section}
    with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
        mirror.mirror_section(fake, {"gid": INV, "name": "Inventory"}, entry)
    return out.getvalue()


class UrlKeyTest(unittest.TestCase):
    def test_finds_the_url_in_names_and_columns(self):
        cases = {
            "https://www.Sites.lsa.umich.edu/unions/": "sites.lsa.umich.edu/unions",
            "sites.lsa.umich.edu/unions": "sites.lsa.umich.edu/unions",
            "Unions study (https://sites.lsa.umich.edu/unions/)": "sites.lsa.umich.edu/unions",
            "https://lsa.umich.edu": "lsa.umich.edu",
        }
        for text, want in cases.items():
            with self.subTest(text=text):
                self.assertEqual(mirror.url_key(text), want)

    def test_plain_names_have_no_url(self):
        for text in ("Brian Arbic Website", "", None, "v1.2 notes"):
            with self.subTest(text=text):
                self.assertEqual(mirror.url_key(text), "")


class SectionMirrorTest(unittest.TestCase):
    def test_existing_task_only_gets_target_and_pages_written(self):
        fake = FakeAsana(
            inventory=[inventory_task("I1", "https://sites.lsa.umich.edu/unions/",
                                      target=97.5, pages=12)],
            wordpress=[wordpress_task("W1", "Unions study", url="https://sites.lsa.umich.edu/unions",
                                      target=90, pages=12)])
        run_mirror(fake)
        # Pages already match, so only Target % is written; Status and Public URL are untouched.
        self.assertEqual(fake.updates, [("W1", ANY, {"custom_fields": {"F-wp-target": 97.5}})])
        self.assertEqual(fake.creates, [])

    def test_task_already_current_is_not_written(self):
        fake = FakeAsana(
            inventory=[inventory_task("I1", "https://x.lsa.umich.edu/", target=88, pages=4)],
            wordpress=[wordpress_task("W1", "https://x.lsa.umich.edu", target=88, pages=4)])
        run_mirror(fake)
        self.assertEqual((fake.updates, fake.creates), ([], []))

    def test_a_missing_value_never_blanks_the_column(self):
        fake = FakeAsana(
            inventory=[inventory_task("I1", "https://x.lsa.umich.edu/", target=None, pages=7)],
            wordpress=[wordpress_task("W1", "https://x.lsa.umich.edu/", target=88, pages=4)])
        run_mirror(fake)
        self.assertEqual(fake.updates, [("W1", ANY, {"custom_fields": {"F-wp-pages": 7}})])

    def test_missing_site_is_created_in_the_wordpress_project(self):
        fake = FakeAsana(
            inventory=[inventory_task("I1", "https://b.lsa.umich.edu/", target=95.5, pages=3)],
            wordpress=[])
        run_mirror(fake)
        self.assertEqual(fake.creates, [(WP, "https://b.lsa.umich.edu/",
                                         {"F-wp-target": 95.5, "F-wp-pages": 3,
                                          "F-wp-url": "https://b.lsa.umich.edu/"}, None)])
        self.assertEqual(fake.updates, [])

    def test_new_tasks_go_to_the_chosen_section(self):
        fake = FakeAsana(
            inventory=[inventory_task("I1", "https://b.lsa.umich.edu/", target=95.5, pages=3)],
            wordpress=[])
        run_mirror(fake, new_task_section="Intake")
        self.assertEqual(fake.creates[0][3], "S-intake")

    def test_only_open_tasks_in_the_wordpress_section_are_copied(self):
        fake = FakeAsana(inventory=[
            inventory_task("I1", "https://aem.lsa.umich.edu/", target=99, pages=5, section="S-aem"),
            inventory_task("I2", "https://done.lsa.umich.edu/", target=99, pages=5, completed=True),
            inventory_task("I3", "Hand-made task without a URL", target=99, pages=5),
        ], wordpress=[])
        run_mirror(fake)
        self.assertEqual(fake.creates, [])

    def test_url_on_two_project_tasks_is_skipped(self):
        fake = FakeAsana(
            inventory=[inventory_task("I1", "https://x.lsa.umich.edu/", target=90, pages=4)],
            wordpress=[wordpress_task("W1", "https://x.lsa.umich.edu/", target=80),
                       wordpress_task("W2", "X site", url="x.lsa.umich.edu")])
        run_mirror(fake)
        self.assertEqual((fake.updates, fake.creates), ([], []))

    def test_tasks_for_other_sites_are_left_alone_and_listed(self):
        fake = FakeAsana(inventory=[],
                         wordpress=[wordpress_task("W9", "https://gone.lsa.umich.edu/", target=50)])
        out = run_mirror(fake)
        self.assertEqual((fake.updates, fake.creates), ([], []))
        self.assertIn("https://gone.lsa.umich.edu/", out)

    def test_only_number_columns_that_exist_are_written(self):
        fields = {PAGES: {"gid": "F-wp-pages", "type": "number"},
                  TARGET: {"gid": "F-wp-target", "type": "text"}}
        fake = FakeAsana(
            inventory=[inventory_task("I1", "https://b.lsa.umich.edu/", target=95.5, pages=3)],
            wordpress=[], wp_fields=fields)
        run_mirror(fake)
        self.assertEqual(fake.creates, [(WP, "https://b.lsa.umich.edu/", {"F-wp-pages": 3}, None)])

    def test_stops_when_the_project_has_neither_column(self):
        fake = FakeAsana(
            inventory=[inventory_task("I1", "https://b.lsa.umich.edu/", target=95.5, pages=3)],
            wordpress=[], wp_fields={"Status": {"gid": "F-wp-status", "type": "enum"}})
        with self.assertRaises(SystemExit):
            run_mirror(fake)
        self.assertEqual(fake.creates, [])

    def test_live_run_stops_when_no_project_task_has_a_url(self):
        wordpress = [wordpress_task(f"W{i}", f"Department site {i}") for i in range(12)]
        fake = FakeAsana(
            inventory=[inventory_task("I1", "https://b.lsa.umich.edu/", target=95.5, pages=3)],
            wordpress=wordpress)
        with self.assertRaises(SystemExit):
            run_mirror(fake)
        self.assertEqual((fake.updates, fake.creates), ([], []))

    def test_dry_run_still_previews_when_no_project_task_has_a_url(self):
        wordpress = [wordpress_task(f"W{i}", f"Department site {i}") for i in range(12)]
        fake = FakeAsana(
            inventory=[inventory_task("I1", "https://b.lsa.umich.edu/", target=95.5, pages=3)],
            wordpress=wordpress, dry_run=True)
        run_mirror(fake)
        self.assertEqual(len(fake.creates), 1)

    def test_no_access_to_the_project_stops_first_with_a_clear_message(self):
        class NoAccess(FakeAsana):
            def resolve_project(self, *, project_gid, project_name, workspace_gid):
                raise AsanaError(f"GET /projects/{project_gid} -> 403: Forbidden")

            def list_tasks(self, gid):
                raise AssertionError("should stop before reading any tasks")

        with self.assertRaises(SystemExit) as stop:
            run_mirror(NoAccess(inventory=[], wordpress=[]))
        self.assertIn("edit access", str(stop.exception.code))

    def test_refuses_to_mirror_into_the_inventory_board(self):
        fake = FakeAsana(inventory=[], wordpress=[])
        with self.assertRaises(SystemExit):
            run_mirror(fake, project_gid=INV)


class BatchCreateTest(unittest.TestCase):
    def test_creates_tasks_through_the_batch_api(self):
        client = AsanaClient("token", dry_run=False, write_delay=0)
        reply = {"data": [{"status_code": 201}]}
        with patch.object(client, "_request", return_value=reply) as request, \
                redirect_stdout(io.StringIO()):
            created = client.batch_create_tasks("P", [("https://b.lsa.umich.edu/", {"F": 1})], "S")
        self.assertEqual(created, 1)
        request.assert_called_once_with("POST", "/batch", {"actions": [{
            "relative_path": "/tasks", "method": "post",
            "data": {"name": "https://b.lsa.umich.edu/", "projects": ["P"],
                     "custom_fields": {"F": 1},
                     "memberships": [{"project": "P", "section": "S"}]}}]})

    def test_dry_run_sends_nothing(self):
        client = AsanaClient("token", dry_run=True, write_delay=0)
        with patch.object(client, "_request") as request, redirect_stdout(io.StringIO()):
            self.assertEqual(client.batch_create_tasks("P", [("https://b.lsa.umich.edu/", {})]), 1)
        request.assert_not_called()


if __name__ == "__main__":
    unittest.main()
