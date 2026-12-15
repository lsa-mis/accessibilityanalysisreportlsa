const test = require("node:test");
const assert = require("node:assert/strict");
const P = require("../problems-core.js");

const guide = {
  audiences: { editors: "Content editors", developers: "Web developers" },
  rules: {
    "1": { audience: "editors", fixedIn: "Page content", plain: "Link text is unclear", why: "Why.", fix: ["Fix it."] },
    "2": { audience: "developers", fixedIn: "Site theme", plain: "Landmarks missing", why: "Why 2.", fix: [] },
  },
};
const site = (id, pages, extra = {}) => ({ id, site_name: "Site " + id, url: `https://example.invalid/${id}`, pages, platform: "WordPress", tags: ["tag:WP", "tag:Humanities"], ...extra });
const sites = new Map([site(10, 100), site(11, 10), site(12, 5)].map(s => [String(s.id), s]));
const rules = [
  { rule_id: 1, title: "Link text", level: "A", sites_affected: 3, total_occurrences: 60, sites: [[10, 40, 30], [11, 15, 9], [99, 5, 1]] },
  { rule_id: 2, title: "Landmarks", level: "ARIA", sites_affected: 1, total_occurrences: 30, sites: [[12, 30, 5]] },
  { rule_id: 3, title: "AAA only", level: "AAA", sites_affected: 1, total_occurrences: 9, sites: [[10, 9, 1]] },
  { rule_id: 4, title: "Unsorted check", level: "AA", sites_affected: 1, total_occurrences: 1, sites: [[11, 1, 1]] },
];

test("aggregate keeps only sites in view, drops AAA and marks theme-wide problems", () => {
  const rows = P.aggregate(rules, sites, guide);
  assert.deepEqual(rows.map(r => r.id), ["1", "2", "4"]);
  const link = rows.find(r => r.id === "1");
  assert.equal(link.sitesAffected, 2, "site 99 is filtered out");
  assert.equal(link.occurrences, 55);
  assert.equal(link.pages, 39);
  assert.deepEqual(link.sites.map(s => s.site.id), [10, 11]);
  assert.equal(link.every, 1, "site 11 has it on 9 of 10 pages");
  assert.equal(rows.find(r => r.id === "2").every, 1);
  assert.equal(rows.find(r => r.id === "4").audience, P.FALLBACK_AUDIENCE);
});

test("rules without per-site data fall back to totals and no site lists", () => {
  const rows = P.aggregate([{ rule_id: 1, title: "Link text", level: "A", sites_affected: 7, total_occurrences: 70 }], sites, guide);
  assert.equal(rows[0].hasSiteData, false);
  assert.equal(rows[0].sitesAffected, 7);
  assert.equal(rows[0].occurrences, 70);
  assert.equal(rows[0].pages, null, "unknown stays null, never zero");
  assert.deepEqual(rows[0].sites, []);
});

test("sorting and audience summaries", () => {
  const rows = P.aggregate(rules, sites, guide);
  assert.deepEqual(P.sortRows(rows, "sites").map(r => r.id), ["1", "2", "4"]);
  assert.deepEqual(P.sortRows(rows, "occurrences").map(r => r.id), ["1", "2", "4"]);
  const auds = P.audiences(rows, guide);
  const editors = auds.find(a => a.key === "editors");
  assert.equal(editors.topics, 1);
  assert.equal(editors.sites, 2);
  assert.equal(editors.share, Math.round(55 / 86 * 100));
  assert.ok(auds.some(a => a.key === P.FALLBACK_AUDIENCE && a.label === "Not yet categorised"));
});

test("group counts and training brief", () => {
  const link = P.aggregate(rules, sites, guide).find(r => r.id === "1");
  assert.deepEqual(P.groupCounts(link.sites, s => s.platform), [{ label: "WordPress", count: 2 }]);
  const brief = P.brief(link, guide, 3, "All sites");
  assert.match(brief, /Training brief: Link text is unclear/);
  assert.match(brief, /Who to train: Content editors/);
  assert.match(brief, /Found on 2 of 3 sites, 55 times/);
  assert.match(brief, /- Fix it\./);
  assert.match(brief, /Site 10 \(https:\/\/example\.invalid\/10\): 40/);
  assert.match(brief, /not verified fixes/);
});

