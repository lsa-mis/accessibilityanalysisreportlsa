# Publication and access

Back to the [README](../README.md).

The collection runs in an isolated output directory. Publication uses a fresh temporary Git worktree on latest `main`, merges immutable history, rebuilds the index, and pushes one commit; rejected pushes replay against the newest `main` without discarding concurrent history. Failures publish attempt metadata separately without changing last-good snapshots. Asana chains only successful main-branch refreshes.

The dashboard is published at <https://lsa-mis.github.io/accessibilityanalysisreportlsa/dashboard/> (live snapshot; progress at `dashboard/progress.html`). The site root and the old `data.html` / `progress.html` addresses redirect there, keeping query strings and `#tab` links.

Pages publishes both pages, their scripts and stylesheets (the explicit `cp` list in `.github/workflows/pages.yml` must include any new asset), and **encrypted** latest/history/mapping/status resources, never plaintext dashboard JSON, CSV, or gzip archives. All resources share the deployment's salt/key. Historical payloads stay gzip-compressed inside encryption and are decompressed in the browser; a modern browser supporting Web Crypto and `DecompressionStream` is required. Only selected snapshot details are loaded, not the complete archive.

## The password screen

Both pages use one password screen and one way of reading data: `progress-client.js` (`ProgressClient.start()` and `ProgressClient.load()`). When the visitor chooses **Unlock**, the page fetches `data/sites.enc.json` as it is published at that moment, derives the key from the typed password with PBKDF2-SHA256 and the salt and iteration count the file states, and tries to decrypt it. A wrong password gives "Incorrect password. Try again."

- **The password never reaches the address bar.** The browser never submits the form itself: the page handles it from the moment `progress-client.js` loads, and the password field has no `name`, so even a form the browser did submit would carry nothing into the address, the browser's history or the redirects that keep an address's query. An Enter pressed before the page is ready is kept and answered: "Still loading. The dashboard unlocks as soon as it is ready."
- **Each file is opened with a key made from its own salt.** Every deploy encrypts with a new salt, so a page left open across a deploy keeps working: files of the new deploy get a key of their own, made once, from the same password. A password typed into a password screen left open across a deploy is checked against the data published now.
- **A changed password is said plainly.** If `DASHBOARD_PASSWORD` changed while a page was open, the next file the page reads cannot be opened, and the page says "The password no longer opens this data. Reload the page and enter the dashboard's current password".

The password that opened the data is kept in the browser's session storage (`lsa-dashboard-password`), so a reload, or a move to the other page, does not ask again. Closing the tab forgets it. A kept password that no longer opens the data asks again: "Saved password could not unlock this deployment. Enter the current password." `tests/progress-client.test.js` runs the screen against made-up files encrypted the way the deploy encrypts them, including a deploy and a changed password in the middle of a visit.

On a loopback host (`localhost`, `127.0.0.1` or `[::1]`) with no `data/sites.enc.json`, the pages read the plain files and ask for no password. On any other host they never read plain data.

The existing shared password permits portfolio-wide access; audience/department filters are not access controls. Repository access permissions are unchanged.

## Deploying

The deploy waits ten seconds after uploading the site and, if it still fails, tries again after one and then two more minutes. GitHub can take up to a minute to list a new upload, and the deploy step fails with `No artifacts named "github-pages" were found` when it looks too early ([actions/deploy-pages#451](https://github.com/actions/deploy-pages/issues/451)). A run where a retry stepped in still ends green, with the failed try's error shown on the run page. If a deploy fails anyway, start a new run (Actions → **Deploy static site to GitHub Pages** → **Run workflow**) rather than re-running the failed one: a re-run uploads the site again, and the deploy stops when it finds two uploads.
