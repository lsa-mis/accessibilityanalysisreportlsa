// Progress over time page (progress.html). All comparison maths lives in
// ProgressCore; loading and the password gate live in ProgressClient.
(function () {
  "use strict";
  const core = ProgressCore, client = ProgressClient;
  const el = id => document.getElementById(id);
  const escape = value => String(value ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmt = (v, digits = 0) => v === null || v === undefined || Number.isNaN(v) ? "—" : Number(v).toLocaleString("en-US", { maximumFractionDigits: digits, minimumFractionDigits: digits });
  const pct = (v, digits = 1) => v === null || v === undefined ? "—" : fmt(v, digits) + "%";
  // Fewest decimals (1 to 3) at which scores that differ also read differently.
  const scoreDigits = values => {
    const distinct = new Set(values).size;
    return [1, 2].find(d => new Set(values.map(v => fmt(v, d))).size === distinct) || 3;
  };
  const signed = (v, digits = 0) => v === null || v === undefined ? "—" : (v > 0 ? "+" : v < 0 ? "−" : "±") + fmt(Math.abs(v), digits);
  const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  const SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const longDate = d => d ? `${MONTHS[Number(d.slice(5, 7)) - 1]} ${Number(d.slice(8, 10))}, ${d.slice(0, 4)}` : "—";
  const dayNum = d => Date.UTC(Number(d.slice(0, 4)), Number(d.slice(5, 7)) - 1, Number(d.slice(8, 10))) / 86400000;
  const comparable = e => !!e && e.eligible_count > 0;

  let entries = [], mapping = {}, fromE = null, toE = null, before = null, after = null, comparison = null;
  let sort = "site", direction = 1, generation = 0, period = "month", tab = "overview", siteFilter = "all", showAllSites = false;
  // Where keyboard focus goes once the next comparison is drawn: an element's
  // id, or a function that returns the element. Set by the controls inside the
  // report that start a new comparison, because the report is hidden while
  // the snapshots load, and that drops focus from the control that was used.
  let focusAfterLoad = null;
  // Two saved snapshots are the least a comparison needs.
  const canCompare = () => entries.length >= 2;
  let issues = null, issueSort = "change", issueDirection = 1, issueFilter = "common";
  let picker = null, viewMonth = null, pickerOpener = null, exportTab = "summary", trendGeneration = 0;
  const platforms = new Set(), tags = new Set();
  let department = "", search = "";
  const cache = new Map();

  const filters = () => ({ platforms: [...platforms], tags: [...tags], department, search });
  const filterText = () => {
    const parts = [];
    parts.push(platforms.size ? "platform " + [...platforms].join(" or ") : "all platforms");
    if (tags.size) parts.push("labels " + [...tags].map(t => t.replace(/^tag:/, "")).join(" or "));
    parts.push(department ? "department " + department : "all departments");
    if (search) parts.push(`search “${search}”`);
    return parts.join(", ");
  };
  function error(message) { el("report-error").textContent = message; el("report-error").hidden = false; }
  // Moves keyboard focus to a table row, for "Show all", whose button is gone
  // once it has been used. Rows are not focusable otherwise.
  function focusRow(row) {
    if (!row) return;
    row.tabIndex = -1;
    row.focus();
  }

  async function snapshot(entry) {
    if (!cache.has(entry.path)) cache.set(entry.path, client.load(entry.path.replace(/\.json\.gz$/, "")).catch(failure => { cache.delete(entry.path); throw failure; }));
    return cache.get(entry.path);
  }

  // ------------------------------------------------------------ per-row metrics
  function metricRow(row, metric) {
    const old = row.before, current = row.after;
    if (metric === "target") return core.pair(old?.eligible ? old.target_percentage : null, current?.eligible ? current.target_percentage : null, row.matched ? 1 : 0);
    const value = site => site?.eligible && site.issues_reliable ? ["A", "AA", "ARIA"].reduce((n, level) => n + site.by_level[level][metric], 0) : null;
    return core.pair(value(old), value(current), row.matched ? 1 : 0);
  }
  // Ready for manual testing: each site's own line (93% LSA AEM, 98% others), from ProgressCore.
  const line = s => core.readyThreshold(s);
  const ready = s => !!s && s.eligible && s.target_percentage >= line(s);
  function classify(row) {
    if (!row.before) return "new";
    if (!row.after) return "gone";
    if (!row.matched) return "needs";
    return "matched";
  }
  function crossing(row) {
    if (!row.matched) return "";
    const was = row.before.target_percentage >= line(row.before), now = row.after.target_percentage >= line(row.after);
    return !was && now ? "up" : was && !now ? "down" : "";
  }
  const SITE_FILTERS = [
    ["all", "All", () => true],
    ["improved", "Improved", r => r.matched && (metricRow(r, "target").change || 0) > 0.05],
    ["slipped", "Slipped", r => r.matched && (metricRow(r, "target").change || 0) < -0.05],
    ["up", "Became ready", r => crossing(r) === "up"],
    ["down", "No longer ready", r => crossing(r) === "down"],
    ["needs", "Needs reliable data", r => classify(r) === "needs"],
    ["new", "Only at end", r => classify(r) === "new"],
    ["gone", "Only at start", r => classify(r) === "gone"],
    ["matched", "Matched", r => r.matched],
  ];

  // Issues tab. The default set matches the live snapshot's Common problems tab (everything but Level AAA).
  const ISSUE_FILTERS = [
    ["common", "Required and best practice", level => level !== "AAA"],
    ["required", "Required (A, AA, ARIA)", level => ["A", "AA", "ARIA"].includes(level)],
    ["bp", "Best practice", level => level === "BP"],
    ["aaa", "Level AAA", level => level === "AAA"],
  ];
  const LEVEL_NAMES = { A: "Level A", AA: "Level AA", ARIA: "ARIA", AAA: "Level AAA", BP: "Best practice" };
  // The plain-language title used on the Common problems tab, else Siteimprove's own title.
  const issueName = rule => globalThis.RuleGuidance?.rules?.[rule.id]?.plain || rule.title;

  function pill(value, goodWhenUp, text) {
    if (value === null || value === undefined) return `<span class="pill pill-flat">Not comparable</span>`;
    const v = Number(value);
    if (v === 0) return `<span class="pill pill-flat">${escape(text)} (no change)</span>`;
    const better = (v > 0) === goodWhenUp;
    return `<span class="pill ${better ? "pill-good" : "pill-bad"}">${v > 0 ? "↑" : "↓"} ${escape(text)} (${better ? "better" : "worse"})</span>`;
  }

  function metricPill(metric, goodWhenUp, text) {
    return metric.same_sites ? pill(metric.change, goodWhenUp, text)
      : `<span class="pill pill-flat">${metric.change === null ? "Not comparable" : escape(text)}</span>`;
  }
  function metricCoverage(metric) {
    return `${fmt(metric.before_count)} → ${fmt(metric.after_count)} sites with reliable data.${metric.same_sites ? " Same sites on both dates." : " Site coverage differs; changes are not a measure of fixes or regressions."}`;
  }
  function comparisonNote(c) {
    return `Each date is counted independently. Reliable scores: ${fmt(c.target.before_count)} of ${fmt(c.total_before)} sites on ${longDate(fromE.date)}; ${fmt(c.target.after_count)} of ${fmt(c.total_after)} on ${longDate(toE.date)}. Unavailable data is not zero.${c.target.same_sites ? " The same sites have reliable scores on both dates." : " Score coverage differs; changes are not a measure of improvement or regression."}`;
  }
  // "In plain words": one sentence on how readiness and the average score moved.
  function headline(c) {
    const at = c.ready, pp = c.target.change, days = dayNum(toE.date) - dayNum(fromE.date);
    const parts = [at.change === null || at.change === undefined ? `${fmt(at.after)} sites are ready for manual testing`
      : at.change > 0 ? `${fmt(at.change)} more ${at.change === 1 ? "site is" : "sites are"} ready for manual testing (${fmt(at.after)} in all)`
      : at.change < 0 ? `${fmt(-at.change)} fewer ${at.change === -1 ? "site is" : "sites are"} ready for manual testing (${fmt(at.after)} in all)`
      : `${fmt(at.after)} sites are ready for manual testing, as before`];
    if (c.target.after !== null && c.target.after !== undefined) {
      parts.push(pp === null || pp === undefined ? `the average score is ${pct(c.target.after)}`
        : Math.abs(pp) < 0.05 ? `the average score held at ${pct(c.target.after)}`
        : `the average score ${pp > 0 ? "rose" : "fell"} ${fmt(Math.abs(pp), 1)} points to ${pct(c.target.after)}`);
    }
    return `Over ${fmt(days)} ${days === 1 ? "day" : "days"}, ${parts.join(", and ")}.`;
  }
  // The screen's one-line version of comparisonNote; exports keep the full caveat.
  function coverageLine(c) {
    return `Scores counted for ${fmt(c.target.before_count)} of ${fmt(c.total_before)} sites on ${longDate(fromE.date)} and ${fmt(c.target.after_count)} of ${fmt(c.total_after)} on ${longDate(toE.date)}${c.target.same_sites ? ", the same sites on both dates" : ""}.`;
  }
  function inventoryChange(c) {
    const change = c.total_after - c.total_before;
    return change === 0 ? "No net change" : `${fmt(Math.abs(change))} ${change > 0 ? "more" : "fewer"} ${Math.abs(change) === 1 ? "site" : "sites"}`;
  }
  function inventoryNote(c) {
    return `Site inventory: ${fmt(c.total_before)} on ${longDate(fromE.date)} → ${fmt(c.total_after)} on ${longDate(toE.date)} (${signed(c.total_after - c.total_before)}). ${fmt(c.added)} only in the end-date selection; ${fmt(c.removed)} only in the start-date selection. Counts follow the active filters and include sites with running scans or unavailable scores. Only-in-start/end sites may reflect filter or label changes, not necessarily newly created or retired sites.`;
  }
  function renderInventory(c) {
    el("inventory-before").textContent = fmt(c.total_before);
    el("inventory-after").textContent = fmt(c.total_after);
    el("inventory-change").textContent = inventoryChange(c);
    for (const [id, label, count, where] of [
      ["inventory-only-end", "only at the end", c.added, "found on the end date but not the start"],
      ["inventory-only-start", "only at the start", c.removed, "found on the start date but not the end"],
    ]) {
      el(id).textContent = `${fmt(count)} ${label}`;
      el(id).setAttribute("aria-label", `${fmt(count)} ${label}: view the sites ${where}`);
      el(id).disabled = !count;
    }
  }
  function renderDateLabels() {
    document.querySelectorAll("[data-comparison-date]").forEach(node => {
      node.textContent = longDate(node.dataset.comparisonDate === "before" ? fromE.date : toE.date);
    });
  }

  // ------------------------------------------------------------ tabs
  const TABS = ["overview", "departments", "sites", "issues"];
  function setTab(name, focus) {
    tab = TABS.includes(name) ? name : "overview";
    for (const t of TABS) {
      el(`panel-${t}`).hidden = t !== tab;
      const b = document.querySelector(`.tab[data-tab="${t}"]`);
      if (b) b.setAttribute("aria-current", t === tab ? "page" : "false");
    }
    const hash = tab === "overview" ? "" : "#" + tab;
    if (location.hash !== hash) history.replaceState(null, "", location.pathname + location.search + hash);
    if (focus) el(`panel-${tab}`).focus();
  }

  // ------------------------------------------------------------ controls
  function renderControls() {
    const cal = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/></svg>';
    el("from-btn").innerHTML = `${cal}<span class="sr-only">Start date: </span>${escape(longDate(fromE?.date))}<span class="sr-only">. Change start date</span><span class="caret" aria-hidden="true"></span>`;
    el("to-btn").innerHTML = `${cal}<span class="sr-only">End date: </span>${escape(longDate(toE?.date))}<span class="sr-only">. Change end date</span><span class="caret" aria-hidden="true"></span>`;
    el("from-btn").setAttribute("aria-expanded", String(picker === "from"));
    el("to-btn").setAttribute("aria-expanded", String(picker === "to"));
    el("span-label").textContent = fromE && toE ? `${dayNum(toE.date) - dayNum(fromE.date)} days apart` : "";
    // A shortcut is only offered when there is a snapshot that far back from the end date.
    const missing = [];
    for (const b of document.querySelectorAll("#shortcuts button")) {
      const tooFar = canCompare() && !!toE && !periodStart(b.dataset.period);
      b.disabled = !canCompare() || !toE || tooFar;
      if (tooFar) missing.push(b.textContent.trim());
      b.setAttribute("aria-pressed", String(!b.disabled && b.dataset.period === period));
    }
    el("shortcut-note").hidden = !missing.length;
    el("shortcut-note").textContent = missing.length ? `${missing.join(", ").replace(/, ([^,]*)$/, " and $1")} ${missing.length === 1 ? "opens" : "open"} once there’s a snapshot that far back.` : "";

    // Platform inventory for each selected date, respecting every other filter.
    const counts = new Map();
    const inventory = before && after ? core.compareDates(before, after, mapping, { ...filters(), platforms: [] }) : null;
    for (const row of inventory?.rows || []) for (const side of ["before", "after"]) {
      if (!row[side]) continue;
      const p = core.platform(row[side]);
      if (!counts.has(p)) counts.set(p, { before: 0, after: 0 });
      counts.get(p)[side]++;
    }
    for (const p of platforms) if (!counts.has(p)) counts.set(p, { before: 0, after: 0 });
    const order = [...counts.keys()].sort((a, b) => counts.get(b).after - counts.get(a).after || a.localeCompare(b));
    const n = v => `<span class="tnum">(${fmt(v.before)} → ${fmt(v.after)})</span>`;
    el("filter-platform").innerHTML = `<button type="button" class="chip" data-platform="" aria-pressed="${!platforms.size}">All ${n({ before: inventory?.total_before || 0, after: inventory?.total_after || 0 })}</button>` +
      order.map(p => `<button type="button" class="chip" data-platform="${escape(p)}" aria-pressed="${platforms.has(p)}">${escape(p)} ${n(counts.get(p))}</button>`).join("");
    if (el("search").value !== search) el("search").value = search;

    const active = [];
    for (const p of platforms) active.push([`Platform: ${p}`, () => platforms.delete(p)]);
    for (const t of tags) active.push([`Label: ${t.replace(/^tag:/, "")}`, () => tags.delete(t)]);
    if (department) active.push([`Department: ${department}`, () => { department = ""; }]);
    if (search) active.push([`Search: “${search}”`, () => { search = ""; }]);
    el("active-filters").hidden = !active.length;
    el("active-filters")._items = active;
    el("active-filter-chips").innerHTML = active.map(([label], i) =>
      `<button type="button" class="active-chip" data-index="${i}" aria-label="Remove filter ${escape(label)}">${escape(label)}
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" aria-hidden="true"><path d="M18 6L6 18M6 6l12 12"/></svg></button>`).join("");

    const banner = el("not-comparable");
    const firstGood = entries.find(comparable);
    if (fromE && !comparable(fromE)) {
      banner.hidden = false;
      // Only rebuild when the date changes, so focus and screen readers aren't disturbed on every render.
      const key = `${fromE.date}|${toE?.date}`;
      if (banner.dataset.key !== key) {
        banner.dataset.key = key;
        const canSwitch = firstGood && firstGood !== toE && firstGood.date < toE.date;
        banner.innerHTML = `
          <svg class="notice-icon" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M12 8v4M12 16h.01"/></svg>
          <div class="notice-body">
            <h2 id="not-comparable-title">This start date can’t be compared</h2>
            <p>${escape(longDate(fromE.date))} is an older import without scan quality details. ${firstGood ? `Comparable snapshots start on <strong>${escape(longDate(firstGood.date))}</strong>.` : "No comparable snapshots yet."}</p>
            <div class="pill-row">
              ${canSwitch ? `<button type="button" class="btn btn-primary" id="use-first-comparable">Compare from ${escape(longDate(firstGood.date))} instead</button>` : ""}
              <button type="button" class="btn" id="choose-other-start">Choose another start date</button>
            </div>
          </div>`;
      }
    } else { banner.hidden = true; banner.dataset.key = ""; }
  }

  // ------------------------------------------------------------ calendar
  function renderPicker() {
    const box = el("date-picker");
    if (!picker) { box.hidden = true; box.innerHTML = ""; return; }
    box.hidden = false;
    const byDate = new Map(entries.map(e => [e.date, e]));
    const [y, m] = viewMonth.split("-").map(Number);
    const first = new Date(Date.UTC(y, m - 1, 1)), days = new Date(Date.UTC(y, m, 0)).getUTCDate();
    const firstMonth = entries[0].date.slice(0, 7), lastMonth = entries.at(-1).date.slice(0, 7);
    const lo = picker === "from" ? null : fromE?.date, hi = picker === "to" ? null : toE?.date;
    let count = 0;
    const cells = [];
    for (let i = 0; i < first.getUTCDay(); i++) cells.push(`<span aria-hidden="true"></span>`);
    for (let d = 1; d <= days; d++) {
      const date = `${viewMonth}-${String(d).padStart(2, "0")}`, e = byDate.get(date);
      const inRange = fromE && toE && date >= fromE.date && date <= toE.date;
      const label = `${longDate(date)}`;
      if (e && comparable(e) && (!lo || date > lo) && (!hi || date < hi)) {
        count++;
        const sel = date === fromE?.date ? " sel-from" : date === toE?.date ? " sel-to" : "";
        cells.push(`<button type="button" class="cal-day${sel}${inRange && !sel ? " in-range" : ""}" data-date="${date}" aria-label="${escape(label)}, snapshot available" ${sel ? 'aria-current="date"' : ""}>${d}</button>`);
      } else if (e && !comparable(e)) {
        cells.push(`<span class="cal-day old" title="${escape(label)}: older import, not comparable"><span aria-hidden="true">${d}</span><span class="sr-only">${escape(label)}, older import, not comparable</span></span>`);
      } else {
        const sel = date === fromE?.date ? " sel-from" : date === toE?.date ? " sel-to" : "";
        cells.push(`<span class="cal-day off${sel}${inRange && !sel ? " in-range" : ""}"><span aria-hidden="true">${d}</span><span class="sr-only">${escape(label)}, ${sel ? "selected" : "not available"}</span></span>`);
      }
    }
    box.innerHTML = `
      <div class="cal">
        <div class="cal-head">
          <button type="button" class="btn" id="cal-prev" aria-label="Previous month" ${viewMonth <= firstMonth ? "disabled" : ""}>‹</button>
          <div style="text-align:center">
            <h3 id="calendar-title" tabindex="-1">Choose the ${picker === "from" ? "start" : "end"} date</h3>
            <span class="muted" aria-live="polite">${MONTHS[m - 1]} ${y} · ${count} date${count === 1 ? "" : "s"} available</span>
          </div>
          <button type="button" class="btn" id="cal-next" aria-label="Next month" ${viewMonth >= lastMonth ? "disabled" : ""}>›</button>
        </div>
        <div class="cal-grid" aria-hidden="true">${["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].map(d => `<span class="cal-dow">${d}</span>`).join("")}</div>
        <div class="cal-grid" role="group" aria-label="${MONTHS[m - 1]} ${y}">${cells.join("")}</div>
      </div>
      <div class="cal-side">
        <p style="margin:0;font-weight:600">${picker === "from" ? "Only dates before the end date with a saved, comparable snapshot can be picked." : "Only dates after the start date with a saved, comparable snapshot can be picked."}</p>
        <ul class="cal-key">
          <li><span class="cal-day" style="border:2px solid var(--link);color:var(--navy);background:#fff" aria-hidden="true">12</span>Snapshot available</li>
          ${entries.some(e => !comparable(e)) ? `<li><span class="cal-day old" aria-hidden="true">12</span>Older import, not comparable</li>` : ""}
          <li><span class="cal-day off" aria-hidden="true">12</span>No snapshot</li>
          <li><span class="cal-day in-range" style="border:2px solid var(--link)" aria-hidden="true">12</span>Inside the current comparison</li>
        </ul>
        <div class="pill-row"><button type="button" class="btn" id="cal-close">Done</button></div>
        <span class="muted">Press Escape to close.</span>
      </div>`;
  }
  function openPicker(which) {
    if (picker === which) { closePicker(); return; }
    // Nothing to pick from before two snapshots are saved and a comparison is set up.
    const current = which === "from" ? fromE : toE;
    if (!canCompare() || !current) return;
    pickerOpener = el(which === "from" ? "from-btn" : "to-btn");
    picker = which;
    viewMonth = current.date.slice(0, 7);
    renderControls();
    renderPicker();
    el("calendar-title").focus();
  }
  function closePicker() {
    picker = null;
    renderControls();
    renderPicker();
    if (pickerOpener) pickerOpener.focus();
  }
  function shiftMonth(delta) {
    const [y, m] = viewMonth.split("-").map(Number);
    const d = new Date(Date.UTC(y, m - 1 + delta, 1));
    viewMonth = d.toISOString().slice(0, 7);
    renderPicker();
    el("calendar-title").focus();
  }

  // ------------------------------------------------------------ trend
  async function renderTrend() {
    const token = ++trendGeneration;
    // Only snapshots that can be compared are used. The chart draws the ones between
    // the selected start and end dates; the table lists all of them so any can be the start.
    const all = entries.filter(comparable);
    const pts = fromE && toE ? all.filter(e => e.date >= fromE.date && e.date <= toE.date) : all;
    const filter = filters();
    // Set at once, not after the snapshots load: loadComparison() may put focus
    // back on one of these buttons, and needs to know whether it can still be used.
    el("step-earlier").disabled = !fromE || !all.some(e => e.date < fromE.date);
    el("step-later").disabled = !fromE || !toE || !all.some(e => e.date > fromE.date && e.date < toE.date);
    el("trend-plot").setAttribute("aria-busy", "true");
    el("trend-plot").innerHTML = "<p>Loading filtered trend…</p>";
    el("trend-body").innerHTML = "";
    el("trend-summary").textContent = "";
    el("trend-max").textContent = el("trend-min").textContent = "";
    el("trend-x").innerHTML = "";
    let measures;
    try {
      const loaded = await Promise.all(all.map(e => snapshot(e)));
      if (token !== trendGeneration) return;
      measures = new Map(all.map((e, i) => [e, core.compareDates(loaded[i], loaded[i], mapping, filter)]));
    } catch (failure) {
      if (token !== trendGeneration) return;
      el("trend-plot").removeAttribute("aria-busy");
      el("trend-plot").textContent = `Filtered trend is unavailable: ${failure.message}`;
      el("trend-plot").setAttribute("aria-label", "Filtered trend unavailable");
      return;
    }
    el("trend-plot").removeAttribute("aria-busy");
    const value = e => measures.get(e).target.after;
    if (!pts.length) {
      el("trend-plot").innerHTML = `<p class="trend-empty">No comparable snapshots yet. The trend starts with the first nightly refresh that records scan quality details.</p>`;
      el("trend-plot").setAttribute("aria-label", "Trend: no comparable snapshots yet");
      el("trend-max").textContent = el("trend-min").textContent = "";
      el("trend-x").innerHTML = "";
      el("trend-summary").textContent = "";
      el("trend-body").innerHTML = `<tr><td colspan="5" class="empty">No comparable snapshots yet.</td></tr>`;
      return;
    }
    const vals = pts.map(value).filter(v => v !== null && v !== undefined);
    let lo = vals.length ? Math.min(...vals) : 0, hi = vals.length ? Math.max(...vals) : 1;
    // The scores fill between a quarter of the plot's height (changes of a few
    // hundredths of a point: a gentle slope, not a cliff and not a flat line) and
    // 70% of it (changes of a full point or more). Identical scores draw flat.
    const range = hi - lo;
    const height = range ? range / (0.25 + 0.45 * Math.min(1, range)) : 1;
    const mid = (hi + lo) / 2; lo = mid - height / 2; hi = mid + height / 2;
    if (hi > 100) { lo -= hi - 100; hi = 100; }
    const d0 = dayNum(pts[0].date), dN = dayNum(pts.at(-1).date);
    const span = Math.max(1, dN - d0);
    const x = e => pts.length === 1 ? 50 : (dayNum(e.date) - d0) / span * 100;
    const y = v => Math.max(5, Math.min(95, 100 - (v - lo) / (hi - lo) * 100));
    // Scores that sit close together get extra decimals, so they aren't all shown as the same number;
    // the chart's labels stop at two, and the table below keeps the full precision.
    const digits = scoreDigits(vals), show = v => pct(v, Math.min(digits, 2));
    const tableDigits = scoreDigits(all.map(value).filter(v => v !== null && v !== undefined));
    let path = "", prev = null;
    pts.forEach(e => {
      const v = value(e);
      if (v === null || v === undefined) { prev = null; return; }
      const gap = prev && dayNum(e.date) - dayNum(prev.date) > 10;
      path += `${!prev || gap ? "M" : "L"}${(x(e) * 10).toFixed(1)} ${(y(v) * 2.4).toFixed(1)} `;
      prev = e;
    });
    const bands = [];
    for (let i = 1; i < pts.length; i++) if (dayNum(pts[i].date) - dayNum(pts[i - 1].date) > 10) bands.push([x(pts[i - 1]), x(pts[i]) - x(pts[i - 1])]);
    el("trend-plot").setAttribute("aria-label", `Average score for the ${pts.length} snapshot${pts.length === 1 ? "" : "s"} in the selected comparison, from ${longDate(pts[0].date)} to ${longDate(pts.at(-1).date)}${vals.length ? `, ranging from ${show(Math.min(...vals))} to ${show(Math.max(...vals))}` : ", no reliable scores for these filters"}. Showing ${filterText()}. The data table below lists every snapshot, its coverage, and lets you start the comparison on any of them.`);
    el("trend-plot").innerHTML =
      bands.map(([l, w]) => `<div class="trend-band" style="left:${l.toFixed(2)}%;width:${w.toFixed(2)}%"><span>No snapshots</span></div>`).join("") +
      `<svg viewBox="0 0 1000 240" preserveAspectRatio="none" aria-hidden="true"><path d="${path}" fill="none" stroke="#00508F" stroke-width="2.5" vector-effect="non-scaling-stroke" stroke-linejoin="round"/></svg>` +
      // The score is printed beside each point (start and end only when the chart is crowded).
      pts.map(e => {
        const v = value(e);
        if (v === null || v === undefined || (pts.length > 8 && e !== fromE && e !== toE)) return "";
        const side = x(e) < 10 ? " l" : x(e) > 90 ? " r" : "", below = y(v) < 20 ? " below" : "";
        return `<span class="pt-label tnum${side}${below}" aria-hidden="true" style="left:${x(e).toFixed(2)}%;top:${y(v).toFixed(2)}%">${show(v)}</span>`;
      }).join("") +
      pts.map(e => {
        const v = value(e), isFrom = e === fromE, isTo = e === toE;
        if (v === null) return "";
        const cls = "pt" + (isFrom ? " from" : isTo ? " to" : "");
        const label = `${longDate(e.date)}, ${show(v)}${isFrom ? ", current start date" : isTo ? ", current end date" : toE && e.date < toE.date ? ", set as start date" : ""}`;
        // Dots are a mouse shortcut; the table below offers the same "start here" action with full-size buttons.
        return `<span class="${cls}" style="left:${x(e).toFixed(2)}%;top:${y(v).toFixed(2)}%" data-index="${entries.indexOf(e)}" title="${escape(label)}"></span>`;
      }).join("");
    // One plain sentence saying what the line shows.
    const a = value(pts[0]), b = value(pts.at(-1));
    if (pts.length < 2 || a === null || a === undefined || b === null || b === undefined) el("trend-summary").textContent = "";
    else {
      const change = b - a, changeDigits = Math.max(2, digits);
      const moved = Number(Math.abs(change).toFixed(changeDigits)) !== 0;
      // Two decimals at most here, unless a tiny change needs more to show; the axis and table keep the finer zoom.
      const d = Math.abs(change) >= 0.005 ? Math.min(digits, 2) : changeDigits;
      const brief = v => pct(v, d);
      el("trend-summary").textContent = `${moved ? `${change > 0 ? "Up" : "Down"} ${fmt(Math.abs(change), Math.max(d, 2))} points` : "No change"}, from ${brief(a)} to ${brief(b)}.${moved && range < 1 ? " Zoomed in to show the change." : ""}`;
    }
    if (!vals.length) el("trend-summary").textContent = "No reliable scores for the active filters in this date range.";
    el("trend-max").textContent = vals.length ? show(hi) : "";
    el("trend-min").textContent = vals.length ? show(lo) : "";
    // Short ranges get date labels; longer ranges get month labels.
    const ticks = [];
    if (span <= 62) {
      const step = Math.max(1, Math.ceil(pts.length / 7));
      pts.forEach((e, i) => { if (i % step === 0 || i === pts.length - 1) ticks.push([x(e), `${SHORT[Number(e.date.slice(5, 7)) - 1]} ${Number(e.date.slice(8, 10))}`]); });
      // The end date's label always shows; drop the one before it if the two would overlap.
      if (ticks.length > 1 && ticks.at(-1)[0] - ticks.at(-2)[0] < 9) ticks.splice(-2, 1);
    } else {
      const start = new Date(pts[0].date + "T00:00:00Z"); start.setUTCDate(1); start.setUTCMonth(start.getUTCMonth() + 1);
      for (let d = new Date(start); dayNum(d.toISOString().slice(0, 10)) <= dN; d.setUTCMonth(d.getUTCMonth() + 1)) {
        ticks.push([(dayNum(d.toISOString().slice(0, 10)) - d0) / span * 100, `${SHORT[d.getUTCMonth()]} ${d.getUTCFullYear()}`]);
      }
    }
    el("trend-x").innerHTML = ticks.map(([px, label]) => `<span style="left:${Math.max(4, Math.min(96, px)).toFixed(2)}%">${label}</span>`).join("");
    el("trend-body").innerHTML = [...all].reverse().map(e => {
      const notes = [e === fromE ? "Start date" : "", e === toE ? "End date" : "", e.historical ? "Imported snapshot" : "Nightly snapshot"].filter(Boolean).join("; ");
      const canStart = toE && e.date < toE.date && e !== fromE;
      const measure = measures.get(e);
      return `<tr><td>${escape(longDate(e.date))}</td><td class="num tnum">${pct(value(e), tableDigits)}</td><td class="num tnum">${fmt(measure.target.after_count)} of ${fmt(measure.total_after)}</td><td>${escape(notes)}</td>
        <td>${canStart ? `<button type="button" class="btn" data-start-index="${entries.indexOf(e)}" aria-label="Start the comparison on ${escape(longDate(e.date))}">Start here</button>` : ""}</td></tr>`;
    }).join("");
  }

  // ------------------------------------------------------------ report
  function render() {
    renderControls();
    if (!before || !after) return;
    comparison = core.compareDates(before, after, mapping, filters());
    const c = comparison;
    el("report").hidden = false;
    renderDateLabels();
    renderInventory(c);
    el("live-status").textContent = `Comparing ${longDate(fromE.date)} to ${longDate(toE.date)}, ${filterText()}. ${inventoryChange(c)}.`;
    el("comparison-context").textContent = "Nightly snapshots, dated in Detroit time. Today’s department list is used for both dates.";
    el("comparison-coverage").textContent = coverageLine(c);
    el("departments-note").textContent = comparisonNote(c);
    el("sites-note").textContent = comparisonNote(c);
    const at = c.ready, occ = c.headline_occurrences;
    const occPct = occ.change === null || !occ.before ? null : occ.change / occ.before * 100;
    const pp = c.target.change;
    const setAside = c.added + c.removed + c.gaps;
    el("headline").textContent = headline(c);
    // Each card: the number, where it started and the change. Coverage is said once, in the strip above.
    const card = (title, now, from, delta, extra = "") => `<div class="card kpi"><h3>${escape(title)}</h3>
      <div class="pill-row" style="align-items:baseline"><span class="kpi-value tnum">${escape(now)}</span><span class="muted tnum">from ${escape(from)}</span></div>${delta}${extra}</div>`;
    // Sites that crossed the ready line between the dates, among sites with a score on both.
    const crossing = (filter, n, arrow, words) => `<button type="button" class="kpi-cross__btn kpi-cross__btn--${filter}" data-site-filter="${filter}"
      aria-label="${fmt(n)} ${words}: view these sites">${arrow} <strong class="tnum" id="wp-${filter}">${fmt(n)}</strong> ${words}</button>`;
    const crossings = c.ready_matched
      ? `<div class="kpi-cross">${crossing("up", c.newly_ready, "↑", "became ready")}${crossing("down", c.regressed, "↓", "no longer ready")}</div>`
      : `<span class="muted kpi-note">Crossings need scores on both dates.</span>`;
    el("metrics").innerHTML = [
      card("Sites ready for manual testing", fmt(at.after), fmt(at.before), metricPill(at, true, `${signed(at.change)} sites`),
        `<span class="muted kpi-note">93%+ for LSA AEM, 98%+ for others</span>${crossings}`),
      card("Average score", pct(c.target.after), pct(c.target.before), metricPill(c.target, true, `${signed(pp, 2)} points`)),
      card("Issues (occurrences)", fmt(occ.after), fmt(occ.before), metricPill({ ...occ, change: occPct }, false, `${signed(occPct, 1)}% detected`)),
    ].join("");

    const total = c.matched + setAside || 1;
    const cov = [
      ["matched", "Matched", "Reliable data on both dates", c.matched, "#00274C"],
      ["needs", "Needs reliable data", "Estimated, failed check or older import", c.gaps, "#B05A0C"],
      ["new", "Only in end-date selection", "Newly observed or outside the start-date filters", c.added, "#4F7FB0"],
      ["gone", "Only in start-date selection", "Not observed at the end or outside its filters", c.removed, "#6B7684"],
    ];
    el("coverage-bar").innerHTML = cov.map(([, , , n, color]) => `<span style="width:${(n / total * 100).toFixed(2)}%;background:${color}"></span>`).join("");
    el("coverage").innerHTML = cov.map(([key, label, desc, n, color]) =>
      `<li><button type="button" class="cov-row chev" data-site-filter="${key}" aria-label="${escape(`${label}: ${n} sites. ${desc}. Show these sites.`)}">
        <span class="sw" style="background:${color}"></span><span class="grow"><strong>${escape(label)}</strong><span class="muted" style="font-size:14px">${escape(desc)}</span></span>
        <strong class="tnum">${fmt(n)}</strong></button></li>`).join("");

    const extra = [["Level AAA occurrences", c.aaa_occurrences], ["Level AAA kinds of issues", c.aaa_issues], ["Best-practice occurrences", c.bp_occurrences],
      ["Best-practice kinds of issues", c.bp_issues], ["PDFs", c.pdf_count], ["PDFs to fix", c.pdfs_with_issues], ["Problems reported inside PDFs", c.pdf_total_issues]];
    el("supplementary-metrics").innerHTML = extra.map(([label, p]) =>
      `<tr><th scope="row">${escape(label)}</th><td class="num tnum">${fmt(p.before)}</td><td class="num tnum">${fmt(p.after)}</td><td class="num tnum">${signed(p.change)}</td><td>${escape(metricCoverage(p))}</td></tr>`).join("");

    const notes = [...new Set([before.quality_note, after.quality_note].filter(Boolean))];
    if (!occ.before_count || !occ.after_count) notes.push("Issue counts are unavailable for one or both dates; missing counts are not zero.");
    el("quality-note").textContent = notes.join(" ");
    el("quality-note").hidden = !notes.length;

    renderDepartments();
    renderSites();
    renderIssues();
    renderTrend();
    renderPicker();
  }

  function renderDepartments() {
    const names = [...new Set(comparison.rows.flatMap(row =>
      [row.before, row.after].filter(Boolean).map(site => core.department(site, mapping))
    ))].sort((a, b) => a === "Unmapped" ? 1 : b === "Unmapped" ? -1 : a.localeCompare(b));
    el("departments-body").innerHTML = names.length ? names.map(name => {
      const d = core.compareDates(before, after, mapping, { ...filters(), department: name });
      const at = d.ready, occ = d.headline_occurrences;
      const occPct = occ.change === null || !occ.before ? null : occ.change / occ.before * 100;
      return `<tr>
        <th scope="row"><button type="button" class="name-btn department-link" data-department="${escape(name)}">${escape(name)}</button>${name === "Unmapped" ? '<span class="site-url">No department assigned yet in the mapping file</span>' : ""}</th>
        <td class="num tnum">${fmt(d.total_before)} → ${fmt(d.total_after)}<span class="site-url">${escape(inventoryChange(d))}</span></td>
        <td class="tnum">${fmt(at.before)} → <strong>${fmt(at.after)}</strong></td>
        <td><span class="tnum">${pct(d.target.before)} → ${pct(d.target.after)}</span> ${metricPill(d.target, true, `${signed(d.target.change, 2)} points`)}<span class="site-url">${escape(metricCoverage(d.target))}</span></td>
        <td><span class="tnum">${fmt(occ.before)} → ${fmt(occ.after)}</span> ${metricPill({ ...occ, change: occPct }, false, `${signed(occPct, 1)}%`)}<span class="site-url">${escape(metricCoverage(occ))}</span></td>
        <td class="num tnum">${fmt(d.total_before - d.target.before_count)} → ${fmt(d.total_after - d.target.after_count)}</td></tr>`;
    }).join("") : `<tr><td colspan="6" class="empty">No departments match these filters.</td></tr>`;
  }

  function renderSites() {
    const counts = Object.fromEntries(SITE_FILTERS.map(([k, , f]) => [k, comparison.rows.filter(f).length]));
    el("site-filters").innerHTML = SITE_FILTERS.filter(([k]) => k !== "matched" || siteFilter === "matched").map(([k, label]) =>
      `<button type="button" class="chip" data-site-filter="${k}" aria-pressed="${siteFilter === k}">${escape(label)} <span class="tnum">(${counts[k]})</span></button>`).join("");
    const fn = (SITE_FILTERS.find(f => f[0] === siteFilter) || SITE_FILTERS[0])[2];
    const rows = comparison.rows.filter(fn).sort((a, b) => {
      if (sort === "site") return direction * (a.site.site_name || a.site.url || "").localeCompare(b.site.site_name || b.site.url || "");
      const x = metricRow(a, sort).change, y = metricRow(b, sort).change;
      if (x === null) return y === null ? 0 : 1;
      if (y === null) return -1;
      return direction * (x - y);
    });
    for (const header of document.querySelectorAll("th[data-sort]")) {
      if (header.dataset.sort === sort) header.setAttribute("aria-sort", direction === 1 ? "ascending" : "descending");
      else header.removeAttribute("aria-sort");
      const b = header.querySelector("button");
      b.querySelector(".arrow")?.remove();
      b.insertAdjacentHTML("beforeend", header.dataset.sort === sort
        ? `<span class="arrow" aria-hidden="true">${direction === 1 ? " ▲" : " ▼"}</span>`
        : `<span class="arrow sort-hint" aria-hidden="true"> ↕</span>`);
    }
    const shown = showAllSites ? rows : rows.slice(0, 100);
    const statusText = row => {
      const k = classify(row);
      if (k === "new") return row.reason || "Not observed on " + longDate(fromE.date);
      if (k === "gone") return row.reason || "Not observed on " + longDate(toE.date);
      if (k === "needs") return "Needs reliable data" + (row.reason ? ": " + row.reason : "");
      return row.before.issues_reliable && row.after.issues_reliable ? "Matched" : "Matched (issue counts not verified)";
    };
    el("sites-body").innerHTML = shown.length ? shown.map(row => {
      const t = metricRow(row, "target"), o = metricRow(row, "occurrences");
      const safeURL = core.webAddress(row.site.url);
      return `<tr>
        <td><strong>${escape(row.site.site_name || row.site.url)}</strong>${ready(row.after) ? ' <span class="pill pill-ready">Ready for manual testing</span>' : ""}${safeURL ? `<a class="site-url" href="${escape(safeURL)}" target="_blank" rel="noopener">${escape(safeURL)}<span class="sr-only"> (opens in a new tab)</span></a>` : ""}</td>
        <td>${escape(row.department)}<span class="site-url">${escape(row.platform)}</span></td>
        <td class="num tnum">${pct(t.before)}</td><td class="num tnum">${pct(t.after)}</td>
        <td>${t.change === null ? "—" : pill(Number(t.change.toFixed(2)), true, `${signed(t.change, 2)} points`)}</td>
        <td class="num tnum">${fmt(o.before)}</td>
        <td class="num tnum">${fmt(o.after)}</td>
        <td>${o.change === null ? "—" : pill(o.change, false, signed(o.change))}</td>
        <td class="num tnum">${fmt(row.before?.pages)} → ${fmt(row.after?.pages)}</td>
        <td>${escape(statusText(row))}</td></tr>`;
    }).join("") : `<tr><td colspan="10" class="empty">No sites match these filters. <button type="button" class="link-btn" id="clear-from-table">Clear filters</button></td></tr>`;
    el("sites-count").textContent = `(${fmt(rows.length)})`;
    el("sites-caption").textContent = `Site comparison, ${longDate(fromE.date)} to ${longDate(toE.date)}, ${(SITE_FILTERS.find(f => f[0] === siteFilter) || SITE_FILTERS[0])[1]}, ${filterText()}`;
    el("sites-show-all").hidden = showAllSites || rows.length <= 100;
    el("sites-show-all").textContent = `Show all ${fmt(rows.length)} sites`;
  }

  // ------------------------------------------------------------ issues
  function sortedIssues(rules) {
    return [...rules].sort((a, b) => {
      const byName = issueName(a).localeCompare(issueName(b));
      return issueSort === "name" ? issueDirection * byName : issueDirection * (a[issueSort] - b[issueSort]) || byName;
    });
  }
  function renderIssues() {
    issues = core.issueChanges(before, after, mapping, filters());
    const ok = issues.before_count > 0 || issues.after_count > 0;
    el("issues-unavailable").hidden = ok;
    el("issues-content").hidden = el("export-issues-csv").hidden = !ok;
    if (!ok) {
      // Per-issue counts are saved with snapshots from the first entry flagged rule_counts on.
      const first = entries.find(e => e.rule_counts);
      const missing = [[fromE, before], [toE, after]].filter(([, s]) => !s.rules).map(([e]) => longDate(e.date));
      const canSwitch = first && after.rules && first !== fromE && first.date < toE.date;
      el("issues-count").textContent = "";
      el("issues-unavailable").innerHTML = `<p style="margin:0">${escape(
        missing.length ? `Counts for each issue were not saved on ${missing.join(" or ")}. ${first ? `They are saved with every snapshot from ${longDate(first.date)} on.` : "They start with the next nightly snapshot."}`
          : "No sites have reliable counts for each issue on either selected date.")}</p>
        ${canSwitch ? `<div class="pill-row no-print"><button type="button" class="btn btn-primary" id="issues-use-first">Compare from ${escape(longDate(first.date))} instead</button></div>` : ""}`;
      return;
    }
    el("issues-unavailable").innerHTML = "";
    const current = ISSUE_FILTERS.find(f => f[0] === issueFilter) || ISSUE_FILTERS[0];
    el("issue-filters").innerHTML = ISSUE_FILTERS.map(([key, label, accepts]) =>
      `<button type="button" class="chip" data-issue-filter="${key}" aria-pressed="${key === current[0]}">${escape(label)} <span class="tnum">(${issues.rules.filter(r => accepts(r.level)).length})</span></button>`).join("");
    const rows = sortedIssues(issues.rules.filter(r => current[2](r.level)));
    el("issues-count").textContent = `(${fmt(rows.length)})`;
    el("issues-before-date").textContent = longDate(fromE.date);
    el("issues-after-date").textContent = longDate(toE.date);
    el("issues-note").textContent = issueCoverageNote();
    el("issues-caption").textContent = `Issue comparison, ${current[1]}, ${longDate(fromE.date)} to ${longDate(toE.date)}, ${filterText()}`;
    for (const header of document.querySelectorAll("th[data-issue-sort]")) {
      const active = header.dataset.issueSort === issueSort;
      if (active) header.setAttribute("aria-sort", issueDirection === 1 ? "ascending" : "descending");
      else header.removeAttribute("aria-sort");
      const b = header.querySelector("button");
      b.querySelector(".arrow")?.remove();
      b.insertAdjacentHTML("beforeend", active
        ? `<span class="arrow" aria-hidden="true">${issueDirection === 1 ? " ▲" : " ▼"}</span>`
        : `<span class="arrow sort-hint" aria-hidden="true"> ↕</span>`);
    }
    el("issues-body").innerHTML = rows.length ? rows.map(r => {
      const name = issueName(r), share = r.before ? r.change / r.before * 100 : null;
      return `<tr>
        <th scope="row">${escape(name)}${name !== r.title ? `<span class="site-url">Siteimprove: ${escape(r.title)}</span>` : ""}</th>
        <td>${escape(LEVEL_NAMES[r.level] || "—")}</td>
        <td class="num tnum">${fmt(r.before)}</td><td class="num tnum">${fmt(r.after)}</td>
        <td>${issues.same_sites ? pill(r.change, false, signed(r.change)) : `<span class="pill pill-flat">${r.change === null ? "Not comparable" : escape(signed(r.change))}</span>`}${share === null || !r.change ? "" : ` <span class="muted tnum" style="font-size:13px;white-space:nowrap">${signed(share, 1)}%</span>`}</td>
        <td class="num tnum">${fmt(r.sites_before)} → ${fmt(r.sites_after)}</td></tr>`;
    }).join("") : `<tr><td colspan="6" class="empty">No issues at this level on these sites.</td></tr>`;
  }

  function issueCoverageNote() {
    return `Reliable per-issue counts: ${fmt(issues.before_count)} of ${fmt(issues.before_total)} sites on ${longDate(fromE.date)}; ${fmt(issues.after_count)} of ${fmt(issues.after_total)} on ${longDate(toE.date)}. Each date is counted independently; unavailable counts are not zero. ${issues.same_sites ? "The same sites are counted on both dates. A drop is a net change, not verified fixes." : "Site coverage differs: changes in recorded totals are not a measure of fixes or regressions."}`;
  }

  // ------------------------------------------------------------ loading
  async function loadComparison() {
    const token = ++generation;
    // Belongs to this comparison only: a later one, or a failed one, drops it.
    const focusTarget = focusAfterLoad;
    focusAfterLoad = null;
    ++trendGeneration;
    before = after = comparison = issues = null;
    el("report").hidden = true;
    el("report-error").hidden = true;
    el("load-status").textContent = "Loading the selected snapshots…";
    renderControls();
    if (!fromE || !toE || fromE.date >= toE.date) {
      el("load-status").textContent = "Choose two saved dates, with the start before the end.";
      return;
    }
    try {
      const loaded = await Promise.all([snapshot(fromE), snapshot(toE)]);
      if (token !== generation) return;
      [before, after] = loaded;
      applyURLFilters();
      el("load-status").textContent = "";
      render();
      if (focusTarget) {
        // The control that was used, when it is still there and usable; else the summary.
        const wanted = typeof focusTarget === "function" ? focusTarget() : el(focusTarget);
        (wanted && document.contains(wanted) && !wanted.disabled ? wanted : el("summary-heading")).focus();
      }
    } catch (failure) {
      if (token === generation) { el("load-status").textContent = ""; error(failure.message); }
    }
  }

  let initialFilters = true;
  function applyURLFilters() {
    if (!initialFilters) return;
    initialFilters = false;
    const query = new URLSearchParams(location.search);
    for (const p of query.getAll("platform")) platforms.add(p);
    for (const t of query.getAll("tag")) tags.add(t);
    department = query.get("department") || "";
    search = query.get("search") || "";
  }

  // The snapshot a shortcut would start from, or null when none is saved that far back.
  function periodStart(p) {
    if (p === "start") return entries.find(comparable) || entries[0];
    const days = { week: 7, month: null, quarter: 91 }[p];
    if (days === null) return core.baseline(entries, toE, "month");
    const requested = new Date((dayNum(toE.date) - days) * 86400000).toISOString().slice(0, 10);
    return entries.filter(e => e.date <= requested).at(-1) || null;
  }
  function choosePeriod(p) {
    if (!canCompare() || !toE) return Promise.resolve();
    // A shortcut with no snapshot that far back is disabled; anything else that asks for it gets the full range.
    if (!periodStart(p)) p = "start";
    period = p;
    fromE = periodStart(p);
    if (p !== "start") {
      const days = { week: 7, month: null, quarter: 91 }[p];
      const requested = days === null ? null : new Date((dayNum(toE.date) - days) * 86400000).toISOString().slice(0, 10);
      const target = days === null ? null : requested;
      const first = entries.find(comparable);
      if (!comparable(fromE) && first && first.date < toE.date) {
        // A month (or week, or quarter) back is an older import: start from the first reliable snapshot.
        fromE = first;
        el("date-note").textContent = `Reliable data starts ${longDate(first.date)}, so the comparison starts there.`;
      } else {
        el("date-note").textContent = target && fromE.date !== target ? `Closest earlier snapshot: ${longDate(fromE.date)}.` : "";
      }
    }
    if (p === "start") el("date-note").textContent = `First reliable snapshot: ${longDate(fromE.date)}.`;
    return loadComparison();
  }

  // ------------------------------------------------------------ share / export
  function summary() {
    const c = comparison, at = c.ready, occ = c.headline_occurrences;
    const occPct = occ.change === null || !occ.before ? null : occ.change / occ.before * 100;
    return [
      `LSA accessibility progress: ${longDate(fromE.date)} to ${longDate(toE.date)}`,
      `Showing ${filterText()}. Today’s department list is used for both dates.`,
      `Snapshots pulled ${before.generated_at} and ${after.generated_at}.`,
      comparisonNote(c),
      "",
      `- Sites ready for manual testing (93%+ LSA AEM, 98%+ others): ${fmt(at.before)} to ${fmt(at.after)} (${signed(at.change)}). ${metricCoverage(at)}`,
      `- Average score: ${pct(c.target.before)} to ${pct(c.target.after)} (${signed(c.target.change, 2)} percentage points). ${metricCoverage(c.target)}`,
      `- Detected Level A, AA and ARIA issues: ${fmt(occ.before)} to ${fmt(occ.after)} (${signed(occPct, 1)}%). ${metricCoverage(occ)} Net detected change, not verified fixes.`,
      c.ready_matched ? `- Sites that became ready: ${fmt(c.newly_ready)}; no longer ready: ${fmt(c.regressed)}.` : "",
      inventoryNote(c),
      "",
      el("quality-note").hidden ? "" : el("quality-note").textContent,
      el("refresh-warning").hidden ? "" : el("refresh-warning").textContent,
      "The score tracks progress; it is not proof of compliance or manual testing.",
    ].filter((line, i, all) => line !== "" || (all[i - 1] !== "" && i > 0)).join("\n");
  }
  function csvLines() {
    const rows = summary().split("\n").filter(Boolean).map(line => ["Report context", line]);
    const start = longDate(fromE.date), end = longDate(toE.date);
    rows.push([], ["Site", "URL", "Platform", "Department", `Score on ${start}`, `Score on ${end}`, "Score change (points)",
      `Issues on ${start} (A+AA+ARIA)`, `Issues on ${end}`, "Issue change", `Kinds of issues on ${start}`, `Kinds of issues on ${end}`, "Kinds of issues change",
      `Pages on ${start}`, `Pages on ${end}`, "Status", `Ready for manual testing on ${end}`, "Earlier last check", "Later last check"]);
    for (const row of comparison.rows) {
      const t = metricRow(row, "target"), o = metricRow(row, "occurrences"), i = metricRow(row, "issues");
      rows.push([row.site.site_name, row.site.url, row.platform, row.department, t.before, t.after, t.change, o.before, o.after, o.change,
        i.before, i.after, i.change, row.before?.pages, row.after?.pages, row.reason || (row.matched ? "Matched" : ""), ready(row.after) ? "Yes" : "",
        row.before?.last_crawl, row.after?.last_crawl]);
    }
    return rows.map(row => row.map(core.csvCell).join(","));
  }
  function issueCsvLines() {
    const rows = [
      ["Report context", `LSA accessibility progress by issue: ${longDate(fromE.date)} to ${longDate(toE.date)}`],
      ["Report context", `Showing ${filterText()}. Snapshots pulled ${before.generated_at} and ${after.generated_at}.`],
      ["Report context", inventoryNote(comparison)],
      ["Report context", issueCoverageNote()],
      [],
      ["Issue", "Siteimprove check", "Siteimprove rule ID", "Level", `Occurrences on ${longDate(fromE.date)}`, `Occurrences on ${longDate(toE.date)}`, "Change", `Sites with it on ${longDate(fromE.date)}`, `Sites with it on ${longDate(toE.date)}`],
    ];
    for (const r of sortedIssues(issues.rules)) {
      rows.push([issueName(r), r.title, r.id, LEVEL_NAMES[r.level] || "", r.before, r.after, r.change, r.sites_before, r.sites_after]);
    }
    return rows.map(row => row.map(core.csvCell).join(","));
  }
  function download(lines, kind) {
    const url = URL.createObjectURL(new Blob(["﻿" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" }));
    const anchor = document.createElement("a");
    anchor.href = url; anchor.download = `lsa-progress-${kind}${before.reporting_date}-to-${after.reporting_date}.csv`;
    document.body.appendChild(anchor); anchor.click(); anchor.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  function exportCSV() { if (comparison) download(csvLines(), ""); }
  function exportIssuesCSV() { if (issues && (issues.before_count || issues.after_count)) download(issueCsvLines(), "issues-"); }
  function openExport() {
    if (!comparison) return;
    SitePanel.open({
      title: "Share this comparison",
      closeLabel: "Close share panel",
      build(body) {
        const draw = () => {
          const text = exportTab === "csv" ? csvLines().join("\n") : summary();
          body.innerHTML = `
            <p class="muted" style="margin:0">Everything you share carries the dates, filters, each date’s coverage and caveats, so numbers can’t travel without context.</p>
            <div class="seg" role="group" aria-label="Format">
              <button type="button" data-export-tab="summary" aria-pressed="${exportTab === "summary"}">Summary</button>
              <button type="button" data-export-tab="csv" aria-pressed="${exportTab === "csv"}">CSV of sites</button>
            </div>
            <label for="export-text" style="font-weight:700">${exportTab === "csv" ? "CSV of every site in this comparison" : "Plain-language summary"}</label>
            <textarea id="export-text" class="export-text" readonly></textarea>
            <div class="pill-row">
              <button type="button" class="btn btn-primary" id="copy-summary">${exportTab === "csv" ? "Copy CSV" : "Copy summary"}</button>
              <button type="button" class="btn" id="panel-download">Download CSV</button>
              <button type="button" class="btn" id="print-report">Print report</button>
              <span id="copy-result" role="status" aria-live="polite" style="font-weight:600;color:var(--good)"></span>
            </div>`;
          body.querySelector("#export-text").value = text;
          body.querySelectorAll("[data-export-tab]").forEach(b => b.addEventListener("click", () => { exportTab = b.dataset.exportTab; draw(); body.querySelector(`[data-export-tab="${exportTab}"]`).focus(); }));
          body.querySelector("#copy-summary").addEventListener("click", async () => {
            try { await navigator.clipboard.writeText(text); body.querySelector("#copy-result").textContent = "Copied to clipboard."; }
            catch { body.querySelector("#copy-result").textContent = "Copy is blocked in this browser. Select the text above and copy it instead."; }
          });
          body.querySelector("#panel-download").addEventListener("click", exportCSV);
          body.querySelector("#print-report").addEventListener("click", () => { SitePanel.close(); setTimeout(() => window.print(), 50); });
        };
        draw();
      },
    });
  }

  // ------------------------------------------------------------ start
  async function start() {
    // The search first, so that it works however far the page gets. It offers
    // only what can be done now: a period with a snapshot that far back, as
    // the shortcut buttons, and the rest once a comparison is on the page.
    SiteSearch.init({
      sites: () => (comparison ? comparison.rows : []).map(row => {
        const s = row.after || row.before, t = row.after?.eligible ? row.after.target_percentage : null;
        return {
          label: s.site_name || s.url, sub: [s.url, row.platform, row.department, ready(row.after) ? "Ready for manual testing" : ""].filter(Boolean).join(" · "),
          pill: t === null ? "No score" : pct(t), pillClass: t === null ? "pill-flat" : t >= 95 ? "pill-good" : "pill-bad",
          search: `${s.site_name || ""} ${s.url || ""}`.toLowerCase(),
          run: () => { search = s.site_name || s.url; siteFilter = "all"; render(); setTab("sites"); el("sites-heading").focus(); },
        };
      }).sort((a, b) => a.label.localeCompare(b.label)),
      actions: () => [
        ...(canCompare() && toE ? [["week", "Compare with last week"], ["month", "Compare with last month"]]
          .filter(([p]) => periodStart(p)).map(([p, label]) => ({ label, run: () => choosePeriod(p) })) : []),
        ...(comparison ? [
          { label: "Show departments", run: () => setTab("departments", true) },
          { label: "Show changes by issue", run: () => setTab("issues", true) },
          { label: "Show sites that slipped", run: () => { siteFilter = "slipped"; render(); setTab("sites", true); } },
          { label: "Show sites that became ready for manual testing", run: () => { siteFilter = "up"; render(); setTab("sites", true); } },
          { label: "Share or export this comparison", run: openExport },
          { label: "Clear search and filters", run: () => { platforms.clear(); tags.clear(); department = ""; search = ""; siteFilter = "all"; render(); } },
        ] : []),
        { label: "Go to the live snapshot", run: () => { location.href = "data.html"; } },
      ],
    });
    try {
      const [index, departments, status] = await Promise.all([client.load("history/index"), client.load("departments"), client.load("refresh-status")]);
      if (index.schema_version !== 1) throw new Error("Unsupported history schema.");
      entries = core.since(core.daily(index.entries)); mapping = departments;
      if (!entries.length) { el("load-status").textContent = "No snapshots have been saved yet."; return; }
      toE = entries.at(-1);
      el("latest-date").textContent = longDate(toE.date);
      const warning = client.freshness(toE, status);
      el("refresh-warning").textContent = warning; el("refresh-warning").hidden = !warning;
      el("refresh-meta").textContent = `Latest snapshot pulled ${toE.generated_at}. Siteimprove data is pulled every night at 2 a.m. Detroit time.`;
      if (/^https:\/\//.test(status.run_url || "")) {
        const link = document.createElement("a"); link.href = status.run_url; link.textContent = " See the latest refresh run.";
        el("refresh-meta").append(link);
      }
      setTab(location.hash.slice(1));
      if (!canCompare()) {
        // The dates, shortcuts and filters stay hidden: there is nothing to choose yet.
        el("load-status").textContent = `Only one snapshot has been saved so far, on ${longDate(toE.date)}. Progress over time needs two: the next nightly refresh saves the second.`;
        return;
      }
      el("compare").hidden = false;
      await choosePeriod("month");
    } catch (failure) {
      el("load-status").textContent = "";
      error(`${failure.message}. Nothing has been made up: history must be collected or imported before progress can be shown.`);
    }
  }

  // ------------------------------------------------------------ events
  document.addEventListener("DOMContentLoaded", () => {
    el("from-btn").addEventListener("click", () => openPicker("from"));
    el("to-btn").addEventListener("click", () => openPicker("to"));
    el("date-picker").addEventListener("click", e => {
      const day = e.target.closest("button[data-date]");
      if (day) {
        const entry = entries.find(x => x.date === day.dataset.date);
        if (picker === "from") fromE = entry; else toE = entry;
        period = "custom";
        el("date-note").textContent = "";
        closePicker();
        loadComparison();
        return;
      }
      if (e.target.closest("#cal-prev")) shiftMonth(-1);
      else if (e.target.closest("#cal-next")) shiftMonth(1);
      else if (e.target.closest("#cal-close")) closePicker();
    });
    el("date-picker").addEventListener("keydown", e => { if (e.key === "Escape") { e.preventDefault(); closePicker(); } });
    el("shortcuts").addEventListener("click", e => { const b = e.target.closest("button[data-period]"); if (b) choosePeriod(b.dataset.period); });
    el("filter-platform").addEventListener("click", e => {
      const b = e.target.closest("button[data-platform]");
      if (!b) return;
      const p = b.dataset.platform;
      if (!p) platforms.clear(); else if (platforms.has(p)) platforms.delete(p); else platforms.add(p);
      showAllSites = false;
      render();
      const again = el("filter-platform").querySelector(`button[data-platform="${CSS.escape(p)}"]`);
      if (again) again.focus();
    });
    el("search").addEventListener("input", e => { search = e.target.value; showAllSites = false; render(); });
    el("active-filter-chips").addEventListener("click", e => {
      const b = e.target.closest("button[data-index]");
      if (!b) return;
      const item = el("active-filters")._items[Number(b.dataset.index)];
      if (item) { item[1](); render(); el("search").focus(); }
    });
    // Both "Clear filters" buttons disappear once the filters are cleared, so
    // focus moves on: to the search box from the row of active filters, to the
    // heading of the refilled table from the table's own button.
    const clearAll = focusId => {
      platforms.clear(); tags.clear(); department = ""; search = ""; siteFilter = "all";
      render();
      if (focusId) el(focusId).focus();
    };
    el("clear-filters").addEventListener("click", () => clearAll("search"));
    document.querySelector(".site-subnav__inner").addEventListener("click", e => { const b = e.target.closest(".tab[data-tab]"); if (b) setTab(b.dataset.tab); });
    window.addEventListener("hashchange", () => setTab(location.hash.slice(1)));
    el("not-comparable").addEventListener("click", e => {
      if (e.target.closest("#choose-other-start")) { openPicker("from"); return; }
      if (!e.target.closest("#use-first-comparable")) return;
      fromE = entries.find(comparable); period = "custom"; focusAfterLoad = "summary-heading";
      el("date-note").textContent = `Now comparing from ${longDate(fromE.date)}, the first snapshot that can be compared.`;
      loadComparison();
    });
    el("trend-body").addEventListener("click", e => {
      const b = e.target.closest("button[data-start-index]");
      if (!b) return;
      // The row's button goes with the redraw; the summary says what the new comparison shows.
      fromE = entries[Number(b.dataset.startIndex)]; period = "custom"; el("date-note").textContent = "";
      focusAfterLoad = "summary-heading";
      loadComparison();
    });
    el("trend-plot").addEventListener("click", e => {
      const b = e.target.closest("[data-index]");
      if (!b) return;
      const entry = entries[Number(b.dataset.index)];
      if (!comparable(entry) || entry.date >= toE.date) return;
      fromE = entry; period = "custom"; el("date-note").textContent = ""; loadComparison();
    });
    // Focus stays on the step button, so that it can be pressed again; at the
    // end of the range, where it is disabled, it moves to the other one.
    const afterStep = id => () => [el(id), el("step-earlier"), el("step-later")].find(b => !b.disabled) || null;
    el("step-earlier").addEventListener("click", () => {
      const options = entries.filter(x => comparable(x) && x.date < fromE.date);
      if (options.length) { fromE = options.at(-1); period = "custom"; focusAfterLoad = afterStep("step-earlier"); loadComparison(); }
    });
    el("step-later").addEventListener("click", () => {
      const next = entries.find(x => comparable(x) && x.date > fromE.date && x.date < toE.date);
      if (next) { fromE = next; period = "custom"; focusAfterLoad = afterStep("step-later"); loadComparison(); }
    });
    el("toggle-trend-table").addEventListener("click", () => {
      const wrap = el("trend-table-wrap"), open = wrap.hidden;
      wrap.hidden = !open;
      el("toggle-trend-table").setAttribute("aria-expanded", String(open));
      el("toggle-trend-table").textContent = open ? "Hide data table" : "Show data as a table";
    });
    document.addEventListener("click", e => {
      const f = e.target.closest("[data-site-filter]");
      if (f) {
        // A chip of the Sites tab is drawn again: focus goes to the chip that
        // now stands in its place. Any other way in leads to the table's heading.
        const chip = !!f.closest("#site-filters");
        siteFilter = f.dataset.siteFilter; showAllSites = false; render();
        if (tab !== "sites") setTab("sites");
        const again = chip && el("site-filters").querySelector(`[data-site-filter="${CSS.escape(siteFilter)}"]`);
        (again || el("sites-heading")).focus();
        return;
      }
      const d = e.target.closest("[data-department]");
      if (d) { department = d.dataset.department; siteFilter = "all"; render(); setTab("sites"); el("sites-heading").focus(); return; }
      if (e.target.closest("#clear-from-table")) clearAll("sites-heading");
      // "How these numbers work" opens the glossary, where the caveats live.
      if (e.target.closest("[data-open-glossary]")) {
        const glossary = document.querySelector("details.glossary");
        glossary.open = true;
        glossary.scrollIntoView({ block: "start" });
        glossary.querySelector("summary").focus();
      }
    });
    document.querySelectorAll("th[data-sort]").forEach(header => header.querySelector("button").addEventListener("click", () => {
      direction = sort === header.dataset.sort ? -direction : 1;
      sort = header.dataset.sort;
      if (comparison) renderSites();
    }));
    el("sites-show-all").addEventListener("click", () => {
      showAllSites = true;
      renderSites();
      // The button is gone: focus goes to the first site it brought into view.
      focusRow(el("sites-body").rows[100]);
    });
    document.querySelectorAll("th[data-issue-sort]").forEach(header => header.querySelector("button").addEventListener("click", () => {
      issueDirection = issueSort === header.dataset.issueSort ? -issueDirection : 1;
      issueSort = header.dataset.issueSort;
      if (comparison) renderIssues();
    }));
    el("issue-filters").addEventListener("click", e => {
      const b = e.target.closest("button[data-issue-filter]");
      if (!b) return;
      issueFilter = b.dataset.issueFilter;
      renderIssues();
      el("issue-filters").querySelector(`button[data-issue-filter="${issueFilter}"]`).focus();
    });
    el("issues-unavailable").addEventListener("click", e => {
      if (!e.target.closest("#issues-use-first")) return;
      fromE = entries.find(x => x.rule_counts); period = "custom"; focusAfterLoad = "issues-heading";
      el("date-note").textContent = `Now comparing from ${longDate(fromE.date)}, the first snapshot with counts for each issue.`;
      loadComparison();
    });
    el("export-issues-csv").addEventListener("click", exportIssuesCSV);
    el("export-csv").addEventListener("click", exportCSV);
    el("open-export").addEventListener("click", openExport);
    let printDetails = [];
    window.addEventListener("beforeprint", () => {
      printDetails = [...document.querySelectorAll("details")].map(detail => [detail, detail.open]);
      for (const [detail] of printDetails) detail.open = true;
    });
    window.addEventListener("afterprint", () => { for (const [detail, open] of printDetails) detail.open = open; });
    client.start(start);
  });
})();
