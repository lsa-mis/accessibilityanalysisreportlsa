# Site tags (CSV-driven)

Back to the [README](../README.md).

Tags are sourced **exclusively** from `data/site-tags.csv` — an export of the admin-configured site labels in Siteimprove. No heuristic / URL-derived tags are emitted; if the CSV doesn't list a site, that row simply has no tags.

## Update flow

1. In Siteimprove → **Settings → Sites** → **Export** (CSV). Clear any search or filter first so the export lists every site.
2. Run the import script on the downloaded file:

   ```bash
   python3 scripts/update_site_tags.py ~/Downloads/sites.csv --pr
   ```

   It checks the export, removes the user names, prints what changed, and opens a pull request cut from the latest `main`. Your local checkout is not touched. `--pr` needs the GitHub CLI (`gh`), signed in. The pull request also writes `data/site-tags-checked.json`, the date of the export, which the [reminder](#keep-the-csv-fresh) counts from. When the export matches the committed CSV exactly, nothing about the tags has changed, and the pull request changes only that record: it shows the tags were checked.
3. Review and merge the pull request.
4. Tags take effect at the **next data refresh** — the daily fetch reads the committed CSV, or trigger **Actions → Refresh Siteimprove data → Run workflow** on `main` to apply immediately (also refreshes scores and re-runs the Asana sync).

**Never commit the raw export.** It names every user with access to each site, and this repository is public. The script swaps the "Users with access" column for the placeholder text Siteimprove printed in earlier exports, and blanks any column it does not recognise (`PUBLISHABLE` in the script lists the columns kept as exported). Every other byte of the export is preserved. Delete the downloaded file once the update is merged.

What the script does:

- **Checks the file.** It must be the per-site export (not the tag-summary report) with one row per site ID. It stops when more than 20% of the current sites are missing or more than 10% of sites have no tags, which usually means a filtered export. `--force` overrides those two limits.
- **Summarises the change** against the current file: sites added and removed, retagged sites, sites per tag, URL changes, sites with no tags, and sites Siteimprove re-created under a new ID. The summary becomes the pull request description, because GitHub cannot show a diff for this UTF-16 file.
- **Opens the pull request**, unless an earlier site-tags pull request is still open.

Other modes: with no flag the script only previews the summary and writes nothing. `--write` replaces the local `data/site-tags.csv` and `data/site-tags-checked.json` without committing, for example to try a local fetch. An export that matches the file already recorded as checked on that date or later has nothing left to do.

The readers of this file match columns case-insensitively: `site_id`, `site_url` or `url`, `site_name` or `name`, and `tags` or `labels` (comma-, pipe-, or semicolon-separated label names).

The fetch gives each site the tags of its own row, found by its ID, else by its URL, else by its name. The first of those that finds the site's row decides, also when that row has no tags: a site the export lists without tags stays untagged, and never takes the tags of another site with the same name. A URL or a name that several rows share with different tags is not used to match, because it does not say which site is meant; the fetch log says how many there were. The Asana sync re-reads the file to overlay tags ([asana-sync.md](asana-sync.md)) and uses its tagged rows only.

## Why CSV instead of API

Siteimprove's site labels live behind the management UI at `my2.us.siteimprove.com`, which requires session cookies. The public API token returns 302 (redirect to login) for that endpoint. Until Siteimprove exposes labels in the public v2 API or grants the API user a management scope, the CSV is the cleanest single source of truth.

## Keep the CSV fresh

`data/site-tags.csv` is a **manual snapshot** of Siteimprove's admin labels. Nothing in this repo refreshes it on its own — the public API token can't reach the management endpoint. If someone retags a site in Siteimprove and the CSV doesn't get re-exported, the dashboard won't know. A site created after the last export has no tags, and if the API does not return it either, it is missing from the dashboard until the next export.

**Recommended cadence:** re-export once a month, or whenever you know the tagging changed (new department site rolled out, platform migration, restructuring of WP-Sites groups, etc.). To refresh, follow the update flow above.

**Reminder:** the **Site tags reminder** workflow (`.github/workflows/site-tags-reminder.yml`) checks every Monday at 9 a.m. Detroit. When the last import is more than 30 days old it opens one issue titled "Refresh site-tags.csv …" with the steps above, and it closes that issue after the next import reaches `main`. The last import is the newest commit to `data/site-tags.csv` or `data/site-tags-checked.json`, so an export that changed nothing closes the reminder too, once its pull request is merged. Two optional repository variables adjust it: `SITE_TAGS_MAX_AGE_DAYS` (default 30) and `SITE_TAGS_REMINDER_ASSIGNEES` (comma-separated GitHub logins to assign, so those people are notified).

**To check how stale the tags are:**

```bash
git log -1 --format='%ar  (%ad)' --date=short -- data/site-tags.csv data/site-tags-checked.json
# Example output:  3 weeks ago  (2026-04-15)
python3 scripts/check_site_tags_age.py --dry-run   # the check the reminder runs; changes nothing
```

The scheduled fetch at `.github/workflows/fetch-siteimprove.yml` (daily, 2 a.m. Detroit) **always reads whatever CSV is in the repo** when it runs. So a stale CSV will keep producing stale tags on every snapshot. The cron does not refresh the CSV itself.
