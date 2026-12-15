// Links into the Siteimprove app (my2.us.siteimprove.com): a site's issue
// list, and one issue (Siteimprove check) on one site, in Siteimprove's
// NextGen accessibility URL format. Works in the browser
// (window.SiteimproveLinks) and in Node tests (module.exports).
//
// The site number in the links is the dashboard's site ID, the ID the
// Siteimprove API returns. appSiteId() is the one place to change if the app
// needs a different number.
(function (root) {
  "use strict";

  const APP = "https://my2.us.siteimprove.com/Accessibility/";

  // Siteimprove's conformance codes. The site target (Title II: Level A, AA
  // and ARIA) is 0,1,3. Best practices are taken to be 4, after A, AA, AAA
  // and ARIA, the order Siteimprove lists them in (not yet confirmed).
  const CONFORMANCE = { A: 0, AA: 1, AAA: 2, ARIA: 3, BP: 4 };
  const TARGET_CONFORMANCE = "0,1,3";

  const digits = value => {
    const text = String(value ?? "").trim();
    return /^\d+$/.test(text) ? text : null;
  };

  // The number Siteimprove uses for the site: a site object or a bare ID.
  function appSiteId(site) {
    return digits(site && typeof site === "object" ? site.id : site);
  }

  // Issue types to Siteimprove's conformance filter, e.g. ["BP"] -> "4".
  // No types (or none Siteimprove knows) gives the site target, "0,1,3".
  function conformance(levels) {
    const codes = [...new Set([...(levels || [])].map(level => CONFORMANCE[level]))]
      .filter(code => code !== undefined).sort((a, b) => a - b);
    return codes.length ? codes.join(",") : TARGET_CONFORMANCE;
  }

  // The site's issues in Siteimprove, filtered to `levels` (default: the site target).
  function siteIssues(site, levels) {
    const id = appSiteId(site);
    if (!id) return null;
    return `${APP}${id}/NextGen/IssuesOverview/1?conformance=${conformance(levels)}&siteTargetIssueKinds=1&wcagVersion=21` +
      "&pageSegments=&issueKind=1&difficulty=&elementType=&responsibility=&siteTarget.wcagVersion=21" +
      "&siteTarget.conformanceLevels=0,1,3&siteTarget.issueKinds=1&siteTarget.scoreType=1&exceptTags=&includingTags=&tagFilterType=2";
  }

  // One issue (Siteimprove rule ID) on one site.
  function issue(site, ruleId) {
    const id = appSiteId(site), rule = digits(ruleId);
    if (!id || !rule) return null;
    return `${APP}${id}/NextGen/Issue/1?ruleId=${rule}&pageSegments=&issueKind=1&tagFilterType=2&conformance=` +
      "&siteTargetIssueKinds=1&wcagVersion=21&siteTarget.wcagVersion=21&siteTarget.conformanceLevels=0,1,3" +
      "&siteTarget.issueKinds=1&siteTarget.scoreType=1";
  }

  const api = { siteIssues, issue, conformance, appSiteId, CONFORMANCE };
  root.SiteimproveLinks = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
