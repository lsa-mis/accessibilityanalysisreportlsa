"""Checks for the inventory-section → Asana project mirror (asana_sync.section_mirror)."""

import io
import json
import os
import sys
import unittest
import urllib.error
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
              PAGES: {"gid": "F-inv-pages", "type": "number"},
              config.TAGS_FIELD: {"gid": "F-inv-tags", "type": "text"}}
WP_FIELDS = {TARGET: {"gid": "F-wp-target", "type": "number"},
             PAGES: {"gid": "F-wp-pages", "type": "number"},
             "Public URL": {"gid": "F-wp-url", "type": "text"},
             "Status": {"gid": "F-wp-status", "type": "enum"}}


def cf(gid, number=None, text=None, display=None):
    """A task's custom field as Asana returns it; display_value is set
    whenever the field holds anything."""
    shown = display or text or (None if number is None else str(number))
    return {"gid": gid, "number_value": number, "text_value": text, "display_value": shown}


def inventory_task(gid, url, target=None, pages=None, section="S-wordpress", completed=False,
                   tags=None):
    return {"gid": gid, "name": url, "completed": completed,
            "custom_fields": [cf("F-inv-target", target), cf("F-inv-pages", pages),
                              cf("F-inv-tags", text=tags)],
            "memberships": [{"section": {"gid": section}}]}


def wordpress_task(gid, name, url=None, target=None, pages=None):
    return {"gid": gid, "name": name, "completed": False,
            "custom_fields": [cf("F-wp-target", target), cf("F-wp-pages", pages),
                              cf("F-wp-url", text=url), cf("F-wp-status")]}


class FakeAsana:
    """Stands in for AsanaClient: an inventory board and a WordPress project.
    Records the writes it is asked to make instead of making them."""

    def __init__(self, inventory, wordpress, wp_fields=None, dry_run=False, inv_fields=None):
        self.inventory, self.wordpress = inventory, wordpress
        self.wp_fields = WP_FIELDS if wp_fields is None else wp_fields
        self.inv_fields = INV_FIELDS if inv_fields is None else inv_fields
        self.dry_run = dry_run
        self.updates, self.creates = [], []
        self.sections_made, self.moves = [], []
        self.extra_fields = {}  # project gid -> extra task fields asked for
        self.created_as = []  # (name, task type asked for); None = a plain task

    def resolve_project(self, *, project_gid, project_name, workspace_gid):
        return {"gid": project_gid, "name": "Inventory" if project_gid == INV else "WordPress"}

    def custom_field_map(self, gid):
        return self.inv_fields if gid == INV else self.wp_fields

    def section_map(self, gid):
        return {"WordPress": "S-wordpress", "AEM": "S-aem"} if gid == INV else {"Intake": "S-intake"}

    def list_tasks(self, gid, extra_fields=""):
        self.extra_fields[gid] = extra_fields
        return self.inventory if gid == INV else self.wordpress

    def batch_update_tasks(self, updates):
        self.updates.extend(updates)
        return len(updates)

    def batch_create_tasks(self, project_gid, tasks, section_gid=None, resource_subtype=None):
        self.creates.extend((project_gid, name, fields, section_gid) for name, fields in tasks)
        self.created_as.extend((name, resource_subtype) for name, _fields in tasks)
        return len(tasks)

    def create_section(self, project_gid, name):
        # Like AsanaClient: a dry run only logs it, so there's no gid back.
        self.sections_made.append((project_gid, name))
        return None if self.dry_run else "S-made"

    def batch_move_tasks(self, moves):
        self.moves.extend(moves)
        return len(moves)


DS_RSE ={"name": "DS/RSE", "tags": ["rse", "wp-digitalscholarship", "omeka"],
          "project_gid": WP, "new_task_section": ""}


