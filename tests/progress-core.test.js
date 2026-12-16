const { test } = require("node:test");
const assert = require("node:assert/strict");
const core = require("../progress-core.js");
function site(key, target = 97, occurrences = 10) {
  return {
    key, id: key, site_name: String(key), url: `https://example.edu/${key}`,
    target_percentage: target, eligible: true, reasons: [], tags: ["tag:WP-Sites"],
    scan_status: "ok", issues_reliable: true, pdfs_reliable: true,
    pdf_count: 2, pdfs_with_issues: 1, pdf_total_issues: 3,
    by_level: Object.fromEntries(["A", "AA", "ARIA", "AAA", "BP"].map(l => [l, { issues: 1, occurrences }])),
  };
}
const compare = (b, a, mapping, filter) => core.compare({ sites: b }, { sites: a }, mapping, filter);
test("headline differences exclude AAA/BP and count rule/site pairs", () => {
  const c = compare([site(1, 97, 10)], [site(1, 98, 5)]);
  assert.deepEqual(c.headline_occurrences, { before: 30, after: 15, change: -15, count: 1 });
  assert.equal(c.headline_issues.before, 3);
  assert.equal(c.aaa_occurrences.before, 10);
  assert.equal(c.bp_occurrences.before, 10);
  assert.equal(c.target.change, 1);
  assert.equal(c.pdf_total_issues.before, 3);
});
test("inventory changes are not remediation", () => {
  const c = compare([site(1), site(2)], [site(1), site(3)]);
  assert.equal(c.matched, 1);
  assert.equal(c.added, 1);
  assert.equal(c.removed, 1);
  assert.equal(c.headline_occurrences.change, 0);
});
test("unknown cohorts are null, legitimate zero remains zero", () => {
  const unknown = compare([site(1)], [{ ...site(1), eligible: false, reasons: ["failed"] }]);
  assert.equal(unknown.headline_occurrences.change, null);
  assert.equal(unknown.target.change, null);
  assert.equal(unknown.gaps, 1);
  assert.equal(compare([site(1, 0, 0)], [site(1, 0, 0)]).headline_occurrences.change, 0);
});
test("legacy endpoint provenance does not become false remediation", () => {
  const c = compare([{ ...site(1), issues_reliable: false }], [site(1, 98)]);
  assert.equal(c.target.change, 1);
  assert.equal(c.headline_occurrences.change, null);
  assert.equal(c.headline_occurrences.count, 0);
});
test("ready line: 98% boundaries for WordPress and other platforms; no first-observation crossing", () => {
  for (const tag of ["WP", "WP-Sites", "WP-Courses", "WP-DigitalScholarship", "RSE", "Omeka", "Custom Sites"]) {
    const b = { ...site(1, 97.99), tags: [`tag:${tag}`] };
    const a = { ...site(1, 98), tags: [`tag:${tag}`] };
    assert.equal(compare([b], [a]).newly_ready, 1);
    assert.equal(compare([a], [b]).regressed, 1);
    assert.equal(compare([a], [{ ...a, target_percentage: 98.01 }]).newly_ready, 0);
  }
  assert.equal(compare([], [site(1, 99)]).newly_ready, null);
});
test("ready line: AEM sites cross at 93%", () => {
  const aem = (target) => ({ ...site(1, target), tags: ["tag:LSA", "tag:AEM"] });
  assert.equal(core.readyThreshold(aem(90)), 93);
  assert.equal(core.readyThreshold(site(1)), 98);
  assert.equal(compare([aem(92.99)], [aem(93)]).newly_ready, 1);
  assert.equal(compare([aem(93)], [aem(92.9)]).regressed, 1);
  assert.equal(compare([aem(95)], [aem(98)]).newly_ready, 0, "already past the AEM line");
  assert.equal(core.ready(aem(93)), true);
  assert.equal(core.ready(aem(92.99)), false);
  assert.equal(core.ready({ ...aem(95), target_estimated: true }), false);
});
test("manual handoff excludes estimates, failures, missing targets and 97.5", () => {
  for (const changes of [{ target_estimated: true }, { scan_status: "failed" }, { target_percentage: null }, { errors: ["failure"] }]) {
    assert.equal(core.reliable({ ...site(1, 98), ...changes }), false);
  }
  assert.equal(core.reliable(site(1, 98)), true);
  assert.equal(core.wordpress({ ...site(1), tags: ["tag:RSE", "tag:WP-Courses"] }), true);
  assert.equal(core.wordpress({ ...site(1), tags: ["tag:AEM"] }), false);
  assert.equal(core.ready(site(1, 97.5)), false);
  assert.equal(core.ready(site(1, 98)), true);
  assert.equal(core.ready({ ...site(1, 98), scan_status: "failed" }), false);
});
test("department assignment uses latest mapping for both dates", () => {
  const c = compare([site(1)], [site(1, 98)], { by_id: { 1: "History" } }, { department: "History" });
  assert.equal(c.matched, 1);
  assert.equal(c.rows[0].department, "History");
  assert.equal(core.department(site(2), {}), "Unmapped");
  assert.equal(core.department(site(2), { by_url: { "example.edu/2": "English" } }), "English");
});
test("platform/tag filters preserve OR semantics and exclusions", () => {
  const sites = [site(1), { ...site(2), tags: ["tag:AEM"] }, { ...site(3), tags: ["tag:Development", "tag:WP"] }];
  assert.equal(compare(sites, sites, {}, { platforms: ["WordPress", "AEM"] }).matched, 2);
  assert.equal(compare(sites, sites, {}, { tags: ["tag:AEM"] }).matched, 1);
  assert.equal(compare(sites, sites, {}, { search: "/1" }).matched, 1);
});
test("issue changes use each date's reliable per-rule counts independently", () => {
  const withRules = (key, rules, changes = {}) => ({ ...site(key), rule_occurrences: rules, ...changes });
  const before = {
    rules: { 53: { title: "Old title", level: "BP" }, 64: { title: "Empty headings", level: "A" } },
    sites: [withRules(1, { 53: 10, 64: 4 }), withRules(2, { 53: 5 }), withRules(3, { 53: 100 }), site(4), withRules(5, { 53: 7 }), withRules(6, { 53: 9 })],
  };
  const after = {
    rules: { 53: { title: "Headings are not structured", level: "BP" }, 2: { title: "Image missing a text alternative", level: "A" } },
    sites: [withRules(1, { 53: 6, 2: 3 }), withRules(2, {}), site(3), withRules(4, { 53: 50 }),
      withRules(5, { 53: 1 }, { issues_reliable: false }), withRules(7, { 53: 20 })],
  };
  const changes = core.issueChanges(before, after);
  assert.deepEqual([changes.before_count, changes.after_count, changes.matched, changes.same_sites], [5, 4, 2, false]);
  const rule = id => changes.rules.find(r => r.id === id);
  assert.deepEqual(rule("53"), { id: "53", title: "Headings are not structured", level: "BP", before: 131, after: 76, sites_before: 5, sites_after: 3, change: -55 });
  assert.deepEqual(rule("64"), { id: "64", title: "Empty headings", level: "A", before: 4, after: 0, sites_before: 1, sites_after: 0, change: -4 });
  assert.equal(rule("2").change, 3);
  const filtered = core.issueChanges(before, after, {}, { search: "/2" });
  assert.deepEqual([filtered.before_count, filtered.after_count, filtered.same_sites, filtered.rules.length, filtered.rules[0].change], [1, 1, true, 1, -5]);
  const none = core.issueChanges({ sites: [site(1)] }, { sites: [site(1)] });
  assert.deepEqual(none, { before_count: 0, after_count: 0, before_total: 1, after_total: 1, matched: 0, same_sites: false, rules: [] });
});
test("changing the end date cannot change start-day issue totals, even with running scans or retagged sites", () => {
  const counted = (key, n) => ({ ...site(key), tags: ["tag:AEM"], rule_occurrences: { 11: n } });
  const before = { sites: [counted(1, 10), counted(2, 100)] };
  const firstEnd = { sites: [counted(1, 8), counted(2, 90)] };
  const laterEnd = { sites: [counted(1, 7), { ...counted(2, 90), eligible: false, issues_reliable: false, scan_status: "running" }] };
  const retaggedEnd = { sites: [counted(1, 7), { ...counted(2, 90), tags: ["tag:WP"] }] };
  for (const end of [firstEnd, laterEnd, retaggedEnd]) {
    const changes = core.issueChanges(before, end, {}, { platforms: ["AEM"] });
    assert.equal(changes.rules[0].before, 110);
    assert.equal(changes.before_count, 2);
  }
  const changes = core.issueChanges(before, laterEnd);
  assert.deepEqual([changes.after_count, changes.after_total, changes.rules[0].after, changes.same_sites], [1, 2, 7, false]);
  const unavailable = core.issueChanges(before, { sites: [site(1)] });
  assert.equal(unavailable.rules[0].after, null);
  assert.equal(unavailable.rules[0].change, null);
  const replaced = core.issueChanges({ sites: [counted(1, 10)] }, { sites: [counted(2, 8)] });
  assert.equal(replaced.same_sites, false, "equal site counts do not guarantee the same sites");
});
test("daily metrics keep baseline scores, readiness, issues and PDFs independent of the end date", () => {
  const before = { sites: [site(1, 97, 10), site(2, 99, 20)] };
  const ends = [
    { sites: [site(1, 98, 5), site(2, 99, 10)] },
    { sites: [site(1, 98, 5), { ...site(2), eligible: false, issues_reliable: false, scan_status: "running" }] },
    { sites: [site(3, 99, 5)] },
  ];
  for (const end of ends) {
    const c = core.compareDates(before, end);
    assert.equal(c.target.before, 98);
    assert.equal(c.ready.before, 1);
    assert.equal(c.headline_occurrences.before, 90);
    assert.equal(c.aaa_occurrences.before, 30);
    assert.equal(c.bp_occurrences.before, 30);
    assert.equal(c.pdf_count.before, 4);
    assert.equal(c.pdf_total_issues.before, 6);
    assert.equal(c.target.before_count, 2);
  }
  const c = core.compareDates(before, ends[1]);
  assert.equal(c.target.after, 98);
  assert.equal(c.target.same_sites, false);
  assert.equal(c.headline_occurrences.after, 15);
  assert.equal(c.pdf_count.after, 2);
  assert.equal(c.newly_ready, 1, "crossings still require confirmed scores on both dates");
  assert.equal(core.compareDates(before, ends[2]).newly_ready, null);
});
test("daily filters use each date's metadata, including retagged, renamed, and excluded sites", () => {
  const b = { ...site(1), tags: ["tag:AEM"], site_name: "Earlier name" };
  const a = { ...site(1, 99), tags: ["tag:WP"], site_name: "Later name" };
  const before = { sites: [b, { ...site(2), tags: ["tag:Development"] }] };
  const after = { sites: [a, site(3)] };
  for (const filter of [{ platforms: ["AEM"] }, { tags: ["tag:AEM"] }, { search: "Earlier name" }]) {
    const c = core.compareDates(before, after, {}, filter);
    assert.equal(c.total_before, 1);
    assert.equal(c.target.before, 97);
    assert.equal(c.target.after, null);
    assert.equal(c.rows[0].reason, "Outside the end-date filters");
    assert.equal(c.newly_ready, null);
  }
  const c = core.compareDates(before, after, { by_id: { 1: "History" } }, { department: "History" });
  assert.equal(c.total_before, 1);
  assert.equal(c.total_after, 1);
  assert.equal(c.target.same_sites, true);
  assert.equal(c.target.change, 2);
  const replaced = core.compareDates({ sites: [site(1)] }, { sites: [site(2)] });
  assert.equal(replaced.target.same_sites, false, "equal counts with different identities need a coverage warning");
});
test("daily metrics preserve unavailable and zero data with metric-specific coverage", () => {
  const before = { sites: [site(1, 0, 0)] };
  const after = { sites: [{ ...site(1, 0, 0), issues_reliable: false, pdf_count: null }] };
  const c = core.compareDates(before, after);
  assert.equal(c.target.after, 0);
  assert.equal(c.ready.after, 0);
  assert.equal(c.target.same_sites, true);
  assert.equal(c.headline_occurrences.before, 0);
  assert.equal(c.headline_occurrences.after, null);
  assert.equal(c.headline_occurrences.change, null);
  assert.equal(c.headline_occurrences.same_sites, false);
  assert.equal(c.pdf_count.after, null);
  assert.equal(c.pdf_total_issues.after, 3);
  const noScores = core.compareDates(before, { sites: [{ ...site(1), eligible: false }] });
  assert.equal(noScores.target.after, null);
  assert.equal(noScores.ready.after, null);
  assert.equal(noScores.ready.change, null);
});
test("a sum covers the sites that have the count, and is unknown, not zero, when none does", () => {
  const pages = s => s.pages_with_issues;
  assert.equal(core.sumKnown([{ pages_with_issues: 4 }, { pages_with_issues: null }, { pages_with_issues: 0 }, {}], pages), 4);
  assert.equal(core.sumKnown([{ pages_with_issues: 0 }, { pages_with_issues: null }], pages), 0, "a known zero is a zero");
  assert.equal(core.sumKnown([{ pages_with_issues: null }, {}], pages), null, "sites, and no site with the count");
  assert.equal(core.sumKnown([{ pages_with_issues: "12" }, { pages_with_issues: -3 }, { pages_with_issues: NaN }], pages), null,
    "text, a negative number and NaN are not counts");
  assert.equal(core.sumKnown([], pages), 0, "no sites: nothing to add up, and nothing missing");
});