test("shares compare a target-level problem with A + AA + ARIA in view", () => {
  const inView = [...sites.values()];
  const rows = P.aggregate(rules, sites, guide);
  const link = rows.find(r => r.id === "1");
  const sh = P.shares(link, rows, inView);
  assert.equal(sh.scope, "target");
  assert.deepEqual(sh.occurrences, { issue: 55, total: 86, pct: 64 });
  assert.deepEqual(sh.pages, { issue: 39, total: 115, pct: 33.9 });
  assert.deepEqual(sh.sites, { issue: 2, total: 3, pct: 66.7 });
});

test("best-practice problems are compared with every level, and missing data stays null", () => {
  const withBp = [...rules, { rule_id: 5, title: "Best practice", level: "BP", sites_affected: 1, total_occurrences: 14, sites: [[10, 14, 2]] }];
  const rows = P.aggregate(withBp, sites, guide);
  const bp = P.shares(rows.find(r => r.id === "5"), rows, [...sites.values()]);
  assert.equal(bp.scope, "all");
  assert.deepEqual(bp.occurrences, { issue: 14, total: 100, pct: 14 });
  const totalsOnly = P.aggregate([{ rule_id: 1, title: "Link text", level: "A", total_occurrences: 70, sites_affected: 7 }], sites, guide);
  const sh = P.shares(totalsOnly[0], totalsOnly, []);
  assert.equal(sh.occurrences.pct, 100);
  assert.equal(sh.pages, null);
  assert.equal(sh.sites, null);
  const none = P.shares({ ...totalsOnly[0], occurrences: 0 }, [{ ...totalsOnly[0], occurrences: 0 }], []);
  assert.equal(none.occurrences.pct, null, "no total gives no share, not 0%");
});

test("site share is the problem's part of that site's own issues, capped at 100", () => {
  const lvl = (a, aa, aria, bp) => ({ lvl_a: a, lvl_aa: aa, lvl_aria: aria, lvl_bp: bp });
  const inView = new Map([site(10, 100, lvl(60, 20, 0, 50)), site(11, 10, lvl(5, 0, 0, 0)), site(12, 5, { issues_available: false })].map(s => [String(s.id), s]));
  const link = P.aggregate(rules, inView, guide).find(r => r.id === "1");
  assert.equal(link.sites.find(s => s.site.id === 10).siteShare, 50, "40 of 80 target issues; best practices left out");
  assert.equal(link.sites.find(s => s.site.id === 11).siteShare, 100, "15 found but the site reports 5: capped");
  const land = P.aggregate(rules, inView, guide).find(r => r.id === "2");
  assert.equal(land.sites[0].siteShare, null, "no issue counts for the site");
  assert.equal(P.siteOccurrences(inView.get("10"), "all"), 130);
});

test("training brief carries the share line", () => {
  const rows = P.aggregate(rules, sites, guide);
  const link = rows.find(r => r.id === "1");
  const text = P.brief(link, guide, 3, "All sites", P.shares(link, rows, [...sites.values()]));
  assert.match(text, /Share: 64% of target issues \(Level A, AA and ARIA\) and 33\.9% of pages checked in these sites\./);
});

test("issue type filter keeps only the chosen levels, and shares still count every level", () => {
  const rows = P.aggregate(rules, sites, guide);
  assert.deepEqual(P.ofLevels(rows, new Set()).map(r => r.id), ["1", "2", "4"], "no filter keeps every row");
  assert.deepEqual(P.ofLevels(rows, undefined).map(r => r.id), ["1", "2", "4"]);
  assert.deepEqual(P.ofLevels(rows, new Set(["ARIA"])).map(r => r.id), ["2"]);
  assert.deepEqual(P.ofLevels(rows, ["A", "AA"]).map(r => r.id), ["1", "4"]);
  assert.deepEqual(P.ofLevels(rows, ["BP"]), [], "no best-practice rows here");
  const link = rows.find(r => r.id === "1");
  assert.equal(P.shares(link, rows, [...sites.values()]).occurrences.total, 86, "the share's total uses every target row, not the filtered list");
});

