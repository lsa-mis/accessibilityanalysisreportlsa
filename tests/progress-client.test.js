// Checks for progress-client.js: the password screen and the reading of data
// files, shared by data.html and progress.html. A stand-in for the page is
// enough (the form, fetch, the session's storage): the cryptography is the
// browser's own, which Node has too. Files are encrypted here the way
// scripts/encrypt_data.py does it, with far fewer iterations to keep the
// tests quick; the reader takes the count from each file. No real data.
const { test, afterEach } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { gzipSync } = require("node:zlib");

const ROOT = path.join(__dirname, "..");
const STORED = "lsa-dashboard-password";
const PASSWORD = "a made-up password", OTHER_PASSWORD = "another made-up password";
const SITES = { sites: [{ id: 1 }] }, RULES = { rules: [] }, OBSERVATION = { reporting_date: "2026-12-15", sites: [] };
const OBSERVATION_NAME = "history/20261215T072100Z-0123456789abcdef";
const FILES = { sites: SITES, rules: RULES, [OBSERVATION_NAME]: OBSERVATION };
const FAKED = ["document", "location", "sessionStorage", "fetch"];
const originals = FAKED.map(name => [name, Object.getOwnPropertyDescriptor(globalThis, name)]);

const b64 = bytes => Buffer.from(bytes).toString("base64");
const compressed = name => name.startsWith("history/") && name !== "history/index";

// Every file of one deploy: one password, one new salt, as encrypt_data.py writes them.
async function deploy(password, files = FILES) {
  const salt = crypto.getRandomValues(new Uint8Array(16)), iterations = 1000, published = {};
  const base = await crypto.subtle.importKey("raw", new TextEncoder().encode(password), "PBKDF2", false, ["deriveKey"]);
  const key = await crypto.subtle.deriveKey({ name: "PBKDF2", hash: "SHA-256", salt, iterations }, base,
    { name: "AES-GCM", length: 256 }, false, ["encrypt"]);
  for (const [name, content] of Object.entries(files)) {
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const plain = compressed(name) ? gzipSync(JSON.stringify(content)) : new TextEncoder().encode(JSON.stringify(content));
    const ct = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, plain);
    published[`data/${name}.enc.json`] = { salt: b64(salt), iv: b64(iv), iterations, ct: b64(ct),
      ...(compressed(name) ? { compression: "gzip" } : {}) };
  }
  return published;
}
// A local copy: the plain files, and no encrypted ones.
const plainFiles = (files = FILES) => Object.fromEntries(Object.entries(files).map(([name, content]) =>
  compressed(name) ? [`data/${name}.json.gz`, gzipSync(JSON.stringify(content))] : [`data/${name}.json`, Buffer.from(JSON.stringify(content))]));

// The parts of a page the reader touches. `published` maps addresses to
// what the host serves; replace it to publish again while the page is open.
function openPage(published, { hostname = "lsa-mis.github.io" } = {}) {
  const listeners = [], stored = new Map(), locked = new Set(["locked"]);
  const page = {
    published, asked: [], unlocks: 0, offline: false, stored,
    button: { disabled: false, textContent: "Unlock" },
    input: { value: "", focused: 0, focus() { this.focused += 1; }, select() {} },
    error: { textContent: "" },
    get locked() { return locked.has("locked"); },
    // What the browser does when the form is submitted. True when the page stopped the browser's own submission.
    submit(password) {
      if (password !== undefined) page.input.value = password;
      const event = { stopped: false, preventDefault() { this.stopped = true; } };
      listeners.forEach(listener => listener(event));
      return listeners.length > 0 && event.stopped;
    },
    onReady: () => { page.unlocks += 1; },
  };
  const parts = {
    "gate-form": { addEventListener: (type, listener) => { if (type === "submit") listeners.push(listener); }, querySelector: () => page.button },
    "gate-password": page.input, "gate-error": page.error,
  };
  const fakes = {
    document: { getElementById: id => parts[id], body: { classList: { remove: name => locked.delete(name) } } },
    location: { hostname },
    sessionStorage: { getItem: key => (stored.has(key) ? stored.get(key) : null), setItem: (key, value) => { stored.set(key, value); } },
    fetch: async (address, options) => {
      assert.deepEqual(options, { cache: "no-cache" }, "always the file as published now, not a kept copy");
      page.asked.push(address);
      if (page.offline) throw new TypeError("Failed to fetch");
      const body = page.published[address];
      if (body === undefined) return { ok: false, status: 404 };
      return { ok: true, status: 200, json: async () => structuredClone(body), arrayBuffer: async () => new Uint8Array(body).buffer };
    },
  };
  for (const [name, value] of Object.entries(fakes)) Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
  // A new copy of the script for every page, as a browser gives every page load.
  const script = require.resolve("../progress-client.js");
  delete require.cache[script];
  page.client = require(script);
  return page;
}
async function until(check, what) {
  for (let turn = 0; turn < 600; turn += 1) {
    if (check()) return;
    await new Promise(resolve => setTimeout(resolve, 5));
  }
  assert.fail(`Still waiting for ${what}`);
}
const settled = page => until(() => page.button.textContent === "Unlock" && !page.button.disabled, "the try to finish");
// Counts the keys made while `work` runs.
async function keysMade(work) {
  const real = crypto.subtle.deriveKey;
  let made = 0;
  crypto.subtle.deriveKey = function (...parameters) { made += 1; return real.apply(this, parameters); };
  try { await work(); } finally { delete crypto.subtle.deriveKey; }
  return made;
}

