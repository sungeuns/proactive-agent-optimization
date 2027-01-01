"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { runInNewContext } = require("node:vm");

const read = (name) =>
  readFileSync(join(__dirname, "..", "tools", "bookmark_extension", name), "utf8");
const script = read("popup.js");
const origin = "https://offerwatch.invalid";
const item = {
  origin,
  root: origin + "/wp-json/",
  url: origin + "/product/lamp-42/",
  id: 15,
  sku: "LAMP-42",
};
const flush = () => new Promise((resolve) => setImmediate(resolve));

test("MV3 action uses only temporary active-tab scripting, bundled assets and no background service", () => {
  const manifest = JSON.parse(read("manifest.json"));
  assert.equal(manifest.manifest_version, 3);
  assert.deepEqual(manifest.permissions, ["activeTab", "scripting"]);
  assert.equal(manifest.action.default_popup, "popup.html");
  for (const k of [
    "host_permissions",
    "optional_host_permissions",
    "optional_permissions",
    "content_scripts",
    "background",
    "externally_connectable",
    "web_accessible_resources",
  ])
    assert.ok(!(k in manifest));
  assert.match(manifest.content_security_policy.extension_pages, /connect-src 'none'/);
  const html = read("popup.html");
  assert.match(html, /<input[^>]+id="consent"[^>]+disabled/);
  assert.match(html, /<button[^>]+id="save"[^>]+disabled/);
  assert.match(html, /<section[^>]+id="review"[^>]+hidden/);
  assert.doesNotMatch(html + read("popup.css"), /https?:|@import|url\s*\(/i);
  assert.doesNotMatch(
    script,
    /\b(fetch|XMLHttpRequest|WebSocket|sendBeacon|localStorage|sessionStorage|indexedDB|innerHTML)\b|chrome\.(downloads|storage|cookies)\b/,
  );
});

// Simulate the popup and a separate main-frame world. Execute the injected
// function itself, passing the page fixture through the capture adapter stub.
async function session(patch = {}) {
  const s = {
    tab: { id: 7, url: item.url, status: "complete" },
    documentId: "doc-1",
    value: { ...item },
    output: [],
    injections: [],
    captures: [],
    revoked: [],
    events: {},
    ...patch,
  };
  const elements = {};
  for (const name of [
    "consent",
    "save",
    "status",
    "review",
    "origin",
    "root",
    "url",
    "id",
    "sku",
  ]) {
    elements[name] = {
      disabled: true,
      hidden: true,
      checked: false,
      textContent: "",
      addEventListener(event, fn) {
        this[event] = fn;
      },
    };
  }
  s.ui = elements;
  s.choose = (checked = true) => {
    elements.consent.checked = checked;
    elements.consent.change();
  };
  const document = {
    getElementById: (id) => elements[id],
    body: {
      append(link) {
        s.link = link;
      },
    },
    createElement: (name) => {
      assert.equal(name, "a");
      return {
        click() {
          s.output.push({ name: this.download, url: this.href, blob: s.file });
        },
        remove() {
          s.link = null;
        },
      };
    },
  };
  class LocalURL extends URL {
    static createObjectURL(blob) {
      s.file = blob;
      return "blob:local-test";
    }
    static revokeObjectURL(url) {
      s.revoked.push(url);
    }
  }
  function event(name) {
    return {
      addListener(fn) {
        s.events[name] = fn;
      },
    };
  }
  const chrome = {
    tabs: {
      async query(params) {
        s.query = structuredClone(params);
        return s.tab ? [structuredClone(s.tab)] : [];
      },
      onUpdated: event("updated"),
      onActivated: event("activated"),
      onRemoved: event("removed"),
    },
    scripting: {
      async executeScript({ target, files, func, world }) {
        s.injections.push(structuredClone({ target, files, world }));
        if (s.throwAt === s.injections.length) throw Error("injection denied");
        const response = { frameId: s.frame ?? 0, documentId: s.documentId };
        if (func) {
          if (s.beforeRead) await s.beforeRead(s);
          const page = { selected: true };
          const context = {
            document: page,
            location: { href: s.tab.url },
            OfferWatchBookmark: {
              capture(doc, url) {
                s.captures.push([doc === page, url]);
                return structuredClone(s.value);
              },
            },
          };
          response.result = runInNewContext("(" + func.toString() + ")()", context);
        }
        return [response];
      },
    },
  };
  runInNewContext(script, { document, chrome, URL: LocalURL, Blob, setTimeout: (fn) => fn() });
  await flush();
  return s;
}

test("review before download, check the original document twice and save only the five fields", async () => {
  for (const value of [
    item,
    { ...item, url: origin + "/?product=lamp-42", root: origin + "/index.php?rest_route=/" },
  ]) {
    const s = await session({ value, tab: { id: 7, url: value.url, status: "complete" } });
    assert.deepEqual(s.query, { active: true, currentWindow: true });
    assert.equal(s.ui.review.hidden, false);
    for (const key of Object.keys(value)) assert.equal(s.ui[key].textContent, String(value[key]));
    assert.equal(s.ui.save.disabled, true);
    assert.equal(s.ui.consent.checked, false);
    await s.ui.save.click();
    assert.equal(s.output.length, 0);
    s.choose();
    assert.equal(s.ui.save.disabled, false);
    s.choose(false);
    assert.equal(s.ui.save.disabled, true);
    s.choose();
    await Promise.all([s.ui.save.click(), s.ui.save.click()]);
    await s.ui.save.click();
    assert.equal(s.output.length, 1);
    assert.equal(s.output[0].name, "offerwatch-item.json");
    assert.equal(s.output[0].blob.type, "application/json");
    assert.deepEqual(JSON.parse(await s.output[0].blob.text()), value);
    assert.deepEqual(s.revoked, ["blob:local-test"]);
    assert.equal(s.link, null);
    assert.equal(s.ui.consent.checked, false);
    assert.equal(s.ui.review.hidden, true);
    assert.deepEqual(s.captures, [
      [true, value.url],
      [true, value.url],
    ]);
    assert.deepEqual(
      s.injections.map((i) => i.target),
      [{ tabId: 7 }, { tabId: 7, documentIds: ["doc-1"] }, { tabId: 7, documentIds: ["doc-1"] }],
    );
    assert.deepEqual(s.injections[0].files, ["bookmark.js"]);
    assert.ok(s.injections.every((i) => !i.world || i.world === "ISOLATED"));
  }
});

test("unsupported origins, incomplete tabs and credentialed URLs never inject", async () => {
  for (const tab of [
    null,
    { id: 7, url: item.url, status: "loading" },
    { id: 7, url: item.url, pendingUrl: origin + "/other", status: "complete" },
    ...[
      "about:blank",
      "file:///tmp/demo",
      "http://shop.invalid/a",
      "chrome://extensions/",
      "https://user:pass@shop.invalid/",
      "https://shop.invalid:443/",
      "https://shop.invalid:8080/",
      "https://shop.invalid/#token",
      "https://127.0.0.1/",
    ].map((url) => ({ id: 7, url, status: "complete" })),
  ]) {
    const s = await session({ tab });
    assert.equal(s.injections.length, 0);
    assert.equal(s.ui.consent.disabled, true);
    assert.equal(s.output.length, 0);
  }
});

test("missing capture, mismatched origin, cross-frame results and invalid data never enable approval", async () => {
  for (const patch of [
    { value: null },
    { throwAt: 1 },
    { throwAt: 2 },
    { frame: 1 },
    { documentId: "" },
    ...[
      { origin: "https://other.invalid" },
      { root: "https://other.invalid/wp-json/" },
      { root: origin + "/wp-json/?budget=1" },
      { url: origin + "/moved/" },
      { id: 0 },
      { id: "15" },
      { sku: "<b>code</b>" },
      { sku: "" },
      { token: "credential" },
      { type: "variation" },
    ].map((fields) => ({ value: { ...item, ...fields } })),
  ]) {
    const s = await session(patch);
    assert.equal(s.ui.consent.disabled, true);
    assert.equal(s.ui.review.hidden, true);
    s.choose();
    await s.ui.save.click();
    assert.equal(s.output.length, 0);
  }
});

test("review is invalidated by navigation, tab replacement or a changed product", async () => {
  for (const mutate of [
    (s) => {
      s.documentId = "doc-2";
    },
    (s) => {
      s.tab.id++;
    },
    (s) => {
      s.tab.url += "/other";
    },
    (s) => {
      s.tab.status = "loading";
    },
    (s) => {
      s.value.sku = "OTHER";
    },
    (s) => {
      s.value.id++;
    },
    (s) => {
      s.value.root = origin + "/index.php?rest_route=/";
    },
    (s) => {
      s.throwAt = 3;
    },
    (s) => s.events.updated(7, { status: "loading" }),
    (s) => s.events.updated(7, { url: origin + "/other" }),
    (s) => s.events.activated({ tabId: 8 }),
    (s) => s.events.removed(7),
  ]) {
    const s = await session();
    s.choose();
    mutate(s);
    await s.ui.save.click();
    assert.equal(s.output.length, 0);
    assert.equal(s.ui.review.hidden, true);
    assert.equal(s.ui.consent.disabled, true);
  }
});

test("in-flight review rejects a late same-tab navigation or withdrawn approval", async () => {
  for (const change of [
    (s) => s.events.updated(7, { url: origin + "/new" }),
    (s) => {
      s.tab.url = origin + "/new";
    },
    (s) => s.choose(false),
  ]) {
    const s = await session();
    s.choose();
    s.beforeRead = change;
    await s.ui.save.click();
    assert.equal(s.output.length, 0);
    assert.equal(s.ui.save.disabled, true);
  }
});
