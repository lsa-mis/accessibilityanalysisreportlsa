# Asana sync

Back to the [README](../README.md).

The `asana_sync/` package pushes the fresh Siteimprove data to the inventory board, **AEM, Sites, Gateway-2FA LSA Websites Inventory** (found by the `ASANA_PROJECT_GID` repo variable) — updating each site's `Added to Siteimprove` / `Siteimprove Issues Remediation (98%)` / `Siteimprove Target %` fields and creating tasks (in the right platform section) for sites not yet on the board.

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

## Team project mirrors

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
- **Missing sites:** get a new task, named like the inventory task, with those two values. On the Infrastructure board it's a milestone, like the site tasks on the inventory board (`new_task_type` in `asana_sync/config.py`); the other boards get a plain task. Its URL also goes in the project's URL column when there is exactly one column named like "url" (or "website"); a "link" column is never filled. New tasks go in the project's new-task section when one is set (in any letter case). The DS/RSE board's is **Uncategorized sites (Siteimprove)**, where sites the board doesn't have yet wait until someone files them; set `DS_RSE_MIRROR_SECTION` to use another. A section that isn't there yet is made when the first task needs it. Tasks the mirror made before that are moved in too, but only while nobody has touched them: named by the site's URL, with that URL in the URL column, still in the project's catch-all *Untitled section*, not completed, and with no assignee, dates, description, tags, subtasks or other column filled in. A task someone has filed in a section or worked on stays where it is, and the log lists the ones it leaves. This is checked on every run, so a move that fails is tried again next time; until it goes through, the mirror reports a failure.
- **Never** deletes, completes or renames tasks, turns an existing task into a milestone, adds fields, or writes to the inventory board, and it adds a section or moves a task only as described under *Missing sites*. These tasks are listed by name in the log and left alone: tasks whose URL isn't on the inventory board, tasks with no URL in the name or a URL column (add one to match them), and tasks carrying the URLs of two different sites. If a project has 10 or more tasks and none carries a URL, a live run stops before writing to it rather than create duplicates.
- **One project's problem doesn't block the others:** if a project can't be opened or lacks both columns, that mirror stops with a message, the others still run, and the step fails so it's noticed.
- **Dry run first:** a chained run stays dry until you set the repo variable `MIRROR_DRY_RUN` to `false`; a manual run uses the *Dry run* checkbox. Every run logs each project's columns and each change it makes (or would make). `MIRROR_MAX_CREATES` (default 1500) caps creations per project per run.
- **Access:** reuses `ASANA_TOKEN`. That Asana account must be a member of each project with edit access.
- **Run locally:** `ASANA_TOKEN=… DRY_RUN=true python -m asana_sync.section_mirror`.

## Retries

A request that fails is sent again only when that can't do anything twice (see *Retries* in `asana_sync/asana_client.py`):

- **429 (rate limit):** the request is sent again, up to 5 tries in all, after the wait Asana asks for. Asana turned it away without acting on it.
- **5xx (server error):** sent again only for reads, PUT updates, and batches of updates or section moves. A create (task, section, field, or a batch of creates) is never sent again after a server error, because Asana may have made it already. That run fails at once, and the next run makes only what's still missing.
- **Single actions inside a batch:** Asana answers each action on its own. An action it rate-limited (429) is sent again, up to 3 more times, after the wait Asana asks for. That applies to every kind of action, creates included, since nothing was made. A move that hits a server error gets two more tries; an update or create that hits one isn't resent. Whatever still fails is logged with `! batch item failed` and picked up by the next run. A move that never went through also makes the mirror report a failure.
