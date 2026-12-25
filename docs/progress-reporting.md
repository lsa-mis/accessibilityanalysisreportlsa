# Dated progress reporting

Back to the [README](../README.md).

Both pages share one header (search, Live snapshot | Progress over time) with their own tabs directly below it. The live snapshot's **Common problems** tab groups Siteimprove rules by who fixes them (content editors, designers, web developers, PDF authors), lists the sites with the most cases, and copies a training brief; its guidance text in `rule-guidance.js` is a draft for the team to edit. Site lists per problem need a `rules.json` written by the updated fetch; older files fall back to totals with a note. Links into Siteimprove (`siteimprove-links.js`) use each site's API site ID: the site panel opens the site's issue list, and each of its biggest problems, and each site listed under a problem, opens that issue on that site. A site's own address becomes a link (in the site panel and on Progress over time's Sites tab) only when it is an http or https address (`ProgressCore.webAddress`); anything else, such as text in a row of the site export, is shown as text. The **Issue type** filter sits right under Platform and starts on the site target (Level A, AA and ARIA). It limits the issues counted and listed on every tab but the Overview (problem lists and counts, the All sites table's issue column, its sort and its CSV, the site panel and the Siteimprove link's conformance filter), but not which sites are shown, so scores don't change with it; share percentages stay relative to all issues. **All types** counts every type, best practices included. The Overview has no Issue type filter: its issue count and most common problems are always the site target's, and Issues by type shows every type. Its page and PDF totals, and the pages of the sites ready for manual testing, add up the sites that have each count; when none of the sites in view has it, they show "—" (or leave the PDF sentence out), never 0. **Last check** sits under More filters, an accordion at the bottom of the filter card, and starts on Worked on every tab. A chip under Showing appears only when Issue type or Last check differs from its default, and Reset all goes back to the defaults.

**Points you can gain** is the column of that name in Siteimprove's Issues table: how much a site's accessibility (DCI) score rises if one check is fixed. The API doesn't return it, so the nightly fetch works it out from counts it does return. Each check is worth an equal share of the score (90 points over the 57 WCAG 2.1 checks, 10 over the 19 best-practice checks), times ln(1 + failed) ÷ ln(1 + checked), where checked is failed + passed occurrences (`/a11y/issue_kinds/passed/issues`). Checked against every row of Siteimprove's Issues table exports for American Culture, Psychology and the College Site of LSA in December 2026, with failed and passed counts from the API diagnostic at the same time: all 69 non-contrast values match to the hundredth, including American Culture, which played no part in working the formula out. `tests/fixtures/siteimprove-points.csv` keeps those rows and `test_points_match_every_row_of_siteimprove_exports` rechecks them. Colour contrast (rules 66 and 69) can't be reproduced from the API's counts: no count-based formula fits all six exported values, and a fitted curve fails on a site it wasn't fitted to. The WCAG 2.2-only rule 113 isn't in the WCAG 2.1 scoring. Those checks show no points, with the reason. A site whose passed counts can't be read in full (the list doesn't add up, or a row has no usable check ID or count) gets no points at all for that refresh, rather than having a check read as "never passed" and given its full weight; the rest of its data is unaffected. A failing check whose ID can't be read gets no points either, leaves the site's colour contrast points unknown, and is left out of the per-check lists, though its occurrences still count in the site's totals.

The dashboard counts points toward the **site target** only: Level A, AA and ARIA checks, the issue types the target covers. A site's target score (`accessibility_dci_target_score`) is its score plus those checks' points: 78.97 + 7.01 = 85.98 against 85.96 for American Culture, and 74.76 + 7.99 = 82.75 against 82.76 for Psychology. AAA and best-practice checks have Siteimprove points too, but since the target score is the score plus the target checks' points, fixing one raises both by the same amount and the gap stays the same. They show no points here, with a note. The College Site of LSA doesn't tally (65.51 + 10.84 = 76.35 against a target score of 74.76) and the cause isn't known yet.

AA colour contrast (rule 69) is in the target, but no formula on the API's counts gives its points. Across all 1,581 sites with a score and a target score (December 15, 2026), score + target points tallied for 86% of sites without contrast failures but only 16% of sites with them, and sites with them were short by a median of 0.52 points. So a site's contrast points are what's left of its target gap after its other target checks: target score − score − their unrounded points, taken when that is one check's worth (0 to 1.58, give or take 0.05 for rounding) and left blank otherwise. On sites without contrast failures that leftover was about 0 for 89%; on sites with them it was 0 to 1.58 for 91%. For the exported sites it gives 0.00 (American Culture) and 0.01 (Psychology) against Siteimprove's 0.00; the API rounds both scores to the hundredth. LSA's leftover (−1.56) isn't one check's worth, so its contrast stays blank.

The site panel lists a site's biggest problems by points. Common problems shows what a site in view that has a problem gains from fixing it, on average, and its **Most impact** sort, the default, adds the points up across the sites in view (every site, or a platform or tag filter such as AEM), so a problem's place reflects both how many sites have it and how much each would gain. Sorting by the median per site instead put problems found on two to nine sites first (1.58 each), ahead of "Links look the same as normal text" on 756 sites; within AEM it put a problem on 2 of 138 sites first, ahead of "Image has no alt text" on 131. Points start with the first nightly refresh after this change; until then the points sort and columns stay hidden.

