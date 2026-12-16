// Reading the data files in the browser, for both pages (data.html and
// progress.html): the password screen, decrypting a published file,
// unpacking a gzip-compressed observation, and judging how fresh the data
// is. scripts/encrypt_data.py writes the encrypted files; docs/publishing.md
// describes them.
//
// GitHub Pages publishes only encrypted copies (data/<name>.enc.json). On a
// loopback host (localhost, 127.0.0.1 or [::1]) with no encrypted copies,
// the plain files in data/ are read and the password screen is skipped. On
// any other host the pages never read plain data.
//
// The password is kept for the browser session, so a reload, or a move to
// the other page, does not ask again. Closing the tab forgets it.
//
// Every deploy encrypts with a new salt, and a page can stay open across a
// deploy. So nothing here assumes that two files come from the same deploy.
// Each file is opened with a key made from the password and the salt and
// iteration count that the file itself states (one key per deploy, made
// once). And a password is checked against a file asked for at that moment,
// never against one kept from when the page opened.
//
// Works in the browser (window.ProgressClient) and in Node tests.
(function (root) {
  "use strict";
  const PASSWORD_KEY = "lsa-dashboard-password";
  const LOCAL_HOSTS = ["localhost", "127.0.0.1", "[::1]"];
  // No full stop: the pages put this inside sentences of their own.
  const WRONG_KEY = "The password no longer opens this data. Reload the page and enter the dashboard's current password";
  const STILL_LOADING = "Still loading. The dashboard unlocks as soon as it is ready.";
  const SAVED_FAILED = "Saved password could not unlock this deployment. Enter the current password.";
  let encrypted = true;    // false on a local copy that has only plain files
  let secret = null;       // the password, once it has opened a file
  const keys = new Map();  // "salt|iterations" -> a promise of the key for that deploy's files

  const bytes = text => Uint8Array.from(atob(text), c => c.charCodeAt(0));
  // Bytes -> JSON. History observations stay gzip-compressed inside the encryption.
  async function decode(data, compression) {
    if (compression) {
      if (compression !== "gzip" || !globalThis.DecompressionStream) throw new Error("This history requires a browser with gzip decompression support.");
      data = await new Response(new Blob([data]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
    }
    return JSON.parse(new TextDecoder().decode(data));
  }
  async function request(url) {
    const response = await fetch(url, { cache: "no-cache" });
    if (!response.ok) {
      const error = new Error(`Unable to load ${url}: HTTP ${response.status}`);
      error.status = response.status;
      throw error;
    }
    return response;
  }

  // ---------------------------------------------------------------- keys
  // An encrypted file (payload): { salt, iv, iterations, ct, [compression] },
  // with salt, iv and ct in base64.
  const fetchEncrypted = async name => (await request(`data/${name}.enc.json`)).json();
  const deployOf = payload => `${payload.salt}|${payload.iterations}`;
  async function deriveKey(password, payload) {
    const base = await crypto.subtle.importKey("raw", new TextEncoder().encode(password), "PBKDF2", false, ["deriveKey"]);
    return crypto.subtle.deriveKey(
      { name: "PBKDF2", hash: "SHA-256", salt: bytes(payload.salt), iterations: payload.iterations },
      base, { name: "AES-GCM", length: 256 }, false, ["decrypt"]);
  }
  // The decrypted bytes. Rejects with an OperationError when the key is wrong.
  const open = (key, payload) => crypto.subtle.decrypt({ name: "AES-GCM", iv: bytes(payload.iv) }, key, bytes(payload.ct));

  // True when the password opens the file. It and its key are then kept.
  async function tryUnlock(password, payload) {
    try {
      const key = await deriveKey(password, payload);
      await open(key, payload);
      secret = password;
      keys.clear();
      keys.set(deployOf(payload), Promise.resolve(key));
      return true;
    } catch (_) {
      return false;
    }
  }
  // The key for one file, from the salt and iteration count the file states.
  // Made once for each deploy this page meets, however many files ask.
  function keyFor(payload) {
    const deploy = deployOf(payload);
    if (!keys.has(deploy)) {
      const made = deriveKey(secret, payload);
      keys.set(deploy, made);
      made.catch(() => { if (keys.get(deploy) === made) keys.delete(deploy); });
    }
    return keys.get(deploy);
  }

  // One data file by name: "sites", "rules", "departments", "refresh-status",
  // "history/index" or "history/<observation>", without the extension. The
  // one way the pages read data: it hides the difference between the
  // encrypted files of the published pages and the plain files of a local copy.
  async function load(name) {
    if (!/^(?:history\/)?[A-Za-z0-9_-]+$/.test(name)) throw new Error("Invalid data resource");
    if (!encrypted) {
      const compressed = name.startsWith("history/") && name !== "history/index";
      return decode(await (await request(`data/${name}${compressed ? ".json.gz" : ".json"}`)).arrayBuffer(), compressed ? "gzip" : "");
    }
    if (secret === null) throw new Error("The dashboard is still locked");
    const payload = await fetchEncrypted(name);
    let data;
    try {
      data = await open(await keyFor(payload), payload);
    } catch (failure) {
      // The password opened the dashboard and does not open this file: it was
      // published since with another password, or it is damaged.
      throw failure && failure.name === "OperationError" ? new Error(WRONG_KEY) : failure;
    }
    return decode(data, payload.compression);
  }

  // ---------------------------------------------------------------- password screen
  // #gate-form with #gate-password and #gate-error, in each page's markup.
  //
  // The browser must never submit this form itself. Its own submission is a
  // GET, which would put the form's fields in the address, and from there in
  // the browser's history, the server's log and the redirects that carry an
  // address's query along. Two things prevent that. The password field has no
  // name, so a submission has nothing to carry. And the listener below is
  // added as soon as this script runs, before any data has been asked for,
  // and is never removed: a submit that comes early, or after the page failed
  // to start, is handled here too.
  function storePassword(password) { try { sessionStorage.setItem(PASSWORD_KEY, password); } catch (_) { /* storage may be off */ } }
  function storedPassword() { try { return sessionStorage.getItem(PASSWORD_KEY); } catch (_) { return null; } }

  const part = id => document.getElementById(id);
  let whenUnlocked = null, ready = false, queued = false, busy = false, unlocked = false, listening = false;

  function unlock() {
    if (unlocked) return;
    unlocked = true;
    document.body.classList.remove("locked");
    whenUnlocked();
  }

  // The encrypted "sites" file as it is published at this moment, or null on
  // a local copy that has only plain files.
  async function publishedNow() {
    try {
      return await fetchEncrypted("sites");
    } catch (failure) {
      if (failure.status === 404 && LOCAL_HOSTS.includes(location.hostname)) {
        encrypted = false;
        return null;
      }
      throw failure;
    }
  }
  const loadProblem = failure => `Unable to load encrypted dashboard: ${failure.status ? `HTTP ${failure.status}` : failure.message}`;

  // One try of the password in the box.
  async function attempt() {
    const input = part("gate-password"), error = part("gate-error"), button = part("gate-form").querySelector("button");
    // Read once. The box stays editable while the key is made, and what is
    // kept for the session must be the password that opened the data.
    const password = input.value;
    error.textContent = "";
    if (!password) { error.textContent = "Enter the password."; input.focus(); return; }
    busy = true;
    button.disabled = true;
    button.textContent = "Unlocking…";
    try {
      const payload = await publishedNow();
      if (!payload) unlock();
      else if (await tryUnlock(password, payload)) { storePassword(password); unlock(); }
      else { error.textContent = "Incorrect password. Try again."; input.select(); }
    } catch (failure) {
      error.textContent = loadProblem(failure);
    } finally {
      busy = false;
      button.disabled = false;
      button.textContent = "Unlock";
    }
  }

  function onSubmit(event) {
    event.preventDefault();
    if (busy || unlocked) return;
    if (ready) { attempt(); return; }
    // start() has not finished: the page is still starting, or could not
    // start (and has said why in #gate-error). The try is kept for when it is ready.
    queued = true;
    const error = part("gate-error");
    if (!error.textContent) error.textContent = STILL_LOADING;
  }
  function listen() {
    const form = typeof document === "undefined" ? null : part("gate-form");
    if (!form || listening) return;
    form.addEventListener("submit", onSubmit);
    listening = true;
  }
  listen();

  // Unlocks the page and calls onReady() once the data can be read: at once
  // with a password kept from earlier in the session, or on a local copy;
  // otherwise when the password in the form opens the published data.
  async function start(onReady) {
    whenUnlocked = onReady;
    listen();
    const error = part("gate-error");
    try {
      const payload = await publishedNow();
      if (!payload) { unlock(); return; }
      const saved = storedPassword();
      if (saved) {
        if (await tryUnlock(saved, payload)) { unlock(); return; }
        error.textContent = SAVED_FAILED;
      }
    } catch (failure) {
      // Left ready all the same: the next submit asks for the file again.
      error.textContent = loadProblem(failure);
    }
    ready = true;
    if (queued) { queued = false; attempt(); }
    else part("gate-password").focus();
  }

  // A warning to show next to a comparison, or "" when the data is current.
  // latest: the newest history entry; status: refresh-status.json.
  function freshness(latest, status) {
    if (status.historical_only) return "Historical import only. The new daily refresh has not run yet; collection gaps are preserved.";
    if (!status.success) return "The latest refresh failed. Showing the last successful observation; no snapshot was created for the failed attempt.";
    if (Date.now() - new Date(latest.generated_at).getTime() > 30 * 60 * 60 * 1000)
      return "Data is overdue: the last successful observation is more than 30 hours old. Collection time is not scan time.";
    return "";
  }

  const api = { start, load, decode, freshness };
  root.ProgressClient = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