afterEach(() => {
  for (const [name, descriptor] of originals) {
    if (descriptor) Object.defineProperty(globalThis, name, descriptor); else delete globalThis[name];
  }
});

test("the password field has no name, so a submission by the browser itself has nothing to put in the address", () => {
  const pages = fs.readdirSync(ROOT).filter(name => name.endsWith(".html") && fs.readFileSync(path.join(ROOT, name), "utf8").includes('id="gate-form"'));
  assert.deepEqual(pages.sort(), ["data.html", "progress.html"]);
  for (const name of pages) {
    const html = fs.readFileSync(path.join(ROOT, name), "utf8");
    const form = html.match(/<form id="gate-form"[^>]*>[\s\S]*?<\/form>/)[0];
    assert.equal(form.match(/<input\b[^>]*>/g).length, 1, `${name}: one field, the password`);
    assert.doesNotMatch(form, /<(?:input|button|select|textarea)\b[^>]*\sname=/, `${name}: no field of the password form may have a name`);
    assert.match(form, /<input id="gate-password" type="password"/);
  }
});

test("both pages use this one password screen and reader", () => {
  const read = name => fs.readFileSync(path.join(ROOT, name), "utf8");
  const scripts = read("data.html").match(/<script src="[^"]+"/g).map(tag => tag.slice(13, -1));
  assert.ok(scripts.indexOf("progress-client.js") < scripts.indexOf("dashboard.js"), "data.html loads the reader first");
  const dashboard = read("dashboard.js");
  assert.match(dashboard, /^ProgressClient\.start\(load\);$/m);
  assert.match(dashboard, /const fetchData = \(name\) => ProgressClient\.load\(name\);/);
  assert.doesNotMatch(dashboard, /sessionStorage|crypto\.subtle|\.enc\.json/, "no second password screen in dashboard.js");
  assert.match(read("progress-page.js"), /client\.start\(start\);/);
});

test("the form is handled from the moment the script runs, before the page has started", async () => {
  const page = openPage(await deploy(PASSWORD));
  assert.equal(page.submit(PASSWORD), true, "stopped before start() was ever called");
  assert.equal(page.error.textContent, "Still loading. The dashboard unlocks as soon as it is ready.");
  assert.deepEqual(page.asked, [], "nothing is asked for until the page starts");
  assert.equal(page.locked, true);
  // The page is ready: the try that came early is made now.
  await page.client.start(page.onReady);
  await until(() => page.unlocks === 1, "the early try to unlock the page");
  assert.equal(page.locked, false);
  assert.equal(page.error.textContent, "");
  assert.equal(page.stored.get(STORED), PASSWORD, "kept for the session");
});

test("a page that stopped before it started keeps its message, and still never submits the form itself", async () => {
  const page = openPage(await deploy(PASSWORD));
  page.error.textContent = "A message the page wrote"; // start() is never called
  assert.equal(page.submit(PASSWORD), true);
  assert.equal(page.error.textContent, "A message the page wrote");
  assert.equal(page.locked, true);
});

