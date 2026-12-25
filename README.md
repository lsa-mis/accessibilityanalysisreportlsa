# LSA Accessibility Data and Automations

Data pipeline, live dashboards and Asana automations for LSA's web-accessibility program (ADA Title II, deadline April 24, 2027). Each day the repo pulls the latest Siteimprove results, publishes an encrypted dashboard to GitHub Pages, and updates the team's Asana boards.

**Dashboard:** <https://lsa-mis.github.io/accessibilityanalysisreportlsa/dashboard/> (shared password). It has a live snapshot and a *Progress over time* page (`dashboard/progress.html`).

## What runs when

```
Daily 02:00 Detroit   Refresh Siteimprove data (start time is best effort)
   ├─ commits the latest snapshot, dated history and run status
   ├─ deploys the dashboard to GitHub Pages
   └─ then Sync Siteimprove → Asana
        ├─ inventory board: Siteimprove columns, sections, new tasks
        └─ team boards: WordPress, Courses Site, Infrastructure, DS/RSE

Mondays 09:00 Detroit  Site tags reminder
   └─ opens an issue when the site export was last imported over 30 days ago; closes it after the next import
```

The refresh, the Pages deploy and Asana writes run only on `main`. Don't run live workflows to test a branch.

## What's where

| Path | Contents |
| --- | --- |
| `data.html`, `progress.html` and their `.js` / `.css` | The live snapshot and Progress over time pages (`index.html` is the unpublished narrative report) |
| `data/` | Latest snapshot (`sites.json`, `rules.json`), dated `history/`, `site-tags.csv`, `site-departments.csv` |
| `scripts/` | Siteimprove fetch, history archive and publish, site-tags import and reminder |
| `asana_sync/` | Inventory board sync (`sync.py`) and team-board mirrors (`section_mirror.py`) |
| `.github/workflows/` | Refresh, Asana sync, Pages deploy, site-tags reminder, Siteimprove API diagnostic |
| `docs/` | The detail behind each section below |
| `source-data/` | Original analysis spreadsheets |

## Siteimprove data

The refresh reads Siteimprove's existing results (it never asks for a recrawl) and writes `data/sites.json` and `data/rules.json`. A site with no target % in Siteimprove yet gets an estimate: the median of the 50 sites with the closest score, marked *(estimate)*. Credentials are the repo secrets `SITEIMPROVE_EMAIL` and `SITEIMPROVE_API_KEY`. If the key is ever exposed, rotate it in Siteimprove (Settings → API users) and update the secret. More: [docs/development.md](docs/development.md).

## Site tags