test("month shortcuts clamp month-end and leap dates, never go forward", () => {
  const e = date => ({ date, generated_at: date + "T07:00:00Z", path: date });
  assert.equal(core.baseline([e("2026-02-28"), e("2026-03-01")], e("2026-03-31"), "month").date, "2026-02-28");
  assert.equal(core.baseline([e("2024-02-29")], e("2024-03-31"), "month").date, "2024-02-29");
  assert.equal(core.baseline([e("2026-11-02")], e("2026-11-05"), "week"), null);
  assert.equal(core.baseline([e("2026-10-03")], e("2026-11-05"), "month").date, "2026-10-03");
});
test("daily selection preserves actual latest same-date observation", () => {
  const entries = [
    { date: "2026-11-05", generated_at: "2026-11-05T07:00:00Z", path: "a" },
    { date: "2026-11-05", generated_at: "2026-11-05T08:00:00Z", path: "b" },
  ];
  assert.equal(core.daily(entries)[0].path, "b");
});
test("only snapshots from the tracking start date on are offered", () => {
  const e = date => ({ date, generated_at: date + "T07:00:00Z", path: date });
  assert.equal(core.TRACKING_START, "2026-11-05");
  assert.deepEqual(core.since([e("2026-10-26"), e("2026-11-01"), e("2026-11-04"), e("2026-11-05")]).map(x => x.date), ["2026-11-05"]);
  assert.deepEqual(core.since([e("2026-11-01")]), []);
});
test("CSV escaping prevents formulas but preserves numeric reductions", () => {
  assert.equal(core.csvCell('=HYPERLINK("x")'), `"\'=HYPERLINK(""x"")"`);
  assert.equal(core.csvCell(-300), '"-300"');
  assert.equal(core.csvCell("a,b\nc"), '"a,b\nc"');
});