def run_mirror(fake, new_task_section="", project_gid=WP, entry=None):
    entry = entry or {"section": "WordPress", "project_gid": project_gid,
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

    def test_every_task_with_the_url_gets_the_numbers(self):
        fake = FakeAsana(
            inventory=[inventory_task("I1", "https://x.lsa.umich.edu/", target=90, pages=4)],
            wordpress=[wordpress_task("W1", "https://x.lsa.umich.edu/", target=80),
                       wordpress_task("W2", "X site", url="x.lsa.umich.edu")])
        run_mirror(fake)
        self.assertEqual(sorted(gid for gid, _label, _data in fake.updates), ["W1", "W2"])
        for _gid, _label, data in fake.updates:
            self.assertEqual(data, {"custom_fields": {"F-wp-target": 90, "F-wp-pages": 4}})
        self.assertEqual(fake.creates, [])

    def test_task_for_a_site_in_another_section_gets_the_numbers_too(self):
        fake = FakeAsana(
            inventory=[inventory_task("I1", "https://wp.lsa.umich.edu/", target=90, pages=4),
                       inventory_task("I2", "https://aem.lsa.umich.edu/", target=99.5, pages=40,
                                      section="S-aem")],
            wordpress=[wordpress_task("W1", "AEM site - a11y", url="https://aem.lsa.umich.edu",
                                      target=70, pages=40)])
        run_mirror(fake)
        # The AEM site's task gets its Target % (Pages already matches) ...
        self.assertEqual(fake.updates, [("W1", ANY, {"custom_fields": {"F-wp-target": 99.5}})])
        # ... and only this board's own site is created; never one for the AEM site.
        self.assertEqual([name for _p, name, _f, _s in fake.creates], ["https://wp.lsa.umich.edu/"])

    def test_task_whose_url_is_not_on_the_inventory_board_is_listed_and_left_alone(self):
        fake = FakeAsana(inventory=[],
                         wordpress=[wordpress_task("W9", "https://gone.lsa.umich.edu/", target=50)])
        out = run_mirror(fake)
        self.assertEqual((fake.updates, fake.creates), ([], []))
        self.assertIn("isn't on the inventory board", out)
        self.assertIn("https://gone.lsa.umich.edu/", out)

    def test_tasks_without_a_url_are_listed(self):
        fake = FakeAsana(inventory=[],
                         wordpress=[wordpress_task("W9", "MICUSP - a11y", target=50)])
        out = run_mirror(fake)
        self.assertEqual((fake.updates, fake.creates), ([], []))
        self.assertIn("no URL in the name or a URL column", out)
        self.assertIn("MICUSP - a11y", out)

    def test_task_with_two_sites_urls_is_left_alone(self):
        fake = FakeAsana(
            inventory=[inventory_task("I1", "https://a.lsa.umich.edu/", target=90, pages=4),
                       inventory_task("I2", "https://b.lsa.umich.edu/", target=95, pages=5,
                                      section="S-aem")],
            wordpress=[wordpress_task("W1", "https://a.lsa.umich.edu/",
                                      url="https://b.lsa.umich.edu/", target=10, pages=1)])
        run_mirror(fake)
        # No numbers written, and no second task made for site A.
        self.assertEqual((fake.updates, fake.creates), ([], []))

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
        with self.assertRaises(mirror.MirrorStop):
            run_mirror(fake)
        self.assertEqual(fake.creates, [])

    def test_live_run_stops_when_no_project_task_has_a_url(self):
        wordpress = [wordpress_task(f"W{i}", f"Department site {i}") for i in range(12)]
        fake = FakeAsana(
            inventory=[inventory_task("I1", "https://b.lsa.umich.edu/", target=95.5, pages=3)],
            wordpress=wordpress)
        with self.assertRaises(mirror.MirrorStop):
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

        with self.assertRaises(mirror.MirrorStop) as stop:
            run_mirror(NoAccess(inventory=[], wordpress=[]))
        self.assertIn("edit access", str(stop.exception))

    def test_refuses_to_mirror_into_the_inventory_board(self):
        fake = FakeAsana(inventory=[], wordpress=[])
        with self.assertRaises(mirror.MirrorStop):
            run_mirror(fake, project_gid=INV)


class ThreeProjects(FakeAsana):
    """An inventory board with WordPress, Courses Site and Infrastructure
    sections, each holding one site; the Courses project can't be opened."""

    def __init__(self):
        super().__init__(inventory=[
            inventory_task("I1", "https://wp.lsa.umich.edu/", target=90, pages=2),
            inventory_task("I2", "https://courses.lsa.umich.edu/x/", target=91, pages=3,
                           section="S-courses"),
            inventory_task("I3", "https://infra.lsa.umich.edu/", target=92, pages=4,
                           section="S-infra"),
        ], wordpress=[])

    def section_map(self, gid):
        if gid == INV:
            return {"WordPress": "S-wordpress", "Courses Site": "S-courses",
                    "Infrastructure": "S-infra"}
        return {}

    def resolve_project(self, *, project_gid, project_name, workspace_gid):
        if project_gid == "P-courses":
            raise AsanaError("GET /projects/P-courses -> 403: Forbidden")
        return super().resolve_project(project_gid=project_gid, project_name=project_name,
                                       workspace_gid=workspace_gid)


class MirrorsRunTest(unittest.TestCase):
    MIRRORS = [{"section": "WordPress", "project_gid": "P-wp", "new_task_section": ""},
               {"section": "Courses Site", "project_gid": "P-courses", "new_task_section": ""},
               {"section": "Infrastructure", "project_gid": "P-infra", "new_task_section": ""}]

    def run_main(self, fake, mirrors):
        with patch.object(mirror, "AsanaClient", lambda *args, **kwargs: fake), \
                patch.multiple(config, SECTION_MIRRORS=mirrors, ASANA_PROJECT_GID=INV), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            mirror.main()

    def test_one_project_failing_does_not_stop_the_others(self):
        fake = ThreeProjects()
        with self.assertRaises(SystemExit) as stop:
            self.run_main(fake, self.MIRRORS)
        self.assertEqual([(project, name) for project, name, _fields, _section in fake.creates],
                         [("P-wp", "https://wp.lsa.umich.edu/"),
                          ("P-infra", "https://infra.lsa.umich.edu/")])
        self.assertIn("Courses Site", str(stop.exception.code))

    def test_all_projects_ok_finishes_without_an_error(self):
        fake = ThreeProjects()
        self.run_main(fake, [m for m in self.MIRRORS if m["section"] != "Courses Site"])
        self.assertEqual(len(fake.creates), 2)


class TaggedMirrorTest(unittest.TestCase):
    def test_picks_tagged_tasks_wherever_they_sit(self):
        fake = FakeAsana(inventory=[
            inventory_task("I1", "https://ds.lsa.umich.edu/", target=90, pages=2,
                           tags="LSA, WP, WP-DigitalScholarship"),
            inventory_task("I2", "https://omeka.lsa.umich.edu/", target=91, pages=3,
                           section="S-omeka", tags="LSA, Omeka"),
            inventory_task("I3", "https://rse.lsa.umich.edu/", target=92, pages=4,
                           section="S-rse", tags="rse, LSA"),
            # Not DS/RSE: a plain WordPress site, a "Research" tag (contains
            # the letters "rse" but isn't the RSE tag), and a closed task.
            inventory_task("I4", "https://wp.lsa.umich.edu/", target=93, pages=5, tags="LSA, WP"),
            inventory_task("I5", "https://research.lsa.umich.edu/", target=94, pages=6,
                           section="S-aem", tags="AEM, LSA, Research"),
            inventory_task("I6", "https://old.lsa.umich.edu/", target=95, pages=7,
                           section="S-rse", tags="RSE", completed=True),
        ], wordpress=[])
        run_mirror(fake, entry=DS_RSE)
        self.assertEqual(sorted(name for _p, name, _f, _s in fake.creates),
                         ["https://ds.lsa.umich.edu/", "https://omeka.lsa.umich.edu/",
                          "https://rse.lsa.umich.edu/"])

    def test_existing_task_only_gets_target_and_pages_written(self):
        fake = FakeAsana(
            inventory=[inventory_task("I1", "https://rse.lsa.umich.edu/", target=97, pages=8,
                                      section="S-rse", tags="LSA, RSE")],
            wordpress=[wordpress_task("W1", "RSE site", url="https://rse.lsa.umich.edu",
                                      target=90, pages=8)])
        run_mirror(fake, entry=DS_RSE)
        self.assertEqual(fake.updates, [("W1", ANY, {"custom_fields": {"F-wp-target": 97}})])
        self.assertEqual(fake.creates, [])

    def test_board_task_for_a_site_without_ds_rse_tags_gets_the_numbers_by_public_url(self):
        fields = {TARGET: {"gid": "F-wp-target", "type": "number"},
                  PAGES: {"gid": "F-wp-pages", "type": "number"},
                  "public url": {"gid": "F-wp-url", "type": "text"},
                  "SiteImprove Link": {"gid": "F-wp-link", "type": "text"}}
        task = wordpress_task("W1", "AAPI UM History - a11y",
                              url="https://aapi.umhistorylabs.lsa.umich.edu")
        fake = FakeAsana(
            inventory=[inventory_task("I1", "https://aapi.umhistorylabs.lsa.umich.edu",
                                      target=98.2, pages=120, section="S-infra",
                                      tags="Infrastructure, LSA, Openshift")],
            wordpress=[task], wp_fields=fields)
        run_mirror(fake, entry=DS_RSE)
        self.assertEqual(fake.updates, [("W1", ANY, {"custom_fields": {"F-wp-target": 98.2,
                                                                        "F-wp-pages": 120}})])
        self.assertEqual(fake.creates, [])

    def test_stops_when_the_inventory_board_has_no_tags_column(self):
        fields = {k: v for k, v in INV_FIELDS.items() if k != config.TAGS_FIELD}
        fake = FakeAsana(inventory=[], wordpress=[], inv_fields=fields)
        with self.assertRaises(mirror.MirrorStop):
            run_mirror(fake, entry=DS_RSE)

    def test_new_task_url_goes_in_the_url_column_never_a_link_column(self):
        fields = {TARGET: {"gid": "F-wp-target", "type": "number"},
                  PAGES: {"gid": "F-wp-pages", "type": "number"},
                  "public url": {"gid": "F-wp-url", "type": "text"},
                  "SiteImprove Link": {"gid": "F-wp-link", "type": "text"}}
        fake = FakeAsana(
            inventory=[inventory_task("I1", "https://rse.lsa.umich.edu/", target=97, pages=8,
                                      section="S-rse", tags="RSE")],
            wordpress=[], wp_fields=fields)
        run_mirror(fake, entry=DS_RSE)
        self.assertEqual(fake.creates, [(WP, "https://rse.lsa.umich.edu/",
                                         {"F-wp-target": 97, "F-wp-pages": 8,
                                          "F-wp-url": "https://rse.lsa.umich.edu/"}, None)])


DS_FIELDS = {TARGET: {"gid": "F-wp-target", "type": "number"},
             PAGES: {"gid": "F-wp-pages", "type": "number"},
             "public url": {"gid": "F-wp-url", "type": "text"},
             "DS/RSE Status": {"gid": "F-wp-status", "type": "enum"}}
UNCATEGORIZED = "Uncategorized sites (Siteimprove)"


def rse_site(gid, url):
    return inventory_task(gid, url, target=95, pages=10, section="S-rse", tags="RSE")


def ds_board_task(gid, name, url=None, status=None, section="Untitled section", **more):
    """A DS/RSE board task whose numbers are already current (95 / 10), in
    the board's catch-all section unless another is given. more: other task
    fields, e.g. assignee or due_on."""
    return {"gid": gid, "name": name, "completed": False,
            "custom_fields": [cf("F-wp-target", 95), cf("F-wp-pages", 10),
                              cf("F-wp-url", text=url), cf("F-wp-status", display=status)],
            "memberships": [{"project": {"gid": WP},
                             "section": {"gid": f"S-{section}", "name": section}}],
            **more}


class NewTaskSectionTest(unittest.TestCase):
    def run_ds(self, fake, section=UNCATEGORIZED):
        return run_mirror(fake, entry={**DS_RSE, "new_task_section": section})

    def test_section_name_matches_in_any_letter_case(self):
        fake = FakeAsana(
            inventory=[inventory_task("I1", "https://b.lsa.umich.edu/", target=95.5, pages=3)],
            wordpress=[])
        run_mirror(fake, new_task_section=" intake ")
        self.assertEqual(fake.creates[0][3], "S-intake")
        self.assertEqual(fake.sections_made, [])

    def test_missing_section_is_made_and_new_tasks_go_in_it(self):
        fake = FakeAsana(inventory=[rse_site("I1", "https://rse.lsa.umich.edu/")],
                         wordpress=[], wp_fields=DS_FIELDS)
        self.run_ds(fake)
        self.assertEqual(fake.sections_made, [(WP, UNCATEGORIZED)])
        self.assertEqual([(name, section) for _p, name, _f, section in fake.creates],
                         [("https://rse.lsa.umich.edu/", "S-made")])

    def test_section_is_not_made_when_nothing_goes_in_it(self):
        fake = FakeAsana(
            inventory=[rse_site("I1", "https://rse.lsa.umich.edu/")],
            wordpress=[ds_board_task("W1", "RSE site - a11y", url="https://rse.lsa.umich.edu/")],
            wp_fields=DS_FIELDS)
        self.run_ds(fake)
        self.assertEqual((fake.sections_made, fake.moves, fake.creates), ([], [], []))

    def test_moves_in_tasks_the_mirror_made_that_nobody_has_touched(self):
        urls = ["https://a.lsa.umich.edu/", "https://b.lsa.umich.edu/",
                "https://c.lsa.umich.edu/", "https://d.lsa.umich.edu/"]
        board = [
            # Made by the mirror before the section existed: named by the URL,
            # the same URL in public url, nothing else filled in.
            ds_board_task("W1", urls[0], url=urls[0]),
            # Made by hand: named after the site.
            ds_board_task("W2", "Site B - a11y", url=urls[1]),
            # Named by the URL, but someone has filled in another column.
            ds_board_task("W3", urls[2], url=urls[2], status="In progress"),
            # Named by the URL, but public url holds the URL written another way.
            ds_board_task("W4", urls[3], url="d.lsa.umich.edu"),
        ]
        fake = FakeAsana(inventory=[rse_site(f"I{i}", u) for i, u in enumerate(urls)],
                         wordpress=board, wp_fields=DS_FIELDS)
        out = self.run_ds(fake)
        self.assertEqual(fake.sections_made, [(WP, UNCATEGORIZED)])
        self.assertEqual(fake.moves, [("W1", urls[0], "S-made")])
        self.assertEqual((fake.updates, fake.creates), ([], []))
        self.assertIn("moved-into-section=1", out)
        self.assertIn(f"{urls[2]} (another column filled in)", out)

    def test_tasks_filed_in_a_section_stay_there(self):
        url = "https://a.lsa.umich.edu/"
        fake = FakeAsana(inventory=[rse_site("I1", url)],
                         wordpress=[ds_board_task("W1", url, url=url, section="Group A")],
                         wp_fields=DS_FIELDS)
        out = self.run_ds(fake)
        self.assertEqual((fake.sections_made, fake.moves), ([], []))
        self.assertIn("in sections someone picked and stay there ('Group A': 1)", out)

    def test_tasks_someone_worked_on_stay_where_they_are(self):
        url = "https://a.lsa.umich.edu/"
        signs = [("assigned", {"assignee": {"gid": "U1"}}),
                 ("has a due date", {"due_on": "2026-12-10"}),
                 ("has a due date", {"due_at": "2026-12-10T17:00:00.000Z"}),
                 ("has a start date", {"start_on": "2026-12-01"}),
                 ("has a description", {"notes": "Same site as Harmonizing Change"}),
                 ("tagged", {"tags": [{"gid": "T1"}]}),
                 ("has subtasks", {"num_subtasks": 2}),
                 ("completed", {"completed": True})]
        for why, fields in signs:
            with self.subTest(fields=fields):
                fake = FakeAsana(inventory=[rse_site("I1", url)],
                                 wordpress=[ds_board_task("W1", url, url=url, **fields)],
                                 wp_fields=DS_FIELDS)
                out = self.run_ds(fake)
                self.assertEqual((fake.sections_made, fake.moves), ([], []))
                self.assertIn(f"{url} ({why})", out)

    def test_task_fields_that_show_hand_work_are_asked_for(self):
        fake = FakeAsana(inventory=[], wordpress=[], wp_fields=DS_FIELDS)
        self.run_ds(fake)
        self.assertEqual(fake.extra_fields[WP], mirror._HAND_WORK_FIELDS)
        for field in ("assignee", "due_on", "due_at", "notes", "tags", "num_subtasks"):
            self.assertIn(field, mirror._HAND_WORK_FIELDS.split(","))
        plain = FakeAsana(inventory=[], wordpress=[])
        run_mirror(plain)  # no new-task section: nothing can move
        self.assertEqual(plain.extra_fields[WP], "")

    def test_an_untouched_task_still_outside_the_section_moves_on_a_later_run(self):
        # The section is there already (a move may have failed last time).
        url = "https://a.lsa.umich.edu/"
        fake = FakeAsana(inventory=[rse_site("I1", url)],
                         wordpress=[ds_board_task("W1", url, url=url)], wp_fields=DS_FIELDS)
        self.run_ds(fake, section="Intake")
        self.assertEqual(fake.sections_made, [])
        self.assertEqual(fake.moves, [("W1", url, "S-intake")])

    def test_tasks_already_in_the_section_are_left_alone(self):
        url = "https://a.lsa.umich.edu/"
        fake = FakeAsana(inventory=[rse_site("I1", url)],
                         wordpress=[ds_board_task("W1", url, url=url, section="Intake")],
                         wp_fields=DS_FIELDS)
        out = self.run_ds(fake, section="intake")
        self.assertEqual((fake.sections_made, fake.moves), ([], []))
        self.assertNotIn("stay there", out)

    def test_a_move_that_doesnt_go_through_is_reported(self):
        class OneMoveFails(FakeAsana):
            def batch_move_tasks(self, moves):
                super().batch_move_tasks(moves)
                return len(moves) - 1

        urls = ["https://a.lsa.umich.edu/", "https://b.lsa.umich.edu/"]
        fake = OneMoveFails(
            inventory=[rse_site("I1", urls[0]), rse_site("I2", urls[1]),
                       rse_site("I3", "https://new.lsa.umich.edu/")],
            wordpress=[ds_board_task(f"W{i}", u, url=u) for i, u in enumerate(urls)],
            wp_fields=DS_FIELDS)
        with self.assertRaises(mirror.MirrorStop) as stop:
            self.run_ds(fake)
        self.assertIn("1 of 2 task(s) didn't move", str(stop.exception))
        self.assertIn("next run tries again", str(stop.exception))
        self.assertEqual(len(fake.creates), 1)  # the new site was still made

    def test_dry_run_only_previews_the_section(self):
        fake = FakeAsana(inventory=[rse_site("I1", "https://rse.lsa.umich.edu/")],
                         wordpress=[], wp_fields=DS_FIELDS, dry_run=True)
        out = self.run_ds(fake)
        self.assertIn("not there yet; made when first needed", out)
        self.assertEqual(len(fake.creates), 1)

    def test_live_run_stops_before_making_tasks_when_the_section_cant_be_made(self):
        class NoSection(FakeAsana):
            def create_section(self, project_gid, name):
                return None

        fake = NoSection(inventory=[rse_site("I1", "https://rse.lsa.umich.edu/")],
                         wordpress=[], wp_fields=DS_FIELDS)
        with self.assertRaises(mirror.MirrorStop):
            self.run_ds(fake)
        self.assertEqual((fake.creates, fake.moves), ([], []))


class NewTaskTypeTest(unittest.TestCase):
    """An entry can make its new tasks another Asana task type (Infra: milestones)."""

    MILESTONES = {"section": "WordPress", "project_gid": WP, "new_task_section": "",
                  "new_task_type": "milestone"}

    def make_fake(self):
        # a.lsa is already in the project as a plain task with an old target,
        # c.lsa as a milestone with an old page count; b.lsa is missing.
        return FakeAsana(
            inventory=[inventory_task("I1", "https://a.lsa.umich.edu/", target=97.5, pages=12),
                       inventory_task("I2", "https://b.lsa.umich.edu/", target=90, pages=3),
                       inventory_task("I3", "https://c.lsa.umich.edu/", target=88, pages=4)],
            wordpress=[{**wordpress_task("W1", "https://a.lsa.umich.edu/", target=80, pages=12),
                        "resource_subtype": "default_task"},
                       {**wordpress_task("W2", "https://c.lsa.umich.edu/", target=88, pages=3),
                        "resource_subtype": "milestone"}])

    def test_missing_sites_are_made_as_milestones(self):
        fake = self.make_fake()
        out = run_mirror(fake, entry=self.MILESTONES)
        self.assertEqual(fake.created_as, [("https://b.lsa.umich.edu/", "milestone")])
        self.assertIn("+ https://b.lsa.umich.edu/  [milestone; ", out)
        # Counts what's on the board before this run's milestone is made.
        self.assertIn("new tasks are made as milestones (1 of the 2 already in the project are)",
                      out)

    def test_tasks_already_there_keep_their_type(self):
        fake = self.make_fake()
        run_mirror(fake, entry=self.MILESTONES)
        # The plain task and the milestone each get only their changed
        # number, never a change of type.
        self.assertEqual(fake.updates, [("W1", ANY, {"custom_fields": {"F-wp-target": 97.5}}),
                                        ("W2", ANY, {"custom_fields": {"F-wp-pages": 4}})])

    def test_milestones_go_in_the_new_task_section_when_one_is_set(self):
        fake = self.make_fake()
        run_mirror(fake, entry={**self.MILESTONES, "new_task_section": "Intake"})
        self.assertEqual([(name, section) for _project, name, _fields, section in fake.creates],
                         [("https://b.lsa.umich.edu/", "S-intake")])
        self.assertEqual(fake.created_as, [("https://b.lsa.umich.edu/", "milestone")])

    def test_other_entries_make_plain_tasks(self):
        fake = self.make_fake()
        out = run_mirror(fake)
        self.assertEqual(fake.created_as, [("https://b.lsa.umich.edu/", None)])
        self.assertNotIn("milestone", out)


class MirrorConfigTest(unittest.TestCase):
    def test_each_mirror_reads_its_own_repo_variable(self):
        expected = {"WordPress": ("WORDPRESS_SITES_ASANA_BOARD", "1220680644704927"),
                    "Courses Site": ("WP_COURSES_ASANA_BOARD", "1220680385205060"),
                    "Infrastructure": ("INFRA_CPANEL_OPENSHIFT", "1217881743396130"),
                    "DS/RSE": ("DS_RSE_ASANA_BOARD", "1221135212959601")}
        got = {mirror.mirror_name(m): m["project_gid"] for m in config.SECTION_MIRRORS}
        self.assertEqual(set(got), set(expected))
        for name, (variable, fallback) in expected.items():
            with self.subTest(mirror=name):
                self.assertEqual(got[name], os.environ.get(variable) or fallback)

    def test_every_mirrored_section_is_one_the_inventory_sync_fills(self):
        routed = {s["name"] for s in config.SECTIONS}
        for m in config.SECTION_MIRRORS:
            if m.get("section"):
                with self.subTest(section=m["section"]):
                    self.assertIn(m["section"], routed)

    def test_ds_rse_mirror_picks_the_ds_rse_tags(self):
        ds_rse = next(m for m in config.SECTION_MIRRORS if mirror.mirror_name(m) == "DS/RSE")
        self.assertEqual(sorted(ds_rse["tags"]), ["omeka", "rse", "wp-digitalscholarship"])
        self.assertNotIn("section", ds_rse)

    def test_new_ds_rse_tasks_go_to_the_uncategorized_section(self):
        ds_rse = next(m for m in config.SECTION_MIRRORS if mirror.mirror_name(m) == "DS/RSE")
        self.assertEqual(ds_rse["new_task_section"],
                         (os.environ.get("DS_RSE_MIRROR_SECTION") or "").strip()
                         or "Uncategorized sites (Siteimprove)")

    def test_only_the_infrastructure_board_gets_milestones(self):
        types = {mirror.mirror_name(m): m.get("new_task_type") for m in config.SECTION_MIRRORS}
        self.assertEqual(types, {"WordPress": None, "Courses Site": None,
                                 "Infrastructure": "milestone", "DS/RSE": None})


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
                     "memberships": [{"project": "P", "section": "S"}]}}]},
            safe_to_repeat=False)

    def test_creates_milestones_when_asked(self):
        client = AsanaClient("token", dry_run=False, write_delay=0)
        reply = {"data": [{"status_code": 201}]}
        with patch.object(client, "_request", return_value=reply) as request, \
                redirect_stdout(io.StringIO()):
            created = client.batch_create_tasks("P", [("https://b.lsa.umich.edu/", {"F": 1})],
                                                "S", resource_subtype="milestone")
        self.assertEqual(created, 1)
        # Type and section go in the same create action.
        self.assertEqual(request.call_args.args[2]["actions"][0]["data"],
                         {"name": "https://b.lsa.umich.edu/", "projects": ["P"],
                          "resource_subtype": "milestone", "custom_fields": {"F": 1},
                          "memberships": [{"project": "P", "section": "S"}]})

    def test_moves_tasks_through_the_batch_api(self):
        client = AsanaClient("token", dry_run=False, write_delay=0)
        reply = {"data": [{"status_code": 200}]}
        with patch.object(client, "_request", return_value=reply) as request, \
                redirect_stdout(io.StringIO()):
            moved = client.batch_move_tasks([("T1", "https://b.lsa.umich.edu/", "S")])
        self.assertEqual(moved, 1)
        request.assert_called_once_with("POST", "/batch", {"actions": [{
            "relative_path": "/sections/S/addTask", "method": "post", "data": {"task": "T1"}}]},
            safe_to_repeat=True)

    def test_dry_run_sends_nothing(self):
        client = AsanaClient("token", dry_run=True, write_delay=0)
        with patch.object(client, "_request") as request, redirect_stdout(io.StringIO()):
            self.assertEqual(client.batch_create_tasks("P", [("https://b.lsa.umich.edu/", {})]), 1)
        request.assert_not_called()

    def send(self, call, replies):
        """Run call(client) with _request answering replies in turn; returns
        (result, the actions of each POST /batch, what went to stderr)."""
        client = AsanaClient("token", dry_run=False, write_delay=0)
        with patch.object(client, "_request", side_effect=replies) as request, \
                patch("asana_sync.asana_client.time.sleep"), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
            result = call(client)
        sent = [[a["data"] for a in c.args[2]["actions"]] for c in request.call_args_list]
        return result, sent, err.getvalue()

    def test_moves_that_hit_a_server_error_are_tried_again(self):
        moved, sent, _err = self.send(
            lambda c: c.batch_move_tasks([("T1", "a", "S"), ("T2", "b", "S")]),
            [{"data": [{"status_code": 200}, {"status_code": 503}]},
             {"data": [{"status_code": 200}]}])
        self.assertEqual(moved, 2)
        self.assertEqual(sent, [[{"task": "T1"}, {"task": "T2"}], [{"task": "T2"}]])

    def test_moves_still_failing_after_two_retries_are_reported(self):
        moved, sent, err = self.send(lambda c: c.batch_move_tasks([("T1", "a", "S")]),
                                     [{"data": [{"status_code": 503}]}] * 3)
        self.assertEqual((moved, len(sent)), (0, 3))
        self.assertIn("! batch item failed (503) for 'a'", err)

    def test_rate_limited_actions_are_sent_again_in_every_kind_of_batch(self):
        # A 429 means Asana didn't act on the action, so even a create is safe.
        batches = {
            "updates": lambda c: c.batch_update_tasks([("T1", "a", {}), ("T2", "b", {})]),
            "creates": lambda c: c.batch_create_tasks("P", [("a", {}), ("b", {})]),
            "moves": lambda c: c.batch_move_tasks([("T1", "a", "S"), ("T2", "b", "S")]),
        }
        for kind, call in batches.items():
            with self.subTest(batch=kind):
                done, sent, _err = self.send(
                    call, [{"data": [{"status_code": 200}, {"status_code": 429}]},
                           {"data": [{"status_code": 200}]}])
                self.assertEqual(done, 2)
                self.assertEqual(len(sent), 2)
                self.assertEqual(sent[1], sent[0][1:])  # only the rate-limited one again

    def test_a_rate_limited_action_gets_three_more_tries(self):
        created, sent, err = self.send(lambda c: c.batch_create_tasks("P", [("a", {})]),
                                       [{"data": [{"status_code": 429}]}] * 4)
        self.assertEqual((created, len(sent)), (0, 4))
        self.assertIn("! batch item failed (429) for 'a'", err)

    def test_a_rate_limited_action_waits_as_long_as_asana_asks(self):
        client = AsanaClient("token", dry_run=False, write_delay=0)
        limited = {"status_code": 429, "headers": {"Retry-After": "30"}}
        with patch.object(client, "_request",
                          side_effect=[{"data": [limited]}, {"data": [{"status_code": 200}]}]), \
                patch("asana_sync.asana_client.time.sleep") as sleep, \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(client.batch_update_tasks([("T1", "a", {})]), 1)
        sleep.assert_called_once_with(30.0)

    def test_a_move_asana_refuses_is_not_tried_again(self):
        moved, sent, err = self.send(lambda c: c.batch_move_tasks([("T1", "a", "S")]),
                                     [{"data": [{"status_code": 403}]}])
        self.assertEqual((moved, len(sent)), (0, 1))
        self.assertIn("! batch item failed (403) for 'a'", err)

    def test_a_create_is_never_sent_twice(self):
        # A create that failed with a server error may still have gone through.
        created, sent, err = self.send(lambda c: c.batch_create_tasks("P", [("a", {})]),
                                       [{"data": [{"status_code": 503}]}])
        self.assertEqual((created, len(sent)), (0, 1))
        self.assertIn("! batch item failed (503) for 'a'", err)

    def test_an_action_with_no_status_back_counts_as_failed(self):
        updated, _sent, err = self.send(
            lambda c: c.batch_update_tasks([("T1", "a", {}), ("T2", "b", {})]),
            [{"data": [{"status_code": 200}]}])
        self.assertEqual(updated, 1)
        self.assertIn("! batch item failed (None) for 'b'", err)

    def test_task_list_asks_for_the_fields_the_mirror_reads(self):
        client = AsanaClient("token", dry_run=False, write_delay=0)
        with patch.object(client, "_paginate", return_value=[]) as paginate:
            client.list_tasks("P")
            client.list_tasks("P", extra_fields="assignee,due_on")
        plain, extra = (c.args[1]["opt_fields"].split(",") for c in paginate.call_args_list)
        self.assertIn("memberships.project.gid", plain)
        # The task type, which the log's count of milestones already on a board reads.
        self.assertIn("resource_subtype", plain)
        self.assertNotIn("assignee", plain)
        self.assertEqual(extra[-2:], ["assignee", "due_on"])