The dashboard links to `progress.html` for leadership and department reporting, not editor task management. Choose any two saved dates with the calendar (only comparable snapshots can be picked; older imports are shown struck through) or use the last week/month/3 months/since-tracking-began shortcuts. The default compares the latest saved date with one month earlier, using the nearest available observation **on or before** that baseline. Missing dates are not interpolated. Multiple observations on one day are retained; the date selector uses the latest valid observation on that date. Until two snapshots are saved there is nothing to compare: the dates, shortcuts and filters stay hidden, the page says so, and the Ctrl+K search offers only what can be done at that moment (as everywhere on the page, a "Compare with …" action appears only when a snapshot that far back exists).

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

## Issues comparison

The Issues comparison uses the selected start and end snapshots, not necessarily
the latest snapshot. Its occurrence columns and CSV identify both dates; changes
use each date's own sites with reliable per-issue counts. The start total stays
fixed when the end date changes; differing site coverage is explicitly flagged.

## Definitions and data quality

- **Headline measures:** WCAG A + AA + ARIA, with AAA, best practices, and PDF measures separate.
- **Occurrences:** detected instances. **Issue types:** failing rule/site pairs; summing them does not produce a portfolio-distinct rule count.
- **Changes by issue (Issues tab):** occurrences of each Siteimprove rule on the two dates, shown under the plain-language title from `rule-guidance.js` (rule 53, Siteimprove's "Headings are not structured", reads "Heading levels are skipped") with Siteimprove's own title beneath. Each date independently counts its sites with reliable archived per-rule data (`ProgressCore.issueChanges`), with filters applied to that date's site metadata. Unavailable data is never zero. Coverage counts and warnings accompany the table and CSV; when the site sets differ, deltas are neutral recorded-total differences, not improvements or regressions. Totals can differ from Overview if some sites lack verified per-rule counts. Level AAA is a separate filter, as on the Common problems tab. Per-rule counts exist from the November 5, 2026 observation on.
- **Net change:** later minus earlier, with before/after counts displayed. A reduction is not proof of fixes: pages, scan scope, and newly discovered issues can change.
- **Matched cohorts:** used for individual site changes, ready-line crossings, and the live snapshot's comparison widget, not to restrict Progress daily totals. Target and issue/PDF coverage may differ; each reports its denominator. Only-in-start/end filter selections include inventory and tagging changes, not remediation.
- **Reliable targets:** numeric, not estimated, no recorded data errors, and a usable scan (`ok` or the existing `stale` status). Failed/running/unknown scans and missing scores stay in the data-gap group with reasons. The existing 14-day scan-staleness classification remains visible through scan metadata; collection time is never presented as scan time.
- **Ready-line crossings:** each site is measured against its own manual-testing line: **93% for LSA AEM sites, 98% for every other platform** (`ProgressCore.readyThreshold`). Confirmed targets on both dates must cross that line; a newly observed site above 98% is not counted as a crossing. No comparable cohort means unknown, not zero.
- **Ready for manual testing:** a confirmed Title II target of at least 93% for LSA AEM sites or 98% for every other platform (`ProgressCore.ready`); it excludes estimates and unusable scans, and does not assert compliance.
- **Collection failures:** exhausted core API/network failures do not replace last-good data or create a history entry. Per-site unsupported/forbidden metrics (HTTP 403/404), and sites Siteimprove has never scanned (HTTP 400, 0 pages), remain unavailable rather than becoming zero; they do not fail the run. Rate limits, server errors and authentication failures still do, and the log names the status code and request for each failed site. Every paged list (the sites, and each site's failing checks, passed checks and PDFs) must add up to the totals its pages state: an empty page (other than the single page of an empty list), items in a list said to have no pages, totals that change between pages, or a final count that differs from `total_items` is read once more from the first page (a scan that finishes mid-read changes a list) and then refused. A refused site list stops the run; a refused list of a site's failing checks or PDFs fails that site, and so the run. A failing check without a usable count of occurrences or of pages (a whole number of 0 or more) fails its site too, named in the log, instead of being read as 0. Totals that only fill in a field, the spelling totals and a site's page count, become unknown instead. Failed-attempt status is published separately where possible; observations older than 30 hours also show an overdue warning.

CSV, copyable summaries, and print reports use the same selected dates/filters and calculation logic. CSV exports escape spreadsheet formulas in text fields while preserving numerical reductions.

## Department mapping

Maintain `data/site-departments.csv` with these headers:

```csv
site_id,url,department
```

Provide a Siteimprove ID, a canonical site URL, or both, and one nonempty primary department per row. Duplicate IDs/normalized URLs are rejected. IDs take precedence, with normalized URL fallback; protocol, `www.`, and trailing slashes are ignored, but paths are case-sensitive. URLs containing query strings or fragments are rejected as ambiguous.

The supplied file intentionally has no invented assignments. Until the team provides mappings, sites appear under **Unmapped**. The latest validated mapping is applied to both comparison dates, describing current responsibility rather than historical department ownership. A refresh or backfill validates the CSV and generates `departments.json`.

## History storage and backfill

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
