// A stand-in for the few parts of a browser page that dashboard.js,
// site-search.js and progress-page.js touch, enough to run their logic in
// Node. It is not a DOM: an element keeps what is set on it, knows its
// parent and children, and answers queries with nothing. Each page script
// runs in a context of its own, as in a browser tab; page.run() evaluates
// code in that context, where the scripts' top-level names can be reached.
// No real data: tests build their own rows.
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const ROOT = path.join(__dirname, "..");

function standIn() {
  const byId = new Map(), listeners = {};
  class Element {
    constructor(tag = "div", id = "") {
      Object.assign(this, { localName: tag, id, children: [], parentElement: null, hidden: false, disabled: false,
        innerHTML: "", textContent: "", value: "", className: "", dataset: {}, style: {}, focused: 0, events: {} });
      this.attributes = [];
      this.classList = { add() {}, remove() {}, toggle() {}, contains: () => false };
    }
    addEventListener(type, listener) { (this.events[type] ||= []).push(listener); }
    removeEventListener() {}
    // Calls this element's listeners for one event; returns the event.
    fire(type, event = {}) {
      const sent = { target: this, preventDefault() {}, stopPropagation() {}, ...event };
      for (const listener of this.events[type] || []) listener(sent);
      return sent;
    }
    setAttribute(name, value) {
      if (name === "id") { this.id = value; byId.set(value, this); }
      else if (name === "hidden") this.hidden = true;
      this.attributes = this.attributes.filter(a => a.name !== name).concat({ name, value: String(value) });
    }
    getAttribute(name) { const found = this.attributes.find(a => a.name === name); return found ? found.value : null; }
    removeAttribute(name) { this.attributes = this.attributes.filter(a => a.name !== name); }
    appendChild(child) {
      child.remove();
      child.parentElement = this;
      this.children.push(child);
      return child;
    }
    append(...nodes) { for (const node of nodes) if (typeof node !== "string") this.appendChild(node); }
    remove() {
      if (!this.parentElement) return;
      const siblings = this.parentElement.children;
      siblings.splice(siblings.indexOf(this), 1);
      this.parentElement = null;
    }
    get lastElementChild() { return this.children.at(-1) || null; }
    get rows() { return []; }
    querySelector() { return null; }
    querySelectorAll() { return []; }
    closest() { return null; }
    insertAdjacentHTML() {}
    focus() { document.activeElement = this; this.focused += 1; }
    blur() { if (document.activeElement === this) document.activeElement = document.body; }
    select() {}
    scrollIntoView() {}
    getBoundingClientRect() { return { top: 0, bottom: 0, left: 0, right: 0, width: 0, height: 0 }; }
  }
  const body = new Element("body");
  const document = {
    body, activeElement: body,
    // Any id answers with an element, made the first time it is asked for.
    getElementById(id) {
      if (!byId.has(id)) byId.set(id, new Element("div", id));
      return byId.get(id);
    },
    querySelector: () => new Element(),
    querySelectorAll: () => [],
    createElement: tag => new Element(tag),
    addEventListener(type, listener) { (listeners[type] ||= []).push(listener); },
    fire(type, event = {}) {
      const sent = { preventDefault() {}, stopPropagation() {}, ...event };
      for (const listener of listeners[type] || []) listener(sent);
      return sent;
    },
    contains(element) {
      for (let node = element; node; node = node.parentElement) if (node === body) return true;
      return [...byId.values()].includes(element);
    },
  };
  return { document, Element };
}

// The ids of the elements that a page's markup starts hidden.
function hiddenInMarkup(markup) {
  const html = fs.readFileSync(path.join(ROOT, markup), "utf8");
  return [...html.matchAll(/<[a-z][\w-]*\b[^>]*>/g)].map(([tag]) => tag)
    .filter(tag => /\shidden(?=[\s>=/])/.test(tag) && /\sid="([^"]+)"/.test(tag))
    .map(tag => tag.match(/\sid="([^"]+)"/)[1]);
}

// A page with the given scripts (paths from the repository root) loaded in
// order. `globals` adds or replaces names in the page, such as stand-ins for
// the modules a test leaves out. `markup`, the page's HTML file, says which
// elements start hidden.
function openPage(scripts, globals = {}, { markup } = {}) {
  const { document, Element } = standIn();
  if (markup) for (const id of hiddenInMarkup(markup)) document.getElementById(id).hidden = true;
  const context = {
    document, HTMLElement: Element, console, setTimeout, clearTimeout, setInterval, clearInterval, URLSearchParams, URL,
    navigator: { platform: "Linux x86_64", userAgent: "Node", clipboard: { writeText: async () => {} } },
    location: { hash: "", search: "", pathname: "/data.html", hostname: "localhost", href: "" },
    history: { replaceState() {} },
    matchMedia: () => ({ matches: true }),
    innerHeight: 800,
    CSS: { escape: value => String(value).replace(/["\\]/g, "\\$&") },
    addEventListener() {},
    fetch: async () => ({ ok: false, status: 404 }), // nothing is served
    ...globals,
  };
  context.window = context;
  vm.createContext(context);
  for (const script of scripts) {
    vm.runInContext(fs.readFileSync(path.join(ROOT, script), "utf8"), context, { filename: script });
  }
  return { document, Element, context, run: code => vm.runInContext(code, context) };
}

module.exports = { openPage, ROOT };
