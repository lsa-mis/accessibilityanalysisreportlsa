"""Checks for how the Asana inventory sync picks a board section from Siteimprove tags."""

import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from asana_sync import config, sync
from asana_sync.siteimprove_source import Site

INFRA_URL = "https://infra.lsa.umich.edu"


def site(*labels, url="https://example.lsa.umich.edu/", name="Example site"):
    return Site(site_id="1", name=name, url=url, target_percentage=None, score=None,
                pages=None, tags=[f"tag:{label}" for label in labels])


class SectionRoutingTest(unittest.TestCase):
    def test_infrastructure_sites_get_their_own_section(self):
        for labels in [("LSA", "Infrastructure"),
                       ("LSA", "cPanel", "Infrastructure"),
                       ("LSA", "Infrastructure", "OpenShift")]:
            with self.subTest(labels=labels):
                self.assertEqual(sync.section_for(site(*labels)), "Infrastructure")

    def test_infrastructure_comes_before_platform_sections(self):
        for labels in [("LSA", "WP", "WP-Sites", "Infrastructure"),
                       ("LSA", "WP", "WP-Courses", "Infrastructure"),
                       ("LSA", "AEM", "Infrastructure")]:
            with self.subTest(labels=labels):
                self.assertEqual(sync.section_for(site(*labels)), "Infrastructure")

    def test_rse_still_wins_over_infrastructure(self):
        self.assertEqual(sync.section_for(site("LSA", "RSE", "Infrastructure")), "RSE")

    def test_other_sites_route_as_before(self):
        cases = {
            ("LSA", "WP", "WP-Courses"): "Courses Site",
            ("LSA", "WP", "WP-Sites"): "WordPress",
            ("LSA", "AEM"): "AEM",
            # A hosting tag on its own doesn't pick a section; only Infrastructure does.
            ("LSA", "cPanel"): config.FALLBACK_SECTION,
            ("LSA",): config.FALLBACK_SECTION,
        }
        for labels, want in cases.items():
            with self.subTest(labels=labels):
                self.assertEqual(sync.section_for(site(*labels)), want)


class FakeAsana:
    """Stands in for AsanaClient: a board with only an Uncategorized section
    and one existing task for the Infrastructure site."""

    def __init__(self, token, dry_run, write_delay=0.0):
        self.dry_run = dry_run
        self.write_count = 0
        self.created_sections = []
        self.moves = []

    def resolve_project(self, **_kwargs):
        return {"gid": "P", "name": "Inventory", "workspace": {"gid": "W"}}

    def custom_field_map(self, _project_gid):
        return {}

    def section_map(self, _project_gid):
        return {"Uncategorized": "S-uncategorized"}

    def create_section(self, _project_gid, name):
        self.created_sections.append(name)
        return None if self.dry_run else f"S-{name}"

    def list_tasks(self, _project_gid):
        return [{"gid": "T1", "name": INFRA_URL, "resource_subtype": "milestone",
                 "completed": False, "custom_fields": [],
                 "memberships": [{"section": {"gid": "S-uncategorized",
                                              "name": "Uncategorized"}}]}]

    def batch_update_tasks(self, updates):
        return len(updates)

    def batch_move_tasks(self, moves):
        self.moves.extend(moves)
        return len(moves)

    def create_task(self, *_args, **_kwargs):
        raise AssertionError("the site already has a task; nothing should be created")


class InfrastructureSectionRunTest(unittest.TestCase):
    """The whole inventory sync against FakeAsana: the existing Infrastructure
    task sitting in Uncategorized is moved into the new section."""

    def run_sync(self, dry_run):
        made = {}

        def make_client(*args, **kwargs):
            made["client"] = FakeAsana(*args, **kwargs)
            return made["client"]

        sites = [site("LSA", "Infrastructure", url=INFRA_URL, name="Infra site")]
        with patch.object(sync, "AsanaClient", make_client), \
                patch.object(sync, "load_sites", return_value=sites), \
                patch.multiple(config, DRY_RUN=dry_run, TAG_OVERLAY_FROM_CSV=False,
                               CREATE_MISSING_FIELDS=False, UPDATE_EXISTING=True,
                               ASANA_PROJECT_GID="P"), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            sync.main()
        return made["client"]

    def test_dry_run_previews_the_move_into_the_new_section(self):
        client = self.run_sync(dry_run=True)
        self.assertEqual(client.created_sections, ["Infrastructure"])
        self.assertEqual(client.moves, [("T1", "Infra site", "DRY_RUN_NEW_SECTION")])

    def test_live_run_moves_the_task_into_the_real_section(self):
        client = self.run_sync(dry_run=False)
        self.assertEqual(client.created_sections, ["Infrastructure"])
        self.assertEqual(client.moves, [("T1", "Infra site", "S-Infrastructure")])


if __name__ == "__main__":
    unittest.main()