test("an empty password is asked for and a wrong one refused", async () => {
  const page = openPage(await deploy(PASSWORD));
  await page.client.start(page.onReady);
  assert.equal(page.input.focused, 1, "the page opens with the password box ready");
  assert.equal(page.submit(""), true);
  assert.equal(page.error.textContent, "Enter the password.");
  assert.equal(page.submit(OTHER_PASSWORD), true);
  assert.equal(page.button.textContent, "Unlocking…");
  assert.equal(page.submit(OTHER_PASSWORD), true, "a second submit while the first is tried is stopped too");
  await settled(page);
  assert.equal(page.error.textContent, "Incorrect password. Try again.");
  assert.deepEqual([page.locked, page.unlocks, page.stored.size], [true, 0, 0]);
  await assert.rejects(page.client.load("sites"), /The dashboard is still locked/);
  page.submit(PASSWORD);
  await until(() => page.unlocks === 1, "the right password to unlock the page");
  assert.deepEqual(await page.client.load("sites"), SITES);
});

test("what is kept for the session is the password that opened the data, whatever the box holds by then", async () => {
  const page = openPage(await deploy(PASSWORD));
  await page.client.start(page.onReady);
  // Someone types on while the key is made: the box changes under the try.
  const real = crypto.subtle.deriveKey;
  crypto.subtle.deriveKey = function (...parameters) { page.input.value = "typed on"; return real.apply(this, parameters); };
  try {
    page.submit(PASSWORD);
    await until(() => page.unlocks === 1, "the page to unlock");
  } finally { delete crypto.subtle.deriveKey; }
  assert.equal(page.stored.get(STORED), PASSWORD);
});

test("a password is checked against the dashboard as it is published now, not as it was when the page opened", async () => {
  const page = openPage(await deploy(PASSWORD));
  await page.client.start(page.onReady);
  // The password screen stays open across a deploy: new salt, same password.
  page.published = await deploy(PASSWORD, { ...FILES, sites: { sites: [{ id: 2 }] } });
  page.submit(PASSWORD);
  await until(() => page.unlocks === 1, "the page to unlock");
  assert.deepEqual(await page.client.load("sites"), { sites: [{ id: 2 }] }, "the data of the new deploy opens");
  assert.deepEqual(await page.client.load("rules"), RULES);

  // And across a deploy that changed the password: the old one no longer unlocks.
  const later = openPage(await deploy(PASSWORD));
  await later.client.start(later.onReady);
  later.published = await deploy(OTHER_PASSWORD);
  later.submit(PASSWORD);
  await settled(later);
  assert.equal(later.error.textContent, "Incorrect password. Try again.");
  assert.equal(later.locked, true);
  later.submit(OTHER_PASSWORD);
  await until(() => later.unlocks === 1, "the new password to unlock the page");
  assert.deepEqual(await later.client.load(OBSERVATION_NAME), OBSERVATION);
});

test("each file is opened with a key made from its own salt, one key for each deploy", async () => {
  const first = await deploy(PASSWORD);
  const page = openPage(first);
  await page.client.start(page.onReady);
  page.submit(PASSWORD);
  await until(() => page.unlocks === 1, "the page to unlock");
  assert.equal(await keysMade(() => Promise.all(Object.keys(FILES).map(name => page.client.load(name)))), 0,
    "the key that unlocked the page opens the rest of that deploy");
  // The page is open when the nightly deploy publishes everything again.
  const second = await deploy(PASSWORD, { ...FILES, rules: { rules: [{ rule_id: 7 }] } });
  page.published = second;
  let loaded;
  assert.equal(await keysMade(async () => { loaded = await Promise.all(Object.keys(FILES).map(name => page.client.load(name))); }), 1,
    "one new key for the new deploy, however many files ask at once");
  assert.deepEqual(loaded, [SITES, { rules: [{ rule_id: 7 }] }, OBSERVATION]);
  // A host that still serves some files of the older deploy: both keys are kept.
  page.published = { ...second, "data/sites.enc.json": first["data/sites.enc.json"] };
  assert.equal(await keysMade(async () => { loaded = await Promise.all(["sites", "rules"].map(name => page.client.load(name))); }), 0);
  assert.deepEqual(loaded, [SITES, { rules: [{ rule_id: 7 }] }]);
});