Tags come only from `data/site-tags.csv`, an export of the site labels set in Siteimprove (the API can't read them). Refresh it monthly, or whenever tagging changes:

1. In Siteimprove, choose **Settings → Sites → Export**. Clear any search or filter first.
2. Run `python3 scripts/update_site_tags.py ~/Downloads/sites.csv --pr` and merge the pull request it opens. If nothing changed in Siteimprove, the pull request only records the check (`data/site-tags-checked.json`), which is what the reminder counts from.

**Never commit the raw export.** It names every user with access to each site, and this repository is public. The script removes those names. More: [docs/site-tags.md](docs/site-tags.md).

## Progress over time

`progress.html` compares any two saved dates for leadership and department reporting, in Overview, Departments, Sites and Issues tabs with CSV exports. Each date uses its own reliable data; missing data stays unknown, never zero. A site is *ready for manual testing* at a confirmed target of 93% for LSA AEM sites and 98% for every other platform. Departments come from `data/site-departments.csv`. More: [docs/progress-reporting.md](docs/progress-reporting.md). Publishing and encryption: [docs/publishing.md](docs/publishing.md).

## Asana

After each successful refresh, `.github/workflows/sync-asana.yml` updates Asana with the `ASANA_TOKEN` secret. It can also be run by hand (Actions → **Sync Siteimprove → Asana**, with a *Dry run* checkbox). Every run logs each change it makes or would make. More: [docs/asana-sync.md](docs/asana-sync.md).

**Inventory board** (*AEM, Sites, Gateway-2FA LSA Websites Inventory*), `python -m asana_sync.sync`:

- Updates each site's Siteimprove columns (Target %, Number of Pages, 98% remediation, Added to Siteimprove, tags). Sets Accessibility Project Status to Archived, Private or Scan inProgress when that applies; statuses people set are left alone.
- Creates a task, in its platform section, for each site not yet on the board. Sites tagged **Infrastructure** go in their own *Infrastructure* section.
- Writes only when the repo variable `DRY_RUN` is `false`.

**Team boards**, `python -m asana_sync.section_mirror`:

| Inventory board tasks | Team board (repo variable) |
| --- | --- |
| WordPress section | `WORDPRESS_SITES_ASANA_BOARD` |
| Courses Site section | `WP_COURSES_ASANA_BOARD` |
| Infrastructure section | `INFRA_CPANEL_OPENSHIFT` |
| Tagged RSE, WP-DigitalScholarship or Omeka | `DS_RSE_ASANA_BOARD` |

- Tasks are matched by URL, in the task name or a URL column (on DS/RSE, `public url`).
- On a task that's already there, only **Siteimprove Target %** and **Number of Pages** are written. Every other column is left alone. Any board task whose URL is an inventory site gets those two numbers.
- A site missing from the board gets a new task. On Infrastructure, it's a milestone. On DS/RSE, new tasks go in **Uncategorized sites (Siteimprove)**, which is made when first needed. Tasks the mirror made earlier move there too, but only while nobody has filed or worked on them.
- Never deletes, completes or renames tasks, and never writes to the inventory board. A problem with one board doesn't stop the others.
- Writes only when the repo variable `MIRROR_DRY_RUN` is `false`, or from a manual run with *Dry run* unchecked.

**Retries:** a failed request is sent again only when that can't do anything twice. Creates are never resent after a server error, so a hiccup can't make duplicate tasks.

## Recent changes (December 2026)

- [#28](https://github.com/lsa-mis/accessibilityanalysisreportlsa/pull/28): Infrastructure-tagged sites get their own section on the inventory board.
- [#29](https://github.com/lsa-mis/accessibilityanalysisreportlsa/pull/29): the refresh waits up to 5 minutes for slow Siteimprove responses.
- [#30](https://github.com/lsa-mis/accessibilityanalysisreportlsa/pull/30): the WordPress section is mirrored to the WordPress board.
- [#31](https://github.com/lsa-mis/accessibilityanalysisreportlsa/pull/31): the Courses Site and Infrastructure sections are mirrored to their team boards, and one failing board no longer stops the others.
- [#32](https://github.com/lsa-mis/accessibilityanalysisreportlsa/pull/32): DS/RSE-tagged sites are mirrored to the DS/RSE board, and the old DS/RSE sync is retired.
- [#33](https://github.com/lsa-mis/accessibilityanalysisreportlsa/pull/33): every team-board task for an inventory site gets its two numbers; DS/RSE matches on `public url`.
- [#34](https://github.com/lsa-mis/accessibilityanalysisreportlsa/pull/34): new DS/RSE tasks go in *Uncategorized sites (Siteimprove)*, failed moves are retried, and creates are never resent. The details in this README moved to `docs/`.
- [#35](https://github.com/lsa-mis/accessibilityanalysisreportlsa/pull/35): sites missing from the Infrastructure board are added as milestones, not plain tasks.

## Run and test locally

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r scripts/requirements.txt
set -a; source .env; set +a                    # .env (gitignored): SITEIMPROVE_EMAIL, SITEIMPROVE_API_KEY
python scripts/fetch_siteimprove.py            # writes data/sites.json and data/rules.json
python3 -m http.server 8000 --bind 127.0.0.1   # then open http://127.0.0.1:8000/data.html
ASANA_TOKEN=… DRY_RUN=true python -m asana_sync.sync
ASANA_TOKEN=… DRY_RUN=true python -m asana_sync.section_mirror
python3 -m unittest discover -s tests -p 'test_*.py'
node --test tests/*.test.js
```

Repository layout, scheduled-run setup, browser checks and the Siteimprove API diagnostic: [docs/development.md](docs/development.md).
