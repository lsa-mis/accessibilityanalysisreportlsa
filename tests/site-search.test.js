// Checks for site-search.js, the Ctrl+K search on both pages, run against the
// stand-in page of page-stand-in.js.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { openPage } = require("./page-stand-in.js");

// A page with the search, opened from a button that has focus.
function searchPage(actions) {
  const page = openPage(["site-search.js"]);
  page.opener = page.document.createElement("button");
  page.document.body.appendChild(page.opener);
  page.opener.focus();
  page.context.SiteSearch.init({ sites: () => [], actions: () => actions });
  page.press = key => page.document.activeElement.fire("keydown", { key });
  return page;
}

test("the search hands focus back to where it was opened from before it runs an action", () => {
  const focusAtRun = [];
  const page = searchPage([{ label: "Open a panel", run: () => focusAtRun.push(page.document.activeElement) }]);
  page.context.SiteSearch.open();
  assert.notEqual(page.document.activeElement, page.opener, "the search box has focus while it is open");
  page.press("Enter");
  // A panel the action opens returns focus to what was focused when it opened.
  assert.deepEqual(focusAtRun, [page.opener]);
});

test("the search opens on top of a side panel opened since it was built", () => {
  const page = searchPage([]);
  page.context.SiteSearch.open();
  page.press("Escape");
  const overlay = page.document.body.children.find(child => child.className.includes("overlay--center"));
  // A side panel opens: it is added to the end of the page, over everything before it.
  const panel = page.document.createElement("div");
  page.document.body.appendChild(panel);
  page.context.SiteSearch.open();
  assert.equal(overlay.hidden, false);
  assert.equal(page.document.body.lastElementChild, overlay, "drawn above the panel, which shares its z-index");
});
