# Running, configuring and testing

Back to the [README](../README.md).

## Repository layout

```
index.html            Narrative accessibility report (not published for now; the Pages root redirects to data.html)
data.html             Live snapshot page (markup only): Overview, Common problems,
                      Ready for manual testing and All sites tabs
dashboard.js          Live snapshot logic: filters, tabs, site table, exports
dashboard.css         Shared page components (cards, tabs content, problem views)
site-shell.css        Shared look for both pages: colour tokens (WCAG AAA checked), header, tabs, buttons
site-search.js        Ctrl+K / Cmd+K site search used on both pages
site-panel.js         Accessible side panel (site details, share/export)
problems-core.js      Common problems maths: per-site rule counts, audiences, training brief
siteimprove-links.js  Links into the Siteimprove app: a site's issue list and one issue on one site
rule-guidance.js      DRAFT who-fixes-it / how-to-fix guidance per Siteimprove rule, for team review
progress.html         Progress over time page: Overview, Departments, Sites and Issues tabs, calendar date picker
progress-core.js      Shared comparison, eligibility, and metric definitions
progress-client.js    Password screen and encrypted-data reader shared by both pages
progress-page.js      Progress page controls, tables, and exports
progress-widget.js    Live-dashboard historical comparison widget
progress.css          Progress page and print styles
favicon.svg           Shared favicon for both pages
data/
  sites.json          Per-site snapshot written by the fetch (consumed by both pages + Asana sync):
                      scores, target % (estimated when Siteimprove has none), pages scanned, scan status
  rules.json          Cross-site rule rollups (global + per-tag). Global rows also list
                      "sites": [[site_id, occurrences, pages, points], ...] for the Common problems tab
                      (points = Siteimprove's "points you can gain", null when unknown)
  site-tags.csv       Admin site labels exported from the Siteimprove UI
  site-tags-checked.json Date of the last site export imported, changed or not (the reminder counts from it)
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
  check_site_tags_age.py Opens / closes the reminder issue when the last site export import is stale
asana_sync/           Siteimprove → Asana board sync (fields, sections, task creation)
source-data/          Original analysis spreadsheets (manual exports)
.github/workflows/
  fetch-siteimprove.yml  Refresh data — daily 02:00 Detroit + manual
  sync-asana.yml         Chained to the refresh via workflow_run + manual
  pages.yml              Deploys the site on every push to main
  site-tags-reminder.yml Mondays: reminds the team when the last site export import is over 30 days old
```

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

## Tests and local checks

Focused checks, requiring the existing Python dependencies plus `cryptography` used by the Pages encryption step:

```bash
python3 -m unittest discover -s tests -p 'test_*.py'
node --test tests/*.test.js
```

The JavaScript checks include the password screen (`tests/progress-client.test.js`, against made-up files encrypted the way the deploy does it) and the rules behind the two pages' filters, counts and focus moves (`dashboard-page`, `progress-page` and `site-search`). Those run the page scripts against `tests/page-stand-in.js`, a stand-in for the few parts of a page they touch, so they need no browser; drawing and real focus still do.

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

## Siteimprove API diagnostic

`.github/workflows/siteimprove-diagnostic.yml` (manual, read-only) prints the raw Siteimprove API responses — site detail, site target, groups, crawl status — for a sample of sites (or the site IDs you enter) to the run log. Use it to check what the API actually returns before changing how a field is read. It writes nothing.

## Rotating the API token

If the token is ever exposed, rotate it in Siteimprove (Settings → API users), then update the `SITEIMPROVE_API_KEY` secret in GitHub. No code change needed.

## Keeping keyboard focus

Most of a redraw replaces the buttons it draws, and a replaced button no longer has focus: the next Tab would start from the top of the page. On the live snapshot `renderAll()` notes the control that had focus and, when the redraw replaced it, focuses its replacement (`keepFocus()`), found by its `id`, or by its `data-` attributes inside the nearest parent that has an `id`; give a new control one or the other. Progress over time has no such catch-all: each handler that redraws says where focus goes. A control inside the report that starts a new comparison sets `focusAfterLoad`, because the report is hidden while the snapshots load. A button that disappears once used, such as "Clear filters", "Reset all" or "Show all", moves focus on itself (`focusRow()` for the first row it revealed). After a change, try it with the keyboard.
