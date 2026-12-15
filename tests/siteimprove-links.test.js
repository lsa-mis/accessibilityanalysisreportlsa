const test = require("node:test");
const assert = require("node:assert/strict");
const L = require("../siteimprove-links.js");

// The two link formats, copied from the Siteimprove app.
const SITE_ISSUES = "https://my2.us.siteimprove.com/Accessibility/1086197/NextGen/IssuesOverview/1?conformance=0,1,3&siteTargetIssueKinds=1&wcagVersion=21&pageSegments=&issueKind=1&difficulty=&elementType=&responsibility=&siteTarget.wcagVersion=21&siteTarget.conformanceLevels=0,1,3&siteTarget.issueKinds=1&siteTarget.scoreType=1&exceptTags=&includingTags=&tagFilterType=2";
const ISSUE_53 = "https://my2.us.siteimprove.com/Accessibility/1086197/NextGen/Issue/1?ruleId=53&pageSegments=&issueKind=1&tagFilterType=2&conformance=&siteTargetIssueKinds=1&wcagVersion=21&siteTarget.wcagVersion=21&siteTarget.conformanceLevels=0,1,3&siteTarget.issueKinds=1&siteTarget.scoreType=1";

test("site issue list matches Siteimprove's format and defaults to the site target", () => {
  assert.equal(L.siteIssues({ id: 1086197 }), SITE_ISSUES);
  assert.equal(L.siteIssues("1086197", []), SITE_ISSUES);
  assert.equal(L.siteIssues({ id: 1086197 }, new Set()), SITE_ISSUES);
});

test("issue page matches Siteimprove's format for each site and rule", () => {
  assert.equal(L.issue({ id: 1086197 }, 53), ISSUE_53);
  assert.equal(L.issue({ id: 25354447410 }, "57"), ISSUE_53.replace("/1086197/", "/25354447410/").replace("ruleId=53", "ruleId=57"));
});

test("issue types become Siteimprove's conformance filter", () => {
  assert.equal(L.conformance([]), "0,1,3");
  assert.equal(L.conformance(undefined), "0,1,3");
  assert.equal(L.conformance(["A"]), "0");
  assert.equal(L.conformance(new Set(["ARIA", "A"])), "0,3");
  assert.equal(L.conformance(["BP", "AA", "AA"]), "1,4");
  assert.equal(L.conformance(["A", "AA", "ARIA", "BP"]), "0,1,3,4");
  assert.equal(L.conformance(["unknown"]), "0,1,3", "unknown types fall back to the site target");
  const filtered = L.siteIssues({ id: 1086197 }, ["BP"]);
  assert.ok(filtered.includes("?conformance=4&"));
  assert.ok(filtered.includes("&siteTarget.conformanceLevels=0,1,3&"), "the site target itself never changes");
});

test("no link without a usable site ID or rule ID", () => {
  assert.equal(L.siteIssues({}), null);
  assert.equal(L.siteIssues({ id: null }), null);
  assert.equal(L.siteIssues({ id: "abc" }), null);
  assert.equal(L.siteIssues(null), null);
  assert.equal(L.issue({ id: 1086197 }, undefined), null);
  assert.equal(L.issue({ id: 1086197 }, "53&x=1"), null);
  assert.equal(L.issue({}, 53), null);
});