def http_error(code):
    return urllib.error.HTTPError("https://app.asana.com/api/1.0/x", code, "error", {},
                                  io.BytesIO(b'{"errors": []}'))


def http_reply(payload):
    return io.BytesIO(json.dumps(payload).encode())


class RetryPolicyTest(unittest.TestCase):
    """What gets sent again after an error, checked where requests leave the
    client (urlopen), so a retry anywhere on the way out is counted."""

    def send(self, call, answers):
        """(what call returned or the AsanaError it raised, requests sent)."""
        client = AsanaClient("token", dry_run=False, write_delay=0)
        with patch("asana_sync.asana_client.urllib.request.urlopen",
                   side_effect=answers) as urlopen, \
                patch("asana_sync.asana_client.time.sleep"), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            try:
                result = call(client)
            except AsanaError as exc:
                result = exc
        return result, urlopen.call_count

    def test_creates_are_not_sent_again_after_a_server_error(self):
        creates = {
            "batch of tasks": lambda c: c.batch_create_tasks("P", [("https://a.lsa.umich.edu/", {})]),
            "task": lambda c: c.create_task("P", "https://a.lsa.umich.edu/", {}, None, None),
            "section": lambda c: c.create_section("P", "Uncategorized sites (Siteimprove)"),
            "field": lambda c: c.create_text_field("W", "P", "public url"),
        }
        for what, call in creates.items():
            for code in (500, 502, 503, 504):
                with self.subTest(create=what, status=code):
                    result, sent = self.send(call, [http_error(code), http_reply({"data": {}})])
                    self.assertEqual(sent, 1)
                    self.assertIsInstance(result, AsanaError)
                    self.assertIn("Not sent again", str(result))

    def test_a_create_turned_away_by_the_rate_limit_is_sent_again(self):
        # A 429 means Asana didn't act on the request, so it can't double up.
        result, sent = self.send(lambda c: c.batch_create_tasks("P", [("x", {})]),
                                 [http_error(429), http_reply({"data": [{"status_code": 201}]})])
        self.assertEqual((result, sent), (1, 2))

    def test_requests_safe_to_repeat_are_sent_again_after_a_server_error(self):
        ok = {"data": [{"status_code": 200}]}
        safe = {
            "task list": (lambda c: c.list_tasks("P"), {"data": []}, []),
            "batch of updates": (lambda c: c.batch_update_tasks([("T1", "a", {})]), ok, 1),
            "batch of moves": (lambda c: c.batch_move_tasks([("T1", "a", "S")]), ok, 1),
            "field update": (lambda c: c.update_task_fields("T1", "a", {"F": 1}), {"data": {}},
                             None),
        }
        for what, (call, payload, expected) in safe.items():
            with self.subTest(request=what):
                result, sent = self.send(call, [http_error(503), http_reply(payload)])
                self.assertEqual((result, sent), (expected, 2))

    def test_a_refused_request_is_never_sent_again(self):
        result, sent = self.send(lambda c: c.batch_move_tasks([("T1", "a", "S")]),
                                 [http_error(403), http_reply({"data": []})])
        self.assertEqual(sent, 1)
        self.assertIsInstance(result, AsanaError)


if __name__ == "__main__":
    unittest.main()
