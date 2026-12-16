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
