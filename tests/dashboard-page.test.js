// Checks for dashboard.js, the live snapshot page, run against the stand-in
// page of page-stand-in.js: the rules behind its counts, filters and focus
// moves. Drawing and real focus need a browser (docs/development.md). The
// sites here are made up.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { openPage } = require("./page-stand-in.js");

function site(id, changes = {}) {
  const level = occurrences => ({ issues: 1, occurrences, pages: 2 });
  return {
    id, site_name: `Made-up site ${id}`, url: `https://example.edu/${id}/`, tags: ["tag:WP"], target_percentage: 96,
    scan_status: "ok", pages: 10, pages_with_issues: 4, issues_available: true, pdfs_available: true, pdf_count: 1, pdfs_with_issues: 1,
    by_level: { A: level(1), AA: level(2), ARIA: level(3), AAA: level(500), BP: level(40) }, ...changes,
  };
}

// The live snapshot page with these sites loaded, as load() leaves it.
function dashboard(sites = [site(1), site(2)]) {
  const page = openPage(["progress-core.js", "problems-core.js", "siteimprove-links.js", "rule-guidance.js", "dashboard.js"], {
    ProgressClient: { start() {}, load: async () => { throw new Error("no data in these tests"); } },
    SiteSearch: { init() {} },
    SitePanel: { open() {}, close() {} },
  });
  page.run(`state.sites = decorate(${JSON.stringify(sites)}); renderAll();`);
  page.$ = id => page.document.getElementById(id);
  // A click on the page whose target sits inside the element `inside` finds for a selector.
  page.click = inside => page.document.fire("click", { target: { closest: selector => inside(selector) || null } });
  return page;
}

test("\"All types\" counts best practices in the All sites table, its sorting and its CSV", () => {
  const page = dashboard();
  page.run("state.levelFilters.clear(); renderAll();"); // the "All types" tile empties the set
  assert.equal(page.run("selectedOccurrences(state.sites[0])"), 1 + 2 + 3 + 40, "A + AA + ARIA + best practices");
  assert.equal(page.run('sortValue(state.sites[0], "issues")'), 46);
  assert.match(page.$("sites-body").innerHTML, /<td class="num tnum">46<\/td>/);
  page.run("var downloaded = []; download = (name, lines) => downloaded.push(lines); exportCSV();");
  const [header, first] = page.run("downloaded[0]");
  const column = header.split(",").indexOf('"Issues (occurrences)"');
  assert.equal(first.split(",")[column], '"46"');
  // The default issue types, the site target, leave best practices out, as before.
  page.run("resetSet(state.levelFilters, DEFAULT_LEVELS); renderAll();");
  assert.equal(page.run('sortValue(state.sites[0], "issues")'), 6);
  // Only best practices.
  page.run('state.levelFilters.clear(); state.levelFilters.add("BP");');
  assert.equal(page.run("selectedOccurrences(state.sites[0])"), 40);
});

test("Reset all and the Search chip clear the Find a site box as well", () => {
  const page = dashboard();
  const box = page.$("search");
  const type = text => { box.value = text; box.fire("input", { target: box }); };
  type("made-up site 2");
  assert.equal(page.run("applyFilters().length"), 1);
  page.$("clear-filters").fire("click");
  assert.equal(page.run("state.search"), "");
  assert.equal(box.value, "", "the box no longer shows a search that is not applied");
  assert.equal(page.document.activeElement, page.$("filter-heading"), "Reset all hides itself: focus goes to the Filter heading");
  // The Search chip on its own.
  type("made-up");
  const chips = page.$("active-filters")._filters;
  const index = chips.findIndex(chip => chip.label.startsWith("Search"));
  assert.notEqual(index, -1);
  page.$("active-filter-chips").fire("click", { target: { closest: () => ({ dataset: { index: String(index) } }) } });
  assert.equal(box.value, "");
  assert.equal(page.run("applyFilters().length"), 2);
});

