// Checks for progress-page.js, the Progress over time page, run against the
// stand-in page of page-stand-in.js with progress.html's markup: what it
// offers with fewer than two snapshots, and where keyboard focus goes when a
// control redraws the report. The snapshots are made up.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { openPage } = require("./page-stand-in.js");

const level = occurrences => ({ issues: 1, occurrences });
function site(id, target) {
  return {
    key: `id:${id}`, id, site_name: `Made-up site ${id}`, url: `https://example.edu/${id}/`, tags: ["tag:WP-Sites"],
    target_percentage: target, eligible: true, reasons: [], issues_reliable: true, pdfs_reliable: true, scan_status: "ok", pages: 10,
    pdf_count: 1, pdfs_with_issues: 1, pdf_total_issues: 2, by_level: { A: level(1), AA: level(2), ARIA: level(3), AAA: level(4), BP: level(5) },
  };
}

// The page, unlocked, with one saved snapshot for each date (all on or after
// the tracking start), as it stands once its start() has finished.
async function progressPage(dates, { hash = "" } = {}) {
  const files = {
    "history/index": { schema_version: 1, entries: dates.map(date => ({ path: `history/${date}.json.gz`, date, generated_at: `${date}T07:00:00Z`, site_count: 2, eligible_count: 2 })) },
    departments: { by_id: {}, by_url: {} },
    "refresh-status": { success: true },
  };
  dates.forEach((date, i) => {
    files[`history/${date}`] = { schema_version: 1, generated_at: `${date}T07:00:00Z`, reporting_date: date, sites: [site(1, 90 + i), site(2, 95)] };
  });
  const seen = {};
  const page = openPage(["progress-core.js", "progress-page.js"], {
    ProgressClient: {
      start: ready => { seen.ready = ready; },
      load: async name => { if (!(name in files)) throw new Error(`Unable to load ${name}`); return structuredClone(files[name]); },
      freshness: () => "",
    },
    SiteSearch: { init: config => { seen.search = config; } },
    SitePanel: { open() {}, close() {} },
    RuleGuidance: { audiences: {}, rules: {} },
    location: { hash, search: "", pathname: "/progress.html", hostname: "localhost", href: "" },
  }, { markup: "progress.html" });
  page.document.fire("DOMContentLoaded");
  await seen.ready();
  page.$ = id => page.document.getElementById(id);
  // Copied out of the page's own realm, whose arrays deepEqual tells apart from these.
  page.actions = () => (seen.search ? Array.from(seen.search.actions(), action => action.label) : []);
  page.focused = () => page.document.activeElement;
  return page;
}
async function until(check, what) {
  for (let turn = 0; turn < 200; turn += 1) {
    if (check()) return;
    await new Promise(resolve => setTimeout(resolve, 2));
  }
  assert.fail(`Still waiting for ${what}`);
}

test("with fewer than two snapshots there is nothing to choose, and nothing that fails when used", async () => {
  const none = await progressPage([]);
  assert.equal(none.$("load-status").textContent, "No snapshots have been saved yet.");
  assert.equal(none.$("compare").hidden, true);
  none.$("from-btn").fire("click"); // the start-date button used to throw here
  assert.equal(none.$("date-picker").hidden, true);
  assert.deepEqual(none.actions(), ["Go to the live snapshot"], "the search works, and offers only what can be done");

  const one = await progressPage(["2026-12-01"]);
  assert.match(one.$("load-status").textContent, /^Only one snapshot has been saved so far, on December 1, 2026\. Progress over time needs two/);
  assert.equal(one.$("compare").hidden, true, "the dates, shortcuts and filters stay hidden");
  assert.equal(one.$("report").hidden, true);
  one.$("from-btn").fire("click");
  assert.equal(one.$("date-picker").hidden, true, "no calendar with nothing in it to pick");
  assert.deepEqual(one.actions(), ["Go to the live snapshot"]);

  const two = await progressPage(["2026-11-24", "2026-12-01"]);
  assert.equal(two.$("compare").hidden, false);
  assert.equal(two.$("report").hidden, false);
  // A week back has a snapshot, a month back does not: only what the shortcut buttons offer too.
  assert.deepEqual(two.actions(), ["Compare with last week", "Show departments", "Show changes by issue", "Show sites that slipped",
    "Show sites that became ready for manual testing", "Share or export this comparison", "Clear search and filters", "Go to the live snapshot"]);
});

test("both Clear filters buttons hand keyboard focus on", async () => {
  const page = await progressPage(["2026-11-24", "2026-12-01"]);
  const box = page.$("search");
  const type = text => { box.value = text; box.fire("input", { target: box }); };
  type("made-up site 1");
  page.$("clear-filters").fire("click");
  assert.equal(box.value, "");
  assert.equal(page.focused(), box, "from the row of active filters to Find a site");
  type("nothing matches this");
  assert.match(page.$("sites-body").innerHTML, /id="clear-from-table"/);
  page.document.fire("click", { target: { closest: selector => (selector === "#clear-from-table" ? {} : null) } });
  assert.equal(box.value, "");
  assert.equal(page.focused(), page.$("sites-heading"), "from the empty table to the heading of the refilled one");
});

test("Start here and the step buttons keep keyboard focus through the new comparison", async () => {
  const page = await progressPage(["2026-11-10", "2026-11-17", "2026-11-24", "2026-12-01"]);
  // "Start here" on November 17: its row is drawn again, so focus goes to the summary.
  page.$("trend-body").fire("click", { target: { closest: selector => (selector === "button[data-start-index]" ? { dataset: { startIndex: "1" } } : null) } });
  await until(() => page.focused() === page.$("summary-heading"), "focus on In plain words");
  // ← Earlier start reaches November 10, the first snapshot: it is disabled there, so focus moves to Later start →.
  page.$("step-earlier").focus();
  page.$("step-earlier").fire("click");
  await until(() => page.focused() !== page.$("step-earlier") || !page.$("step-earlier").disabled, "the earlier comparison");
  await until(() => page.focused() === page.$("step-later"), "focus on Later start");
  assert.equal(page.$("step-earlier").disabled, true);
  // Later start → stays where it is, enabled, ready to be pressed again.
  page.$("step-later").fire("click");
  await until(() => page.$("step-earlier").disabled === false, "the later comparison");
  await until(() => page.focused() === page.$("step-later"), "focus to stay on Later start");
});

test("a site filter chip on the Sites tab hands focus on instead of dropping it", async () => {
  const page = await progressPage(["2026-11-24", "2026-12-01"], { hash: "#sites" });
  const chip = { dataset: { siteFilter: "up" }, closest: selector => (selector === "#site-filters" ? page.$("site-filters") : null) };
  page.document.fire("click", { target: { closest: selector => (selector === "[data-site-filter]" ? chip : null) } });
  // In a browser focus lands on the chip drawn in its place; this stand-in
  // draws no chips, so it lands on the table's heading, the fallback.
  assert.equal(page.focused(), page.$("sites-heading"));
});
