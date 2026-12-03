# LSA Accessibility Data and Automations

Data pipeline, live dashboards, and workflow automations for LSA's web-accessibility program (ADA Title II, deadline April 24, 2027). The refresh workflow schedules Siteimprove collection daily at 2 a.m. America/Detroit, publishes encrypted data to GitHub Pages, and chains successful refreshes to the team's Asana board. Workflow changes on a staging branch do not change production until integrated into `main`.

## Structure

```
index.html            Narrative accessibility report (not published for now; the Pages root redirects to data.html)
data.html             Live snapshot page (markup only): Overview, Common problems,
                      Ready for manual testing and All sites tabs
dashboard.js          Live snapshot logic: password gate, filters, tabs, site table, exports
dashboard.css         Shared page components (cards, tabs content, problem views)
site-shell.css        Shared look for both pages: colour tokens (WCAG AAA checked), header, tabs, buttons
site-search.js        Ctrl+K / Cmd+K site search used on both pages
site-panel.js         Accessible side panel (site details, share/export)
problems-core.js      Common problems maths: per-site rule counts, audiences, training brief
rule-guidance.js      DRAFT who-fixes-it / how-to-fix guidance per Siteimprove rule, for team review
progress.html         Progress over time page: Overview, Departments, Sites and Issues tabs, calendar date picker
progress-core.js      Shared comparison, eligibility, and metric definitions
progress-client.js    Shared encrypted-data reader and progress-page password gate
progress-page.js      Progress page controls, tables, and exports
progress-widget.js    Live-dashboard historical comparison widget
progress.css          Progress page and print styles
favicon.svg           Shared favicon for both pages
data/
  sites.json          Per-site snapshot written by the fetch (consumed by both pages + Asana sync):
                      scores, target % (estimated when Siteimprove has none), pages scanned, scan status
  rules.json          Cross-site rule rollups (global + per-tag). Global rows also list
                      "sites": [[site_id, occurrences, pages], ...] for the Common problems tab
  site-tags.csv       Admin site labels exported from the Siteimprove UI
  site-departments.csv Maintained primary-department assignments
  departments.json    Validated mapping generated from the department CSV
  history/            Compact immutable gzip observations (per-site scores, counts and
                      occurrences of each Siteimprove rule) and date/trend index
  refresh-status.json Last publication attempt (separate from last-good data)
scripts/
  fetch_siteimprove.py   Pulls per-site accessibility data from the Siteimprove API
  progress_history.py    Validates history/mapping; imports Git snapshots
  publish_progress.py   Publishes data and merged history atomically
  update_site_tags.py    Turns a Siteimprove site export into data/site-tags.csv:
                         strips user names, checks it, opens the pull request
  check_site_tags_age.py Opens / closes the reminder issue when site-tags.csv is stale
asana_sync/           Siteimprove → Asana board sync (fields, sections, task creation)
source-data/          Original analysis spreadsheets (manual exports)
.github/workflows/
  fetch-siteimprove.yml  Refresh data — daily 02:00 Detroit + manual
  sync-asana.yml         Chained to the refresh via workflow_run + manual
  pages.yml              Deploys the site on every push to main
  site-tags-reminder.yml Mondays: reminds the team when site-tags.csv is over 30 days old
```

The Issues comparison uses the selected start and end snapshots, not necessarily
the latest snapshot. Its occurrence columns and CSV identify both dates; changes
use each date's own sites with reliable per-issue counts. The start total stays
fixed when the end date changes; differing site coverage is explicitly flagged.

## Automation flow

```
Daily 02:00 Detroit  Refresh Siteimprove data (best-effort start)
   ├─ validates and commits latest snapshots + dated history + status
   ├─ triggers Pages deploy (dashboard goes live)
   └─ workflow_run → Sync Siteimprove → Asana
        └─ updates fields / sections, creates missing tasks

Mondays 09:00 Detroit  Site tags reminder
   └─ opens one issue when data/site-tags.csv is over 30 days old; closes it after an update
```

## Site tags (CSV-driven)