test("a file published with another password says so; other failures are passed on as they are", async () => {
  const page = openPage(await deploy(PASSWORD));
  await page.client.start(page.onReady);
  page.submit(PASSWORD);
  await until(() => page.unlocks === 1, "the page to unlock");
  page.published = await deploy(OTHER_PASSWORD);
  await assert.rejects(page.client.load("sites"),
    { message: "The password no longer opens this data. Reload the page and enter the dashboard's current password" });
  await assert.rejects(page.client.load("history/index"), { message: "Unable to load data/history/index.enc.json: HTTP 404" });
  for (const name of ["../sites", "history/../sites", "sites.enc", "history/a/b", ""]) {
    await assert.rejects(page.client.load(name), { message: "Invalid data resource" });
  }
});

test("a password kept from earlier in the session opens the page without asking; one that has changed asks again", async () => {
  const published = await deploy(PASSWORD);
  const first = openPage(published);
  await first.client.start(first.onReady);
  first.submit(PASSWORD);
  await until(() => first.unlocks === 1, "the page to unlock");
  // The other page, or a reload, in the same session.
  const second = openPage(published);
  second.stored.set(STORED, PASSWORD);
  await second.client.start(second.onReady);
  assert.deepEqual([second.locked, second.unlocks, second.input.focused], [false, 1, 0]);
  assert.deepEqual(await second.client.load("sites"), SITES);
  const third = openPage(await deploy(OTHER_PASSWORD));
  third.stored.set(STORED, PASSWORD);
  await third.client.start(third.onReady);
  assert.deepEqual([third.locked, third.unlocks, third.input.focused], [true, 0, 1]);
  assert.equal(third.error.textContent, "Saved password could not unlock this deployment. Enter the current password.");
  third.submit(OTHER_PASSWORD);
  await until(() => third.unlocks === 1, "the current password to unlock the page");
  assert.equal(third.stored.get(STORED), OTHER_PASSWORD);
});

test("a start that failed can be tried again from the form", async () => {
  const page = openPage(await deploy(PASSWORD));
  page.offline = true;
  await page.client.start(page.onReady);
  assert.equal(page.error.textContent, "Unable to load encrypted dashboard: Failed to fetch");
  assert.equal(page.submit(PASSWORD), true);
  await settled(page);
  assert.equal(page.error.textContent, "Unable to load encrypted dashboard: Failed to fetch");
  assert.equal(page.locked, true);
  page.offline = false;
  page.submit(PASSWORD);
  await until(() => page.unlocks === 1, "the page to unlock once the host answers");
  assert.equal(page.error.textContent, "");
});

test("a local copy with no encrypted files reads the plain ones; any other host never does", async () => {
  for (const hostname of ["localhost", "127.0.0.1", "[::1]"]) {
    const page = openPage(plainFiles(), { hostname });
    await page.client.start(page.onReady);
    assert.deepEqual([page.locked, page.unlocks], [false, 1], hostname);
    assert.deepEqual(await page.client.load("sites"), SITES);
    assert.deepEqual(await page.client.load(OBSERVATION_NAME), OBSERVATION, "a compressed observation is unpacked");
    assert.deepEqual(page.asked, ["data/sites.enc.json", "data/sites.json", `data/${OBSERVATION_NAME}.json.gz`]);
  }
  const elsewhere = openPage(plainFiles());
  await elsewhere.client.start(elsewhere.onReady);
  assert.deepEqual([elsewhere.locked, elsewhere.unlocks], [true, 0]);
  assert.equal(elsewhere.error.textContent, "Unable to load encrypted dashboard: HTTP 404");
  elsewhere.submit(PASSWORD);
  await settled(elsewhere);
  assert.deepEqual(elsewhere.asked, ["data/sites.enc.json", "data/sites.enc.json"], "only ever the encrypted file");
  await assert.rejects(elsewhere.client.load("sites"), /The dashboard is still locked/);
});

test("the freshness warning: none for current data, one for a historical import, a failed refresh or old data", () => {
  const { client } = openPage({});
  const hoursAgo = hours => ({ generated_at: new Date(Date.now() - hours * 3600 * 1000).toISOString() });
  assert.equal(client.freshness(hoursAgo(2), { success: true }), "");
  assert.match(client.freshness(hoursAgo(2), { historical_only: true, success: true }), /^Historical import only\./);
  assert.match(client.freshness(hoursAgo(2), { success: false }), /^The latest refresh failed\./);
  assert.match(client.freshness(hoursAgo(31), { success: true }), /^Data is overdue:/);
});