test("points you can gain: shown per site, added up over the sites in view for the points sort", () => {
  const scored = [
    { rule_id: 1, title: "Link text", level: "A", sites: [[10, 40, 30, 0.89], [11, 15, 9, 0.71], [12, 3, 1, 0.2], [99, 5, 1, 1.2]] },
    { rule_id: 2, title: "Landmarks", level: "ARIA", sites: [[12, 30, 5, 1.58]] },
    { rule_id: 4, title: "Contrast", level: "AA", points_note: "Siteimprove scores colour contrast its own way.", sites: [[10, 900, 9, null], [11, 800, 8, null]] },
    { rule_id: 5, title: "Old snapshot", level: "A", sites: [[12, 2, 2]] },
  ];
  const rows = P.aggregate(scored, sites, guide);
  const row = id => rows.find(r => r.id === id);
  assert.equal(row("1").pointsPerSite, 0.6, "0.89, 0.71 and 0.2 over 3 sites; site 99 is not in view");
  assert.ok(Math.abs(row("1").pointsTotal - 1.8) < 1e-9, "added up for the sort");
  assert.equal(row("1").pointsSites, 3);
  assert.deepEqual(row("1").sites.map(s => s.points), [0.89, 0.71, 0.2]);
  assert.equal(row("2").pointsPerSite, 1.58);
  assert.equal(row("4").pointsPerSite, null, "no site has points: unknown, not zero");
  assert.equal(row("4").pointsTotal, null);
  assert.equal(row("4").pointsNote, "Siteimprove scores colour contrast its own way.");
  assert.equal(row("5").pointsPerSite, null, "snapshots without points stay unknown");
  assert.deepEqual(P.sortRows(rows, "points").map(r => r.id), ["1", "2", "4", "5"],
    "1.8 points over three sites before 1.58 on one; unknown last");
  assert.equal(P.hasPoints(rows), true);
  assert.equal(P.hasPoints(P.aggregate(rules, sites, guide)), false, "older rules.json has no points");
  const brief = P.brief(row("1"), guide, 3, "All sites");
  assert.match(brief, /Points you can gain toward the site target score: 0\.60 per site, across 3 sites\./);
  assert.doesNotMatch(brief, /median|average/i, "the figure isn't labelled");
  assert.doesNotMatch(P.brief(row("4"), guide, 3, "All sites"), /Points you can gain/);
});

test("only site-target problems (A, AA, ARIA) have points, even when the data carries others", () => {
  const scored = [
    { rule_id: 1, title: "Link text", level: "A", sites: [[10, 40, 30, 0.89]] },
    { rule_id: 2, title: "Landmarks", level: "ARIA", sites: [[12, 30, 5, 0.53]] },
    { rule_id: 53, title: "Headings", level: "BP", sites: [[10, 934, 30, 0.44], [11, 98, 9, 0.41]] },
  ];
  const rows = P.aggregate(scored, sites, guide);
  const row = id => rows.find(r => r.id === id);
  assert.equal(row("1").pointsPerSite, 0.89);
  assert.equal(row("2").pointsPerSite, 0.53);
  assert.equal(row("53").pointsPerSite, null, "best practices don't close the gap to the target score");
  assert.equal(row("53").pointsTotal, null);
  assert.deepEqual(row("53").sites.map(s => s.points), [null, null]);
  assert.match(row("53").pointsNote, /^Not part of the site target .* the gap between them stays the same\.$/);
  assert.deepEqual(P.sortRows(rows, "points").map(r => r.id), ["1", "2", "53"]);
});

test("the points order follows the sites in view, as with a platform or tag filter", () => {
  const scored = [
    { rule_id: 1, title: "Link text", level: "A", sites: [[10, 4, 3, 0.5], [11, 3, 2, 0.5], [12, 2, 1, 0.5]] },
    { rule_id: 2, title: "Landmarks", level: "ARIA", sites: [[12, 4, 3, 1.2]] },
  ];
  const inView = ids => new Map([...sites].filter(([id]) => ids.includes(id)));
  const order = ids => P.sortRows(P.aggregate(scored, inView(ids), guide), "points").map(r => `${r.id}: ${r.pointsPerSite}`);
  assert.deepEqual(order(["10", "11", "12"]), ["1: 0.5", "2: 1.2"], "1.5 points over three sites before 1.2 on one");
  assert.deepEqual(order(["11", "12"]), ["2: 1.2", "1: 0.5"], "with two sites in view, 1.2 on one beats 1.0 over two");
});