Tags are sourced **exclusively** from `data/site-tags.csv` — an export of the admin-configured site labels in Siteimprove. No heuristic / URL-derived tags are emitted; if the CSV doesn't list a site, that row simply has no tags.

### Update flow

1. In Siteimprove → **Settings → Sites** → **Export** (CSV). Clear any search or filter first so the export lists every site.
2. Run the import script on the downloaded file:

   ```bash
   python3 scripts/update_site_tags.py ~/Downloads/sites.csv --pr
   ```

   It checks the export, removes the user names, prints what changed, and opens a pull request cut from the latest `main`. Your local checkout is not touched. `--pr` needs the GitHub CLI (`gh`), signed in.
3. Review and merge the pull request.
4. Tags take effect at the **next data refresh** — the daily fetch reads the committed CSV, or trigger **Actions → Refresh Siteimprove data → Run workflow** on `main` to apply immediately (also refreshes scores and re-runs the Asana sync).

**Never commit the raw export.** It names every user with access to each site, and this repository is public. The script swaps the "Users with access" column for the placeholder text Siteimprove printed in earlier exports, and blanks any column it does not recognise (`PUBLISHABLE` in the script lists the columns kept as exported). Every other byte of the export is preserved. Delete the downloaded file once the update is merged.

What the script does:

- **Checks the file.** It must be the per-site export (not the tag-summary report) with one row per site ID. It stops when more than 20% of the current sites are missing or more than 10% of sites have no tags, which usually means a filtered export. `--force` overrides those two limits.
- **Summarises the change** against the current file: sites added and removed, retagged sites, sites per tag, URL changes, sites with no tags, and sites Siteimprove re-created under a new ID. The summary becomes the pull request description, because GitHub cannot show a diff for this UTF-16 file.
- **Opens the pull request**, unless an earlier site-tags pull request is still open.

Other modes: with no flag the script only previews the summary and writes nothing. `--write` replaces the local `data/site-tags.csv` without committing, for example to try a local fetch.

The readers of this file match columns case-insensitively: `site_id` (preferred match key), `url` (fallback), `site_name` or `name` (last resort), and `tags` or `labels` (comma-, pipe-, or semicolon-separated label names).

### Why CSV instead of API

Siteimprove's site labels live behind the management UI at `my2.us.siteimprove.com`, which requires session cookies. The public API token returns 302 (redirect to login) for that endpoint. Until Siteimprove exposes labels in the public v2 API or grants the API user a management scope, the CSV is the cleanest single source of truth.

### Keep the CSV fresh

`data/site-tags.csv` is a **manual snapshot** of Siteimprove's admin labels. Nothing in this repo refreshes it on its own — the public API token can't reach the management endpoint. If someone retags a site in Siteimprove and the CSV doesn't get re-exported, the dashboard won't know. A site created after the last export has no tags, and if the API does not return it either, it is missing from the dashboard until the next export.

**Recommended cadence:** re-export once a month, or whenever you know the tagging changed (new department site rolled out, platform migration, restructuring of WP-Sites groups, etc.). To refresh, follow the update flow above.

**Reminder:** the **Site tags reminder** workflow (`.github/workflows/site-tags-reminder.yml`) checks every Monday at 9 a.m. Detroit. When the file is more than 30 days old it opens one issue titled "Refresh site-tags.csv …" with the steps above, and it closes that issue once an update reaches `main`. Two optional repository variables adjust it: `SITE_TAGS_MAX_AGE_DAYS` (default 30) and `SITE_TAGS_REMINDER_ASSIGNEES` (comma-separated GitHub logins to assign, so those people are notified).

**To check how stale the CSV is:**

```bash
git log -1 --format='%ar  (%ad)' --date=short -- data/site-tags.csv
# Example output:  3 weeks ago  (2026-04-15)
python3 scripts/check_site_tags_age.py --dry-run   # the check the reminder runs; changes nothing
```

