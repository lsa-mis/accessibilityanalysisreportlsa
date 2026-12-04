# Publication and access

Back to the [README](../README.md).

The collection runs in an isolated output directory. Publication uses a fresh temporary Git worktree on latest `main`, merges immutable history, rebuilds the index, and pushes one commit; rejected pushes replay against the newest `main` without discarding concurrent history. Failures publish attempt metadata separately without changing last-good snapshots. Asana chains only successful main-branch refreshes.

The dashboard is published at <https://lsa-mis.github.io/accessibilityanalysisreportlsa/dashboard/> (live snapshot; progress at `dashboard/progress.html`). The site root and the old `data.html` / `progress.html` addresses redirect there, keeping query strings and `#tab` links.

Pages publishes both pages, their scripts and stylesheets (the explicit `cp` list in `.github/workflows/pages.yml` must include any new asset), and **encrypted** latest/history/mapping/status resources, never plaintext dashboard JSON, CSV, or gzip archives. All resources share the deployment's salt/key. Historical payloads stay gzip-compressed inside encryption and are decompressed in the browser; a modern browser supporting Web Crypto and `DecompressionStream` is required. Only selected snapshot details are loaded, not the complete archive.

The deploy waits ten seconds after uploading the site and, if it still fails, tries again after one and then two more minutes. GitHub can take up to a minute to list a new upload, and the deploy step fails with `No artifacts named "github-pages" were found` when it looks too early ([actions/deploy-pages#451](https://github.com/actions/deploy-pages/issues/451)). A run where a retry stepped in still ends green, with the failed try's error shown on the run page. If a deploy fails anyway, start a new run (Actions → **Deploy static site to GitHub Pages** → **Run workflow**) rather than re-running the failed one: a re-run uploads the site again, and the deploy stops when it finds two uploads.

The existing shared password permits portfolio-wide access; audience/department filters are not access controls. Repository access permissions are unchanged.