test("only an http or https address is ever used as a link", () => {
  for (const url of ["https://example.edu/lab/", "http://example.edu", "HTTPS://Example.edu/Lab"]) assert.equal(core.webAddress(url), url);
  assert.equal(core.webAddress("  https://example.edu/lab/\n"), "https://example.edu/lab/", "trimmed");
  // What a row of the site export could hold instead of a web address.
  for (const url of ["javascript:alert(1)", " JavaScript:alert(1)", "data:text/html,<p>x</p>", "vbscript:x", "mailto:web@example.edu",
    "//example.edu/lab/", "example.edu/lab/", "https://", "", null, undefined]) {
    assert.equal(core.webAddress(url), "", String(url));
  }
  // Addresses that parse on their own but, as a link on the published https
  // page, would be a path on that page's site instead of the site they name.
  const published = "https://lsa-mis.github.io/accessibilityanalysisreportlsa/dashboard/";
  for (const url of ["https:example.edu/lab/", "https:/example.edu/lab/", "HTTPS:example.edu"]) {
    assert.notEqual(new URL(url, published).host, new URL(url).host, `${url} is not where it seems from the published page`);
    assert.equal(core.webAddress(url), "", url);
  }
  // The same rule for http, where the same trap opens on an http page.
  assert.equal(core.webAddress("http:example.edu/lab/"), "");
  // Whatever is accepted opens the same place from the published page as on its own.
  for (const url of ["https://example.edu/lab/", "http://example.edu", "HTTPS://Example.edu/Lab", "https:////example.edu/lab/"]) {
    const address = core.webAddress(url);
    assert.notEqual(address, "", url);
    assert.equal(new URL(address, published).href, new URL(address).href, url);
  }
});