The scheduled fetch at `.github/workflows/fetch-siteimprove.yml` (daily, 2 a.m. Detroit) **always reads whatever CSV is in the repo** when it runs. So a stale CSV will keep producing stale tags on every snapshot. The cron does not refresh the CSV itself.

## Running the fetch script locally

Use this to verify credentials and inspect the data shape before relying on the cron.

1. Create a virtualenv and install deps:

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r scripts/requirements.txt
   ```

2. Create a local `.env` file (gitignored) with your Siteimprove credentials:

   ```bash
   SITEIMPROVE_EMAIL=lsa-web-services-comm@umich.edu
   SITEIMPROVE_API_KEY=your-token-here
   ```

3. Export the vars and run the script:

   ```bash
   set -a; source .env; set +a
   python scripts/fetch_siteimprove.py
   ```

   The script writes `data/sites.json` and `data/rules.json` after collection succeeds and prints progress to stderr. Set `SITEIMPROVE_OUTPUT_DIR` to an isolated directory for staging collection; no API refresh is necessary to preview existing historical observations.

4. View the dashboard locally:

   ```bash
   python3 -m http.server 8000
   ```

   Then open <http://localhost:8000/data.html>.

## Configuring the scheduled run

The workflow reads credentials from repo secrets. In GitHub:

1. Settings → Secrets and variables → Actions → **New repository secret**
2. Add two secrets:
   - `SITEIMPROVE_EMAIL` — the API username (an email address)
   - `SITEIMPROVE_API_KEY` — the API token
3. Trigger a first run: Actions tab → **Refresh Siteimprove data** → **Run workflow**

The schedule is `0 2 * * *` with `timezone: America/Detroit`. GitHub Actions adjusts for daylight saving; during spring-forward the skipped 2 a.m. advances to the next valid time. Scheduled start times can be delayed; they are not completion-time guarantees. The refresh reads existing Siteimprove results and does not request recrawls. The Asana sync chains automatically after each successful refresh, daily, with its existing dry-run/write safeguards.

Refresh, Pages deployment, and chained Asana writes are guarded to `main`. Do not dispatch live workflows to validate staging changes.

## Dated progress reporting

Both pages share one header (search, Live snapshot | Progress over time) with their own tabs directly below it. The live snapshot's **Common problems** tab groups Siteimprove rules by who fixes them (content editors, designers, web developers, PDF authors), lists the sites with the most cases, and copies a training brief; its guidance text in `rule-guidance.js` is a draft for the team to edit. Site lists per problem need a `rules.json` written by the updated fetch; older files fall back to totals with a note.

The dashboard links to `progress.html` for leadership and department reporting, not editor task management. Choose any two saved dates with the calendar (only comparable snapshots can be picked; older imports are shown struck through) or use the last week/month/3 months/since-tracking-began shortcuts. The default compares the latest saved date with one month earlier, using the nearest available observation **on or before** that baseline. Missing dates are not interpolated. Multiple observations on one day are retained; the date selector uses the latest valid observation on that date.

All Progress over time tabs use each selected date's own reliable metrics and
site metadata for platform, label, and search filters (`ProgressCore.compareDates`).
Changing the other date does not change a date's totals. Overview, Departments,
Sites, supplementary measures, and exports show date-specific coverage; unavailable
metrics remain unknown, not zero. Aggregate deltas are neutral when the contributing
site sets differ. Today's department mapping applies to both dates.

A shared site-inventory summary is visible in every Progress tab: start/end
counts, net increase or decrease, and links to sites only in either date's selection.
Inventory counts include sites with running scans or missing metrics; reliable-score
coverage is shown separately. Filter/tag changes can move sites into or out of a
selection without a site being created or retired. Both CSV exports carry this context.

The Progress average-score trend also follows these filters, loading the archived
snapshots rather than using the unfiltered index averages. Its table reports
reliable-score coverage on each day, and missing values leave gaps in the line.
The live snapshot's separate portfolio-history trend remains explicitly unfiltered.
Its summary widget retains matched-cohort comparisons (`ProgressCore.compare`):
platform/label filters use later labels, or earlier labels for missing sites.
The live dashboard's status/scan filters do not redefine historical cohorts.

### Definitions and data quality

- **Headline measures:** WCAG A + AA + ARIA, with AAA, best practices, and PDF measures separate.
- **Occurrences:** detected instances. **Issue types:** failing rule/site pairs; summing them does not produce a portfolio-distinct rule count.
- **Changes by issue (Issues tab):** occurrences of each Siteimprove rule on the two dates, shown under the plain-language title from `rule-guidance.js` (rule 53, Siteimprove's "Headings are not structured", reads "Heading levels are skipped") with Siteimprove's own title beneath. Each date independently counts its sites with reliable archived per-rule data (`ProgressCore.issueChanges`), with filters applied to that date's site metadata. Unavailable data is never zero. Coverage counts and warnings accompany the table and CSV; when the site sets differ, deltas are neutral recorded-total differences, not improvements or regressions. Totals can differ from Overview if some sites lack verified per-rule counts. Level AAA is a separate filter, as on the Common problems tab. Per-rule counts exist from the November 5, 2026 observation on.
- **Net change:** later minus earlier, with before/after counts displayed. A reduction is not proof of fixes: pages, scan scope, and newly discovered issues can change.
- **Matched cohorts:** used for individual site changes, ready-line crossings, and the live snapshot's comparison widget, not to restrict Progress daily totals. Target and issue/PDF coverage may differ; each reports its denominator. Only-in-start/end filter selections include inventory and tagging changes, not remediation.
- **Reliable targets:** numeric, not estimated, no recorded data errors, and a usable scan (`ok` or the existing `stale` status). Failed/running/unknown scans and missing scores stay in the data-gap group with reasons. The existing 14-day scan-staleness classification remains visible through scan metadata; collection time is never presented as scan time.
- **Ready-line crossings:** each site is measured against its own manual-testing line: **93% for LSA AEM sites, 98% for every other platform** (`ProgressCore.readyThreshold`). Confirmed targets on both dates must cross that line; a newly observed site above 98% is not counted as a crossing. No comparable cohort means unknown, not zero.
- **Ready for manual testing:** a confirmed Title II target of at least 93% for LSA AEM sites or 98% for every other platform (`ProgressCore.ready`); it excludes estimates and unusable scans, and does not assert compliance.
- **Collection failures:** exhausted core API/network failures do not replace last-good data or create a history entry. Per-site unsupported/forbidden metrics (HTTP 403/404), and sites Siteimprove has never scanned (HTTP 400, 0 pages), remain unavailable rather than becoming zero; they do not fail the run. Rate limits, server errors and authentication failures still do, and the log names the status code and request for each failed site. Failed-attempt status is published separately where possible; observations older than 30 hours also show an overdue warning.

CSV, copyable summaries, and print reports use the same selected dates/filters and calculation logic. CSV exports escape spreadsheet formulas in text fields while preserving numerical reductions.

### Department mapping

Maintain `data/site-departments.csv` with these headers:

```csv
site_id,url,department
```

Provide a Siteimprove ID, a canonical site URL, or both, and one nonempty primary department per row. Duplicate IDs/normalized URLs are rejected. IDs take precedence, with normalized URL fallback; protocol, `www.`, and trailing slashes are ignored, but paths are case-sensitive. URLs containing query strings or fragments are rejected as ambiguous.

The supplied file intentionally has no invented assignments. Until the team provides mappings, sites appear under **Unmapped**. The latest validated mapping is applied to both comparison dates, describing current responsibility rather than historical department ownership. A refresh or backfill validates the CSV and generates `departments.json`.

### History storage, backfill, and local checks

`data/history/*.json.gz` stores immutable compact observations; `data/history/index.json` contains their actual timestamps and trend summaries. History is retained indefinitely. The collection helper prints its size and warns above 500 MiB; review repository/Pages capacity and deployment size as history grows.

Import compatible snapshots from Git without calling Siteimprove:

```bash
python3 scripts/progress_history.py --backfill
```

This command uses the available local Git history, skips incompatible/in-progress snapshots with an explicit diagnostic, deduplicates repeat imports, and preserves gaps. Collection timestamps come from snapshot metadata, not commit dates. Historical snapshots do not record successful issue/PDF endpoint collection, and some predate scan metadata; their unsupported deltas remain unavailable. New verified issue-count comparisons require observations collected with the updated pipeline. Backfill never creates fake evidence of success for those metrics.

Archive a newly collected complete snapshot:

```bash
python3 scripts/progress_history.py
```

The archive step also reads the `rules.json` written by the same collection run (matched on `generated_at`) and stores each site's occurrences per rule as `rule_occurrences`, with rule titles and levels under `rules`. A site only gets per-rule counts when its issue counts are verified and the per-rule counts add up to its per-level totals; otherwise they stay unavailable and the run logs a warning.

Observations archived before that step existed can be given their per-rule counts from the `rules.json` that the same run committed to Git:

```bash
python3 scripts/progress_history.py --backfill-rule-counts
```

An enriched observation replaces its file (the name carries a content digest); every value already archived stays as it was. Observations whose run recorded only portfolio totals per rule (before November 5, 2026) are left untouched.

Both commands accept `--data-dir` for isolated output (that directory must contain the mapping CSV, and the normal archive command also needs `sites.json`). Department data can remain empty for local previews.

Focused checks, requiring the existing Python dependencies plus `cryptography` used by the Pages encryption step:

```bash
python3 -m unittest discover -s tests -p 'test_*.py'
node --test tests/*.test.js
```

Optional Chromium integration checks use Playwright installed outside the
repository (for example in a temporary tooling directory). Install `playwright`
there and run its `playwright install chromium` command. With a loopback
preview server running, build `_site/` using the Pages workflow's asset-copy
and encryption steps with the non-production password
`staging-validation-only`, then run:

```bash
NODE_PATH=/absolute/path/to/tooling/node_modules node tests/progress-browser.cjs
NODE_PATH=/absolute/path/to/tooling/node_modules node tests/progress-issues-browser.cjs
```

`PREVIEW_URL` and `PREVIEW_PASSWORD` override the local URL and test password.
The browser check makes no Siteimprove/Asana calls and dispatches no workflows.

Run `python3 -m http.server 8000 --bind 127.0.0.1` and open `/progress.html` or `/data.html` for a local preview. Plain-data fallback is allowed only on loopback hosts after an encrypted file returns 404, never after an authentication/network failure or on a published host.

### Publication and access

The collection runs in an isolated output directory. Publication uses a fresh temporary Git worktree on latest `main`, merges immutable history, rebuilds the index, and pushes one commit; rejected pushes replay against the newest `main` without discarding concurrent history. Failures publish attempt metadata separately without changing last-good snapshots. Asana chains only successful main-branch refreshes.

The dashboard is published at <https://lsa-mis.github.io/accessibilityanalysisreportlsa/dashboard/> (live snapshot; progress at `dashboard/progress.html`). The site root and the old `data.html` / `progress.html` addresses redirect there, keeping query strings and `#tab` links.

Pages publishes both pages, their scripts and stylesheets (the explicit `cp` list in `.github/workflows/pages.yml` must include any new asset), and **encrypted** latest/history/mapping/status resources, never plaintext dashboard JSON, CSV, or gzip archives. All resources share the deployment's salt/key. Historical payloads stay gzip-compressed inside encryption and are decompressed in the browser; a modern browser supporting Web Crypto and `DecompressionStream` is required. Only selected snapshot details are loaded, not the complete archive.

The deploy waits ten seconds after uploading the site and, if it still fails, tries again after one and then two more minutes. GitHub can take up to a minute to list a new upload, and the deploy step fails with `No artifacts named "github-pages" were found` when it looks too early ([actions/deploy-pages#451](https://github.com/actions/deploy-pages/issues/451)). A run where a retry stepped in still ends green, with the failed try's error shown on the run page. If a deploy fails anyway, start a new run (Actions → **Deploy static site to GitHub Pages** → **Run workflow**) rather than re-running the failed one: a re-run uploads the site again, and the deploy stops when it finds two uploads.

The existing shared password permits portfolio-wide access; audience/department filters are not access controls. Repository access permissions are unchanged.

## Rotating the API token

If the token is ever exposed, rotate it in Siteimprove (Settings → API users), then update the `SITEIMPROVE_API_KEY` secret in GitHub. No code change needed.

## Asana sync (same repo)

The `asana_sync/` package pushes the fresh Siteimprove data to the Asana project **External LSA Websites and Applications Inventory** — updating each site's `Added to Siteimprove` / `Siteimprove Issues Remediation (98%)` / `Siteimprove Target %` fields and creating tasks (in the right platform section) for sites not yet on the board.

- **Infrastructure section:** sites tagged **Infrastructure** (cPanel, OpenShift, …) go to their own *Infrastructure* section, whatever their other tags; only RSE comes before it. The first run with this rule creates the section and moves the existing Infrastructure tasks there from *Uncategorized*. Asana adds a new section at the bottom of the board, so drag it where you want it.
- **Number of Pages:** pages Siteimprove scanned in its last crawl (the API's count, or the CSV export's *Pages crawled in last scan* when the API has none). This column was added by hand; the sync fills it but never creates it.
- **Estimated Target %:** for sites Siteimprove hasn't calculated a target for yet (it reports target score and target % as 0 while the accessibility score is real), the fetch estimates the target % as the median target % of the 50 sites with the closest accessibility score. Back-tested against ~1,500 sites with a real target, it averages about 1 point off. Estimated values carry `(estimate)` on the dashboard, `Target % (estimate)` in the task's `Siteimprove Tags` and `Siteimprove Scan inProgress` in Accessibility Project Status, and never set the 98% remediation field. A real target from Siteimprove replaces the estimate automatically.
- **Accessibility Project Status:**
  - `Archived`: a sync-created task (Source = Siteimprove API or CSV export) whose site is no longer in the Siteimprove data. The task stays open.
  - `Private`: the Siteimprove API returns the site but with no accessibility score (it can't scan it, e.g. it needs a login).
  - `Siteimprove Scan inProgress`: Siteimprove hasn't calculated a site target yet (Target % is an estimate).
  - Private and Scan inProgress are cleared once they no longer apply; Archived is never cleared automatically. The sync only replaces a blank value or one of these three, so statuses people set (In Progress, On Hold, …) and the Rails section are left alone. The options must already exist on the board. `Status (Accessibility)` is unchanged: new tasks still get `active`.

- **Chained automatically:** `.github/workflows/sync-asana.yml` runs via `workflow_run` whenever **Refresh Siteimprove data** finishes successfully on `main`. It reads `data/sites.json` directly from the checkout — the single source of truth (the fetch already folds in CSV-only sites and tags), no URLs, no Pages-deploy wait.
- **Credentials:** add an Asana Personal Access Token as the repo secret `ASANA_TOKEN` (a user/service account that can edit that project).
- **Safety:** writes are gated by the `DRY_RUN` repo variable (default `true`). Set it to `false` to let scheduled/chained runs write to the board. Manual runs (Actions → Run workflow) use the *Dry run* checkbox.
- **Tuning (optional repo variables):** `ASANA_PROJECT_GID`, `CREATE_MISSING` (create tasks for missing sites), `MAX_CREATES`, `CREATE_MISSING_FIELDS` (auto-create the `Siteimprove Target %` number field), `REMEDIATION_THRESHOLD`.
- **Run locally:** `ASANA_TOKEN=… DRY_RUN=true python -m asana_sync.sync` (reads the repo's local data files by default).

### Siteimprove API diagnostic

`.github/workflows/siteimprove-diagnostic.yml` (manual, read-only) prints the raw Siteimprove API responses — site detail, site target, groups, crawl status — for a sample of sites (or the site IDs you enter) to the run log. Use it to check what the API actually returns before changing how a field is read. It writes nothing.

### Team project mirrors

Right after the inventory sync, a second step in `.github/workflows/sync-asana.yml` runs `python -m asana_sync.section_mirror`. It copies tasks from the inventory board into the team Asana projects. Each project id is a repo variable:

| Inventory board tasks | Asana project (repo variable) | New-task section variable (optional) |
| --- | --- | --- |
| WordPress section | `WORDPRESS_SITES_ASANA_BOARD` (`1220680644704927`) | `WORDPRESS_MIRROR_SECTION` |
| Courses Site section | `WP_COURSES_ASANA_BOARD` (`1220680385205060`) | `WP_COURSES_MIRROR_SECTION` |
| Infrastructure section | `INFRA_CPANEL_OPENSHIFT` (`1217881743396130`) | `INFRA_MIRROR_SECTION` |
| Tagged **RSE**, **WP-DigitalScholarship** or **Omeka** | `DS_RSE_ASANA_BOARD` (`1221135212959601`) | `DS_RSE_MIRROR_SECTION` (default: `Uncategorized sites (Siteimprove)`) |

- **Which tasks:** the open tasks in that section of the inventory board, or for DS/RSE, the open tasks whose `Siteimprove Tags` column has one of those tags (DS/RSE sites sit in several sections). Each comes with the `Siteimprove Target %` and `Number of Pages` the inventory sync keeps on it. A WP-DigitalScholarship site in the WordPress section goes to both the WordPress and the DS/RSE project.
- **Matching:** each one is matched to the project's task for the same URL: the URL in the task name, or in a text column whose name contains "url", "website" or "link", in any letter case (scheme, `www.` and trailing slash ignored). When several tasks have the URL, each one gets the numbers.
- **Existing tasks:** only `Siteimprove Target %` and `Number of Pages` are written, only when the value changed, and never blanked out. Every other column is left as it is.
- **Other tasks on the board:** any task whose URL is a site on the inventory board gets that site's two numbers the same way, even when the site is outside the board's section or tags. An example is an OpenShift site tagged Infrastructure on the DS/RSE board. No new tasks are made for those sites.
- **Missing sites:** get a new task, named like the inventory task, with those two values. Its URL also goes in the project's URL column when there is exactly one column named like "url" (or "website"); a "link" column is never filled. New tasks go in the project's new-task section when one is set (in any letter case). The DS/RSE board's is **Uncategorized sites (Siteimprove)**, where sites the board doesn't have yet wait until someone files them; set `DS_RSE_MIRROR_SECTION` to use another. A section that isn't there yet is made when the first task needs it. Tasks the mirror made before that are moved in too, but only while nobody has touched them: named by the site's URL, with that URL in the URL column, still in the project's catch-all *Untitled section*, not completed, and with no assignee, dates, description, tags, subtasks or other column filled in. A task someone has filed in a section or worked on stays where it is, and the log lists the ones it leaves. This is checked on every run, so a move that fails is tried again next time; until it goes through, the mirror reports a failure.
- **Never** deletes, completes or renames tasks, adds fields, or writes to the inventory board, and it adds a section or moves a task only as described under *Missing sites*. These tasks are listed by name in the log and left alone: tasks whose URL isn't on the inventory board, tasks with no URL in the name or a URL column (add one to match them), and tasks carrying the URLs of two different sites. If a project has 10 or more tasks and none carries a URL, a live run stops before writing to it rather than create duplicates.
- **One project's problem doesn't block the others:** if a project can't be opened or lacks both columns, that mirror stops with a message, the others still run, and the step fails so it's noticed.
- **Dry run first:** a chained run stays dry until you set the repo variable `MIRROR_DRY_RUN` to `false`; a manual run uses the *Dry run* checkbox. Every run logs each project's columns and each change it makes (or would make). `MIRROR_MAX_CREATES` (default 1500) caps creations per project per run.
- **Access:** reuses `ASANA_TOKEN`. That Asana account must be a member of each project with edit access.
- **Run locally:** `ASANA_TOKEN=… DRY_RUN=true python -m asana_sync.section_mirror`.