test("the empty table's Reset filters leaves focus on its tab", () => {
  const page = dashboard();
  page.run('setTab("sites"); state.search = "nothing matches this"; renderAll();');
  assert.match(page.$("sites-body").innerHTML, /data-clear-filters/);
  page.click(selector => selector === "[data-clear-filters]" && {});
  assert.equal(page.run("state.search"), "");
  assert.equal(page.document.activeElement, page.$("panel-sites"));
});

test("a problem opened from the Overview drops the who-fixes-it choice that could hide it", () => {
  const page = dashboard();
  page.run('state.problemAudience = "content"; state.levelFilters.clear(); state.levelFilters.add("AA");');
  const onOverview = { dataset: { problem: "57", level: "A" }, closest: selector => (selector === "#top-problems" ? {} : null) };
  page.click(selector => selector === "[data-problem]" && onOverview);
  assert.equal(page.run("state.problemSelected"), "57");
  assert.equal(page.run("state.tab"), "problems");
  assert.equal(page.run("state.problemAudience"), null, "the choice made on the other tab no longer hides it");
  assert.equal(page.run('state.levelFilters.has("A")'), true, "and its issue type is shown");
  assert.equal(page.document.activeElement, page.$("problem-title"), "focus goes to the problem's heading");
  // Chosen in the Common problems list itself, the choice made there stays.
  page.run('state.problemAudience = "content";');
  const inList = { dataset: { problem: "58", level: "BP" }, closest: () => null };
  page.click(selector => selector === "[data-problem]" && inList);
  assert.equal(page.run("state.problemSelected"), "58");
  assert.equal(page.run("state.problemAudience"), "content");
});

test("page and PDF totals cover the sites that have them, and are unknown, not zero, when none does", () => {
  const unknown = { pages: null, pages_with_issues: null, pdfs_with_issues: null };
  const cards = page => page.$("summary-cards").innerHTML;
  let page = dashboard([site(1), site(2, unknown)]);
  assert.match(cards(page), /Pages with issues<\/h3><span class="kpi-value tnum">4<\/span><span class="muted">out of 10 pages checked/);
  assert.match(cards(page), /Also 1 PDFs to fix\./);
  page = dashboard([site(1, unknown), site(2, unknown)]);
  assert.match(cards(page), /Pages with issues<\/h3><span class="kpi-value tnum">—<\/span><span class="muted">Page counts are not available for these sites/);
  assert.doesNotMatch(cards(page), /PDFs to fix/, "no PDF sentence when no site says how many PDFs need fixing");
  page = dashboard([site(1, { target_percentage: 99, pages: null })]);
  assert.equal(page.$("ready-count").textContent, "1");
  assert.equal(page.$("ready-pages").textContent, "—", "the ready sites' pages: unknown, not 0");
  assert.equal(page.$("filter-status").textContent.startsWith("1 site shown"), true, "one site, not 1 sites");
});

test("a site's address becomes a link in its panel only when it is a web address", () => {
  const panels = [];
  const page = openPage(["progress-core.js", "problems-core.js", "siteimprove-links.js", "rule-guidance.js", "dashboard.js"], {
    ProgressClient: { start() {}, load: async () => { throw new Error("no data in these tests"); } },
    SiteSearch: { init() {} },
    SitePanel: { open: options => panels.push(options), close() {} },
  });
  page.run(`state.sites = decorate(${JSON.stringify([site(1), site(2, { url: "javascript:alert(1)" }), site(3, { url: " https://example.edu/three/ " })])});`);
  const head = id => {
    page.run(`openSite(${id})`);
    const into = page.document.createElement("div");
    panels.at(-1).build(page.document.createElement("div"), into);
    return into.children;
  };
  const [link] = head(1);
  assert.deepEqual([link.localName, link.href], ["a", "https://example.edu/1/"]);
  const [text] = head(2);
  assert.equal(text.localName, "span", "an export-only row's text is shown, never linked");
  assert.equal(text.textContent, "javascript:alert(1)");
  assert.equal(text.href, undefined);
  assert.equal(head(3)[0].href, "https://example.edu/three/", "trimmed");
});
