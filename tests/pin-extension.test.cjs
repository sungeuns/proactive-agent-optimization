"use strict";
// No extension installation, shared globals, real clocks for policy decisions or network.
const assert = require("node:assert/strict");
const test = require("node:test");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const vm = require("node:vm");
const src = (file) =>
  readFileSync(join(__dirname, "../examples/pin-extension", file), "utf8");
const proof = require("../examples/pin-extension/proof.js");
const SITE = "https://shop.example",
  START = Date.UTC(2026, 11, 26, 7, 1, 9);
const MIN = 60000,
  TICK = 15 * MIN,
  DAY = 24 * 60 * MIN,
  LIMIT = 95000;
const url = (n) => SITE + "/product/light-" + n + "/";
function offer(id = 7, value = 120000, patch = {}) {
  return {
    id,
    sku: "SKU-" + id,
    type: "simple",
    permalink: url(id),
    prices: {
      price: String(value),
      currency_code: "KRW",
      currency_minor_unit: 0,
      price_range: null,
    },
    is_purchasable: true,
    is_in_stock: true,
    is_on_backorder: false,
    ...patch,
  };
}
const lookup = (rows) =>
  rows.map(({ id, permalink }) => ({ id, link: permalink }));
const copy = structuredClone;
const utc = (time) => new Date(time).toUTCString();
const noop = () => {};
class Canvas {
  getContext() {
    return {
      fillRect: noop,
      beginPath: noop,
      moveTo: noop,
      lineTo: noop,
      stroke: noop,
    };
  }
  async convertToBlob() {
    return new Blob(["mock icon"]);
  }
}

function area() {
  return {
    data: {},
    async get(k) {
      return copy({ [k]: this.data[k] });
    },
    async set(obj) {
      Object.assign(this.data, copy(obj));
    },
    async clear() {
      this.data = {};
    },
  };
}

// Reboot creates a fresh JS realm with only the simulated browser state retained.
function browser() {
  const h = {
    time: START,
    site: SITE,
    calls: [],
    notifications: [],
    alarms: new Map(),
    badge: "",
    replies: [],
    local: area(),
    session: area(),
    serial: 0,
  };
  class Clock extends Date {
    constructor(...args) {
      super(...(args.length ? args : [h.time]));
    }
    static now() {
      return h.time;
    }
  }
  const hook = (name) => ({
    addListener: (f) => {
      h[name] = f;
    },
  });
  const chrome = {
    runtime: {
      id: "pin",
      getURL: (file) => "chrome-extension://pin/" + file,
      getManifest: () => ({ host_permissions: [h.site + "/*"] }),
      onMessage: hook("message"),
      onStartup: hook("startup"),
      sendMessage: (msg) => h.send(msg.action, msg),
    },
    storage: { local: h.local, session: h.session },
    alarms: {
      onAlarm: hook("alarm"),
      get: async (name) => copy(h.alarms.get(name)),
      create: async (name, opts) => {
        h.alarms.set(name, copy(opts));
      },
      clear: async (name) => h.alarms.delete(name),
      clearAll: async () => h.alarms.clear(),
    },
    notifications: {
      onClicked: hook("click"),
      async create(id, payload) {
        h.notifications.push({ id, payload: copy(payload) });
        if (h.rejectNotice) throw Error("notifications unavailable");
        h.visible = id;
        return id;
      },
      async clear(id) {
        if (h.visible === id) h.visible = undefined;
      },
    },
    action: {
      setBadgeText: async ({ text }) => {
        h.badge = text;
      },
    },
    tabs: {
      create: async (tab) => {
        h.opened = copy(tab);
      },
      query: async () => [{ url: h.activeTab }],
    },
  };
  const fetch = async (url, opts) => {
    h.calls.push({ url, opts });
    const reply = h.replies.shift();
    if (reply === undefined) throw Error("unexpected request " + url);
    const data = typeof reply === "function" ? await reply(opts.signal) : reply;
    const { headers, body, bytes, ...changes } = Array.isArray(data)
      ? { body: data }
      : data;
    return {
      url,
      status: 200,
      redirected: false,
      headers: new Headers({
        "content-type": "application/json; charset=utf-8",
        date: utc(h.time),
        ...headers,
      }),
      body: bytes || [Buffer.from(JSON.stringify(body))],
      ...changes,
    };
  };
  const sender = { id: "pin", url: chrome.runtime.getURL("popup.html") };
  h.send = (action, payload = {}) =>
    new Promise((resolve, reject) => {
      const token = ["now", "stop"].includes(action)
        ? h.local.data.plan?.token
        : undefined;
      if (
        !h.message(copy({ action, token, ...payload }), sender, (r) =>
          resolve(copy(r)),
        )
      )
        reject(Error("rejected sender"));
    });
  const sandbox = {
    URL,
    TextDecoder,
    Date: Clock,
    AbortSignal,
    AbortController,
    OffscreenCanvas: class extends Canvas {
      async convertToBlob() {
        if (h.rejectIcon) throw Error("icon unavailable");
        return super.convertToBlob();
      }
    },
    btoa,
    chrome,
    fetch,
    crypto: { randomUUID: () => h.uuid?.() ?? "token-" + ++h.serial },
  };
  h.boot = async () => {
    const realm = vm.createContext({ ...sandbox });
    const run = (name) => vm.runInContext(src(name), realm, { filename: name });
    realm.importScripts = (name) => {
      assert.equal(name, "proof.js");
      run(name);
    };
    run("worker.js");
    h.startup();
    return h.send("status");
  };
  h.popup = async () => {
    const element = () => ({
      hidden: false,
      children: [],
      value: "",
      textContent: "",
      focus: noop,
      append(...items) {
        this.children.push(...items);
      },
      replaceChildren(...items) {
        this.children = items;
      },
    });
    const ui = {};
    const html = src("popup.html");
    for (const [tag, id] of html.matchAll(/<[^>]+?\bid="([^"]+)"[^>]*>/g))
      ui[id] = { ...element(), hidden: /\bhidden\b/.test(tag) };
    for (const [, id, contents] of html.matchAll(
      /<select id="([^"]+)">([\s\S]*?)<\/select>/g,
    )) {
      const options = [...contents.matchAll(/<option value="([^"]+)"[^>]*>/g)];
      ui[id].value = (options.find(([tag]) => /\bselected\b/.test(tag)) ??
        options[0])[1];
    }
    const document = { createElement: element, getElementById: (id) => ui[id] };
    const realm = vm.createContext({ ...sandbox, document });
    vm.runInContext(src("proof.js"), realm);
    await vm.runInContext(src("popup.js"), realm);
    return ui;
  };
  h.preview = async (rows = [offer()]) => {
    h.replies.push(lookup(rows).reverse(), rows);
    const r = await h.send("read", {
      raw: rows.map((row) => row.permalink).join("\n"),
    });
    assert.equal(r.ok, true);
    return r.preview;
  };
  h.watch = async (count = 1, rows = [offer()]) => {
    await h.boot();
    const { token } = await h.preview(rows);
    const r = await h.send("start", { token, count, limit: LIMIT });
    assert.equal(r.ok, true);
    return r.plan;
  };
  h.tick = async (...replies) => {
    h.time += TICK;
    h.replies.push(...replies);
    const n = h.calls.length;
    h.alarm({ name: "pin" });
    const result = await h.send("status"); // Queue barrier, no wall-time sleeps.
    assert.equal(h.calls.length - n, replies.length);
    assert.equal(h.replies.length, 0);
    return result.plan;
  };
  return h;
}

test("store and product addresses stay on one exact origin and one link style", () => {
  for (const site of [
    "http://shop.example",
    SITE + "/",
    SITE + ":443",
    "https://127.0.0.1",
    "https://shop.local",
    "https://*.example",
    "https://name@shop.example",
  ])
    assert.throws(() => proof.host(site), undefined, site);
  const ko = proof.product(SITE, SITE + "/상품/조명/");
  assert.equal(ko.slug, "조명");
  assert.deepEqual(proof.product(SITE, ko.url), ko);
  assert.equal(proof.product(SITE, SITE + "/?product=lamp").plain, true);
  for (const raw of [
    SITE + ".other.example/product/lamp",
    url(7) + "?ref=mail",
    url(7) + "#color",
    SITE + "/product/%2e%2e/lamp",
    SITE + "/product/a%2Fb",
    SITE + "/product/234",
    SITE + "/?product=lamp&color=red",
    url(7) + "\n" + SITE + "/sale/light-7",
    url(7) + "\n" + SITE + "/?product=lamp",
  ])
    assert.throws(() => proof.addresses(SITE, raw), undefined, raw);
  const raw = Array.from({ length: 100 }, (_, n) => url(n)).join("\n");
  assert.equal(proof.addresses(SITE, raw).length, 100);
  assert.throws(() => proof.addresses(SITE, raw + "\n" + url(100)));
});

test("one simple in-stock KRW price is bound by canonical link, SKU and positive product ID", () => {
  const one = [offer()],
    targets = proof.addresses(SITE, url(7));
  const watched = proof.bind(SITE, targets, one);
  for (const patch of [
    { type: "variable" },
    { sku: "" },
    { sku: "0" },
    { id: 0 },
    { is_in_stock: false },
    { is_purchasable: false },
    { is_on_backorder: true },
    { permalink: url(8) },
  ])
    assert.throws(() => proof.bind(SITE, targets, [offer(7, LIMIT, patch)]));
  for (const patch of [
    { currency_code: "USD" },
    { currency_minor_unit: 2 },
    { price_range: {} },
    { price: "0" },
    { price: "1.2" },
    { price: "1e4" },
    { price: LIMIT },
    { price: "-1" },
  ]) {
    const row = offer(7, LIMIT);
    Object.assign(row.prices, patch);
    assert.throws(() => proof.bind(SITE, targets, [row]));
    assert.equal(proof.compare(SITE, watched, [row], LIMIT).prices.size, 0);
  }
  const pair = proof.addresses(SITE, url(7) + "\n" + url(8));
  assert.throws(() =>
    proof.bind(SITE, pair, [offer(), offer(8, LIMIT, { sku: "sku-7" })]),
  );
  assert.throws(() => proof.compare(SITE, watched, [offer(8)], LIMIT));
  assert.throws(() =>
    proof.compare(
      SITE,
      proof.bind(SITE, pair, [offer(), offer(8)]),
      [offer(), offer()],
      LIMIT,
    ),
  );
  assert.throws(() =>
    proof.parse('[{"prices":{"price":"99000","\\u0070rice":"90000"}}]'),
  );
});

test("preview requires matching IDs across both endpoints and explicit approval of a fresh token", async () => {
  const h = browser();
  await h.boot();
  assert.equal(
    h.message({ action: "read" }, { id: "pin", url: SITE }, noop),
    false,
  );
  assert.equal(
    (await h.send("read", { raw: url(7) + "?customer=1" })).ok,
    false,
  );
  assert.equal(h.calls.length, 0);
  h.replies.push([{ id: 8, link: url(7) }], [offer()]);
  assert.equal((await h.send("read", { raw: url(7) })).ok, false);
  const prior = await h.preview(),
    { token } = await h.preview();
  for (const patch of [
    { token: prior.token },
    { count: 0 },
    { count: 2 },
    { count: "3" },
    { limit: 0 },
    { limit: "95000" },
    { limit: 95000.5 },
    { limit: 120000 },
    { limit: 120001 },
  ])
    assert.equal(
      (await h.send("start", { token, count: 1, limit: LIMIT, ...patch })).ok,
      false,
    );
  h.time += 2 * MIN;
  assert.equal(
    (await h.send("start", { token, count: 1, limit: LIMIT })).ok,
    false,
  );
  h.alarm({ name: "sample" });
  await h.send("status");
  assert.deepEqual(h.session.data, {});
  assert.deepEqual(h.local.data, {});
  assert.equal(h.alarms.has("pin"), false);
});

test("plain Korean product links retain the same REST route for all checks", async () => {
  const h = browser(),
    link = SITE + "/?product=조명";
  const item = offer(7, 120000, { permalink: link });
  await h.watch(1, [item]);
  const low = [offer(7, LIMIT, { permalink: encodeURI(link) })];
  const result = await h.tick(low, low);
  assert.equal(result.rows[0].left, 0);
  const urls = h.calls.map((c) => new URL(c.url));
  assert.equal(urls[0].searchParams.get("slug"), "조명");
  assert.equal(urls[0].searchParams.get("rest_route"), "/wp/v2/product");
  for (const target of urls.slice(1)) {
    assert.equal(target.pathname, "/index.php");
    assert.equal(
      target.searchParams.get("rest_route"),
      "/wc/store/v1/products",
    );
    assert.equal(target.searchParams.get("include"), "7");
  }
});

test("a hundred long paths split into bounded slug lookups without losing user order", async () => {
  const h = browser();
  await h.boot();
  const items = Array.from({ length: 100 }, (_, i) =>
    offer(1000 + i, 120000, {
      permalink: SITE + "/product/" + "a".repeat(100) + "-" + i + "/",
    }),
  );
  const lookupBySlug = new Map(
    items.map((p) => [p.permalink.split("/").at(-2), p]),
  );
  const respond = () => {
    const target = new URL(h.calls.at(-1).url);
    if (target.searchParams.has("slug")) {
      const names = target.searchParams.get("slug").split(",");
      return lookup(names.map((name) => lookupBySlug.get(name))).reverse();
    }
    return items.slice().reverse();
  };
  h.replies.push(...Array(100).fill(respond));
  const result = await h.send("read", {
    raw: items.map((p) => p.permalink).join("\n"),
  });
  assert.equal(result.ok, true);
  assert.deepEqual(
    result.preview.rows.map((r) => r.id),
    items.map((r) => r.id),
  );
  assert.ok(h.calls.length > 2);
  assert.ok(h.calls.every((r) => r.url.length <= 1800));
  assert.equal(h.notifications.length, 0);
});

test("invalid, stale, cached, redirected or malformed responses cannot approve a watch", async () => {
  const h = browser();
  await h.boot();
  const failures = [
    { headers: { date: "" } },
    { headers: { date: "Sun, 26 Dec 2026 07:01:09 GMT" } },
    { headers: { date: utc(START - 31000) } },
    { headers: { date: utc(START + 31000) } },
    { headers: { age: "1" } },
    { headers: { age: "" } },
    { headers: { "content-type": "text/html" } },
    { status: 304 },
    { redirected: true },
    { url: SITE + "/elsewhere" },
    { bytes: [Buffer.from([0xff])] },
  ];
  for (const patch of failures) {
    const n = h.calls.length;
    h.replies.push({ body: lookup([offer()]), ...patch }, [offer()]);
    assert.equal(
      (await h.send("read", { raw: url(7) })).ok,
      false,
      JSON.stringify(patch),
    );
    assert.equal(h.calls.length - n, 1);
    h.replies.length = 0;
    assert.equal(h.session.data.preview, undefined);
  }
  h.replies.push(
    {
      body: lookup([offer()]),
      headers: { age: "0", date: utc(START - 30000) },
    },
    [offer()],
  );
  assert.equal((await h.send("read", { raw: url(7) })).ok, true);
});

test("one-shot runs per item, confirms candidates only and excludes processed IDs", async () => {
  const h = browser(),
    rows = [offer(8), offer(7), offer(9)];
  const plan = await h.watch(1, rows);
  assert.equal(plan.end, START + DAY);
  assert.equal(h.alarms.get("pin").periodInMinutes, 15);
  assert.equal(h.alarms.get("expire").when, plan.end);
  assert.deepEqual(
    plan.rows.map((r) => r.id),
    [8, 7, 9],
  );
  const low = [offer(7, LIMIT), offer(9, LIMIT - 1)];
  const a = await h.tick([...low, offer(8)], low.slice().reverse());
  assert.deepEqual(
    a.rows.map((r) => r.left),
    [1, 0, 0],
  );
  assert.deepEqual(a.events[0].hits, [
    { id: 7, price: LIMIT },
    { id: 9, price: LIMIT - 1 },
  ]);
  assert.equal(a.events[0].receipt, "accepted");
  assert.equal(h.notifications.length, 1);
  const { title, message } = h.notifications[0].payload;
  assert.match(message, /2개/);
  assert.doesNotMatch(
    title + message,
    /shop\.example|SKU|light-|95,?000|94,?999/,
  );
  const last = [offer(8, LIMIT)];
  const done = await h.tick(last, last);
  assert.deepEqual(
    done.rows.map((r) => r.left),
    [0, 0, 0],
  );
  assert.deepEqual(
    h.calls.slice(2).map((r) => new URL(r.url).searchParams.get("include")),
    ["7,8,9", "7,9", "8", "8"],
  );
  assert.notEqual(h.calls[4].url, h.calls[5].url);
  for (const { url: target, opts } of h.calls) {
    assert.equal(new URL(target).origin, SITE);
    assert.doesNotMatch(target, /95000|SKU-|token-/);
    assert.equal(opts.credentials, "omit");
    assert.equal(opts.cache, "no-store");
    assert.equal(opts.redirect, "error");
    assert.equal(opts.referrerPolicy, "no-referrer");
    assert.equal(opts.body, undefined);
  }
  assert.equal(h.alarms.has("pin"), false);
  assert.equal(h.alarms.has("expire"), true);
  assert.equal((await h.tick()).runs, 2);
  assert.equal(h.notifications.length, 2);
});

test("three alerts require two verified exits, even at identical reentry prices across reboot", async () => {
  const h = browser(),
    low = [offer(7, LIMIT)],
    high = [offer(7, LIMIT + 1)];
  await h.watch(3);
  assert.equal((await h.tick(low, low)).rows[0].left, 2);
  await h.tick(low);
  await h.tick([offer(7, LIMIT - 100)]);
  const invalid = [
    [],
    [offer(7, 120000, { is_in_stock: false })],
    [offer(7, 120000, { sku: "CHANGED" })],
    [offer(7, 120000, { permalink: url(8) })],
  ];
  for (const page of invalid) {
    const plan = await h.tick(page);
    assert.equal(plan.unknown, 1);
    assert.equal(plan.rows[0].ready, false);
  }
  await h.tick(low);
  assert.equal(h.notifications.length, 1);
  h.alarms.clear();
  const restored = await h.boot();
  assert.equal(restored.plan.rows[0].left, 2);
  assert.equal(restored.plan.rows[0].ready, false);
  assert.equal(h.alarms.get("pin").when, restored.plan.next);
  await h.tick(low);
  for (const left of [1, 0]) {
    assert.equal((await h.tick(high)).rows[0].ready, true);
    assert.equal((await h.tick(low, low)).rows[0].left, left);
  }
  await h.boot();
  assert.equal(h.alarms.has("pin"), false);
  assert.equal((await h.tick()).events.length, 3);
  assert.equal(h.notifications.length, 3);
});

test("changed, missing or unavailable confirmation never spends permission", async () => {
  const h = browser(),
    low = [offer(7, LIMIT)];
  await h.watch();
  for (const page of [
    [],
    [offer(7, LIMIT - 1)],
    [offer(7, LIMIT + 1)],
    [offer(7, LIMIT, { is_purchasable: false })],
    [offer(7, LIMIT, { sku: "OTHER" })],
  ]) {
    const plan = await h.tick(low, page);
    assert.equal(plan.unknown, 1);
    assert.equal(plan.rows[0].left, 1);
    assert.equal(plan.rows[0].ready, true);
    assert.deepEqual(plan.events, []);
  }
  const failed = await h.tick(low, { status: 503, body: low });
  assert.equal(failed.failed, true);
  assert.equal(h.notifications.length, 0);
  assert.equal((await h.tick(low, low)).events.length, 1);
});

test("manual cooldown and missed alarms never create a catch-up burst", async () => {
  const h = browser();
  await h.watch();
  h.replies.push([offer()]);
  assert.equal((await h.send("now")).plan.runs, 1);
  h.time += MIN - 1;
  assert.deepEqual(await h.send("now"), { ok: false, wait: true });
  h.time++;
  h.replies.push([offer()]);
  const manual = await h.send("now");
  assert.equal(manual.plan.runs, 2);
  assert.equal(manual.plan.next, START + TICK);
  h.time = START + 6 * TICK;
  h.replies.push([offer()]);
  for (let i = 0; i < 3; i++) h.alarm({ name: "pin" });
  const { plan } = await h.send("status");
  assert.equal(plan.runs, 3);
  assert.equal(plan.next, START + 7 * TICK);
  assert.equal(h.calls.length, 5);
});

test("stop during confirmation aborts work and clears data, notices, badge and alarms", async () => {
  const h = browser(),
    low = [offer(7, LIMIT)];
  await h.watch(3);
  await h.tick(low, low);
  await h.tick([offer()]);
  h.time += TICK;
  const entered = pending(),
    finish = pending();
  h.replies.push(low, (signal) => {
    entered.resolve(signal);
    return finish.promise;
  });
  const running = h.send("now");
  const signal = await entered.promise;
  const stop = h.send("stop");
  assert.equal(signal.aborted, true);
  finish.resolve(low);
  await running;
  assert.equal((await stop).ok, true);
  assert.equal(h.visible, undefined);
  assert.equal(h.badge, "");
  assert.deepEqual(h.local.data, {});
  assert.deepEqual(h.session.data, {});
  assert.equal(h.alarms.size, 0);
  assert.equal((await h.boot()).plan, undefined);
  await h.tick();
  assert.equal(h.notifications.length, 1);
});

test("expiry, clock rollback or a different configured shop erase the approval on restart", async () => {
  for (const change of [
    (h) => {
      h.time = START + DAY;
    },
    (h) => {
      h.time = START - 1;
    },
    (h) => {
      h.site = "https://other.example";
    },
  ]) {
    const h = browser(),
      low = [offer(7, LIMIT)];
    await h.watch(3);
    await h.tick(low, low);
    change(h);
    assert.equal((await h.boot()).plan, undefined);
    assert.equal(h.alarms.size, 0);
    assert.deepEqual(h.local.data, {});
    assert.equal(h.visible, undefined);
    assert.equal(h.badge, "");
    assert.equal(h.calls.length, 4);
  }
});

test("confirmation completing at the 24-hour deadline is too late", async () => {
  const h = browser(),
    low = [offer(7, LIMIT)];
  const plan = await h.watch();
  h.time = plan.end - 1000;
  h.replies.push(low, () => {
    h.time = plan.end;
    return low;
  });
  assert.equal((await h.send("now")).plan, undefined);
  assert.equal(h.notifications.length, 0);
  assert.equal(h.alarms.size, 0);
});

test("network failure crossing the deadline cannot revive an expired plan in the popup", async () => {
  const h = browser();
  const plan = await h.watch();
  h.time = plan.end - 1000;
  h.replies.push(() => {
    h.time = plan.end;
    throw Error("offline");
  });
  const reply = await h.send("now");
  assert.equal(Boolean(reply.plan), false);
  assert.deepEqual(h.local.data, {});
  assert.equal(h.alarms.size, 0);
});

test("cancelling an older preview leaves another window's approved plan alone", async () => {
  const h = browser();
  await h.boot();
  const old = await h.popup();
  old.urls.value = url(7);
  h.replies.push(lookup([offer()]), [offer()]);
  await old.read.onclick();
  const { token } = await h.preview([offer(8)]);
  const started = await h.send("start", { token, count: 1, limit: LIMIT });
  assert.equal(started.ok, true);
  await old.back.onclick();
  const { plan } = await h.send("status");
  assert.equal(plan?.rows[0].id, 8);
});

test("preview cancellation clears only its own approval token", async () => {
  const h = browser();
  await h.boot();
  const ui = await h.popup();
  ui.urls.value = url(7);
  h.replies.push(lookup([offer()]), [offer()]);
  await ui.read.onclick();
  const token = h.session.data.preview.token;
  await ui.back.onclick();
  assert.equal(ui.setup.hidden, false);
  assert.equal(ui.approve.hidden, true);
  assert.equal(h.session.data.preview, undefined);
  const replay = await h.send("start", { token, limit: LIMIT, count: 1 });
  assert.equal(replay.ok, false);
  assert.equal(h.local.data.plan, undefined);
});

test("a stale popup cannot interrupt the replacement watch's in-flight confirmation", async () => {
  const h = browser(),
    old = await h.watch();
  const stale = await h.popup();
  await h.send("stop", { token: old.token });
  const next = await h.preview([offer(8)]);
  await h.send("start", { token: next.token, count: 1, limit: LIMIT });
  const low = [offer(8, LIMIT)];
  const waiting = pending(),
    finish = pending();
  h.replies.push(low, (signal) => {
    waiting.resolve(signal);
    return finish.promise;
  });
  const busy = h.send("now", { token: next.token });
  const signal = await waiting.promise;
  const dismissed = stale.stop.onclick();
  finish.resolve(low);
  await Promise.all([busy, dismissed]);
  assert.equal(signal.aborted, false);
  assert.equal(h.notifications.length, 1);
  assert.equal(h.local.data.plan.rows[0].id, 8);
});

test("a failed browser notification is recorded honestly without an automatic resend", async () => {
  const h = browser(),
    low = [offer(7, LIMIT)];
  await h.watch();
  h.rejectNotice = true;
  const failed = await h.tick(low, low);
  assert.equal(failed.events[0].receipt, "failed");
  assert.equal(failed.rows[0].left, 0);
  await h.boot();
  await h.tick();
  assert.equal(h.notifications.length, 1);
  const popup = await h.popup();
  assert.match(popup.events.children[0].textContent, /실패/);
  assert.equal(popup.now.hidden, true);
});

test("restart with an unconfirmed delivery receipt does not silently replay the notification", async () => {
  const h = browser(),
    low = [offer(7, LIMIT)];
  await h.watch(3);
  await h.tick(low, low);
  // Emulate storage surviving a worker exit between recording a hit and saving its receipt.
  h.local.data.plan.events[0].receipt = "pending";
  h.alarms.clear();
  await h.boot();
  const result = await h.tick(low);
  assert.equal(result.rows[0].left, 2);
  assert.equal(h.notifications.length, 1);
  const ui = await h.popup();
  assert.match(ui.events.children[0].textContent, /미확인/);
});

test("popup prefills only a supported URL, renders the actual hit price, then clears on stop", async () => {
  const h = browser();
  await h.boot();
  h.activeTab = url(7) + "?coupon=private";
  assert.equal((await h.popup()).urls.value, "");
  h.activeTab = url(7);
  const ui = await h.popup();
  assert.equal(ui.urls.value, url(7));
  assert.equal(ui.setup.hidden, false);
  assert.equal(h.calls.length, 0);
  h.replies.push(lookup([offer()]), [offer()]);
  await ui.read.onclick();
  assert.equal(ui.approve.hidden, false);
  assert.equal(ui.count.value, "1");
  ui.limit.value = "120000";
  await ui.start.onclick();
  assert.match(ui.status.textContent, /낮/);
  assert.equal(h.local.data.plan, undefined);
  ui.limit.value = String(LIMIT);
  ui.count.value = "3";
  await ui.start.onclick();
  assert.equal(ui.live.hidden, false);
  assert.equal(h.local.data.plan.count, 3);
  assert.equal(ui.urls.value, "");
  h.replies.push([offer(7, LIMIT)], [offer(7, LIMIT)]);
  await ui.now.onclick();
  assert.match(ui.events.children[0].textContent, /수락/);
  assert.match(ui.events.children[1].children[0].textContent, /95,000원/);
  assert.match(ui.watched.children[0].textContent, /120,000원/);
  await ui.stop.onclick();
  assert.equal(ui.setup.hidden, false);
  assert.equal(
    ui.events.children.length +
      ui.items.children.length +
      ui.watched.children.length,
    0,
  );
  assert.equal(ui.limit.value, "");
  assert.equal(ui.count.value, "1");
  assert.deepEqual(h.local.data, {});
});

function pending() {
  let resolve;
  const promise = new Promise((f) => {
    resolve = f;
  });
  return { promise, resolve };
}
test("minute mode ends after one hour and notification clicks open only the local record", async () => {
  const h = browser();
  await h.boot();
  const { token } = await h.preview();
  for (const minutes of [0, 2, "1", null])
    assert.equal(
      (await h.send("start", { minutes, token, count: 3, limit: LIMIT })).ok,
      false,
    );
  const { plan } = await h.send("start", {
    minutes: 1,
    token,
    count: 3,
    limit: LIMIT,
  });
  assert.equal(plan.interval, 60000);
  assert.equal(plan.end - plan.start, 3600000);
  assert.equal(h.alarms.get("pin").periodInMinutes, 1);
  h.time = plan.next;
  h.replies.push([offer(7, LIMIT)], [offer(7, LIMIT)]);
  h.alarm({ name: "pin" });
  await h.send("status");
  h.click("drop");
  await h.send("status");
  assert.equal(h.opened.url, "chrome-extension://pin/popup.html");
  h.time = plan.end;
  h.opened = undefined;
  h.click("drop");
  assert.equal((await h.send("status")).plan, undefined);
  assert.equal(h.opened, undefined);
});

test("a separately selected long watch follows 6h intervals until day 30, including after restart", async () => {
  const h = browser();
  await h.boot();
  const { token } = await h.preview();
  const { plan } = await h.send("start", {
    minutes: 360,
    token,
    count: 1,
    limit: LIMIT,
  });
  assert.equal(plan.end, START + 30 * DAY);
  assert.equal(plan.interval, DAY / 4);
  assert.equal(plan.next, START + DAY / 4);
  assert.equal(h.alarms.get("pin").periodInMinutes, 360);
  h.alarms.clear();
  h.time = START + 26 * DAY;
  await h.boot();
  assert.equal(h.alarms.get("pin").periodInMinutes, 360);
  h.time = START + 30 * DAY;
  h.alarm({ name: "pin" });
  assert.equal((await h.send("status")).plan, undefined);
  assert.equal(h.calls.length, 2);
  assert.equal(h.alarms.size, 0);
});

// The seller only sees the URL of each fake request. Echo its current check,
// including on the second pass, never a value taken from the worker's state.
function parcelBrowser() {
  const h = browser();
  h.uuids = [];
  h.uuid = () => {
    const uuid =
      "bf113a1b-d4ed-41c0-a100-" + (++h.serial).toString(16).padStart(12, "0");
    h.uuids.push(uuid);
    return uuid;
  };
  return h;
}
const seconds = (h) => Math.floor(h.time / 1000);
const params = (call) => new URL(call.url).searchParams;
function parcel(h, shipping = 6000, changes = {}, unit = 90000, id = 7) {
  const row = offer(id, unit);
  const read = seconds(h);
  row.extensions = {
    "offerwatch-delivery": {
      check: params(h.calls.at(-1)).get("offerwatch_check"),
      profile: "KR-single-no-extras-v1",
      id,
      sku: row.sku,
      unit,
      shipping,
      total: unit + shipping,
      read,
      until: read + 600,
      sale_from: 0,
      sale_end: 0,
      ...changes,
    },
  };
  return row;
}
const page =
  (h, ...args) =>
  () => [parcel(h, ...args)];
async function parcelPreview(h, reply = page(h)) {
  h.replies.push(lookup([offer()]), reply);
  return h.send("read", { raw: url(7), delivered: true });
}
async function parcelWatch(h, count = 1) {
  await h.boot();
  const sample = await parcelPreview(h);
  assert.equal(sample.ok, true);
  const result = await h.send("start", {
    token: sample.preview.token,
    count,
    limit: LIMIT,
  });
  assert.equal(result.ok, true);
  assert.equal(result.plan.delivered, true);
  return result.plan;
}

test("delivered: the notification must still have 62 seconds left after the last local write", async () => {
  const h = parcelBrowser();
  await parcelWatch(h);
  const save = h.local.set;
  h.local.set = async (data) => {
    await save.call(h.local, data);
    if (data.plan?.events[0]?.receipt === "pending") h.time += 1;
  };
  const low = () => {
    const until = seconds(h) + 62;
    return [parcel(h, 5000, { until, sale_end: until })];
  };
  const result = await h.tick(low, low);
  assert.equal(h.notifications.length, 0);
  assert.equal(result.rows[0].left, 1);
  assert.equal(result.events.length, 0);
});

test("delivered: only an opted-in preview can bind the higher total to a watch", async () => {
  const h = parcelBrowser();
  await h.boot();
  for (const delivered of [1, "true", null, {}])
    assert.equal((await h.send("read", { raw: url(7), delivered })).ok, false);
  assert.equal(h.calls.length, 0);
  const { preview } = await parcelPreview(h);
  assert.equal(preview.delivered, true);
  const start = { token: preview.token, count: 1, delivered: false };
  for (const limit of [96000, 96001, 95000.1])
    assert.equal((await h.send("start", { ...start, limit })).ok, false);
  const { plan } = await h.send("start", { ...start, limit: LIMIT });
  assert.equal(plan.delivered, true);
  assert.equal(plan.rows[0].price, 90000);
  assert.equal(plan.rows[0].shipping, 6000);
  assert.equal(plan.rows[0].total, 96000);
  assert.equal(plan.rows[0].until, seconds(h) + 600);
  assert.equal(plan.interval, TICK);
  assert.equal(plan.end, START + DAY);
  // The preview's quote has expired by now. Fresh seller evidence is required.
  const high = await h.tick(page(h, 5001));
  assert.equal(high.events.length, 0);
  assert.equal(high.unknown, 0);
  const low = page(h, 5000);
  const done = await h.tick(low, low);
  assert.equal(done.rows[0].left, 0);
  assert.equal(done.events[0].receipt, "accepted");
  assert.deepEqual(done.events[0].hits, [
    {
      id: 7,
      sku: "SKU-7",
      url: url(7),
      price: 90000,
      shipping: 5000,
      total: LIMIT,
      until: seconds(h) + 600,
      saleFrom: 0,
      saleEnd: 0,
    },
  ]);
  assert.equal(h.notifications.length, 1);
  const { title, message } = h.notifications[0].payload;
  assert.match(title, /배송 포함/);
  assert.match(message, /1개.*총액/);
  assert.doesNotMatch(
    title + message,
    /shop\.example|SKU-|light-|9[056],?000|5,?000|6,?000/,
  );
  assert.doesNotMatch(h.calls[0].url, /offerwatch/);
  const checks = new Set();
  for (const [i, call] of h.calls.slice(1).entries()) {
    const args = params(call);
    const [check] = args.getAll("offerwatch_check");
    assert.deepEqual(args.getAll("offerwatch_check"), [check]);
    assert.match(check, /^[0-9a-f]{32}$/);
    assert.ok(h.uuids.some((uid) => uid.replaceAll("-", "") === check));
    assert.ok(!checks.has(check));
    checks.add(check);
    assert.notEqual(check, plan.token.replaceAll("-", ""));
    assert.ok(!JSON.stringify(done).includes(check));
    assert.ok(
      args.get("_fields").split(",").includes("extensions.offerwatch-delivery"),
    );
    assert.equal(args.get("include"), "7");
    assert.equal(args.get("orderby"), i === 3 ? "include" : null);
    assert.equal(new URL(call.url).origin, SITE);
    assert.doesNotMatch(call.url, /95000|SKU-|light-|limit=|token=/);
    assert.equal(call.opts.cache, "no-store");
    assert.equal(call.opts.credentials, "omit");
    assert.equal(call.opts.body, undefined);
  }
  assert.equal(checks.size, 4);
});

test("delivered: item-only defaults ignore unsolicited seller data and start-time mode changes", async () => {
  const h = parcelBrowser();
  await h.boot();
  const ui = await h.popup();
  assert.equal(ui.basis.value, "item");
  assert.equal(ui.scope.hidden, true);
  assert.equal(ui.minutes.value, "15");
  assert.equal(ui.count.value, "1");
  const { token, delivered, rows } = await h.preview([
    offer(7, 120000, {
      extensions: { "offerwatch-delivery": { shipping: 9000, total: 129000 } },
    }),
  ]);
  assert.equal(delivered, false);
  assert.equal("total" in rows[0], false);
  const { plan } = await h.send("start", {
    token,
    count: 1,
    limit: LIMIT,
    delivered: true,
  });
  assert.equal(plan.delivered, false);
  assert.equal(plan.interval, TICK);
  assert.equal(plan.end, START + DAY);
  const item = [
    offer(7, LIMIT, {
      extensions: { "offerwatch-delivery": { total: 129000 } },
    }),
  ];
  assert.deepEqual((await h.tick(item, item)).events[0].hits, [
    { id: 7, price: LIMIT },
  ]);
  assert.match(h.notifications[0].payload.title, /상품가/);
  for (const call of h.calls) assert.doesNotMatch(call.url, /offerwatch/);
});

test("delivered: reject missing proof, replay, wrong identity and malformed won amounts", async () => {
  const h = parcelBrowser();
  await h.boot();
  for (const check of [
    "",
    "0".repeat(31),
    "0".repeat(33),
    "F".repeat(32),
    "a&include=7",
    1,
  ])
    assert.throws(() => proof.query(SITE, false, "include", [7], false, check));
  const { preview } = await parcelPreview(h);
  const previous = params(h.calls.at(-1)).get("offerwatch_check");
  assert.equal((await parcelPreview(h, [offer()])).ok, false);
  assert.equal(
    (await h.send("start", { token: preview.token, count: 1, limit: LIMIT }))
      .ok,
    false,
  );
  for (const patch of [
    { check: previous },
    { check: undefined },
    { profile: "other" },
    { id: 8 },
    { sku: "sku-7" },
    { unit: 89999, total: 95999 },
    { total: 95999 },
    { total: "96000" },
    { shipping: undefined },
    { shipping: "6000" },
    { shipping: -1, total: 89999 },
    { shipping: 0.1, total: 90000.1 },
    { shipping: 1e12, total: 1e12 + 90000 },
  ]) {
    const r = await parcelPreview(h, page(h, 6000, patch));
    assert.equal(r.ok, false, Object.keys(patch).join(","));
    assert.equal(h.session.data.preview, undefined);
  }
  assert.equal(
    (await parcelPreview(h, page(h, 0))).preview.rows[0].total,
    90000,
  );
});

test("delivered: check seller timestamps independently of the HTTP date and again at approval", async () => {
  const h = parcelBrowser();
  await h.boot();
  const now = seconds(h);
  for (const patch of [
    { read: now - 21 },
    { read: now + 4 },
    { read: String(now) },
    { read: now + 0.1 },
    { until: undefined },
    { until: now + 61 },
    { until: now + 86401 },
    { until: now * 1000 },
    { until: now + 62.5 },
    { until: String(now + 600) },
    { sale_from: now + 1 },
    { sale_from: -1 },
    { sale_from: undefined },
    { sale_end: now + 599 },
    { sale_end: null },
    { sale_end: "0" },
    { sale_end: now - 1 },
  ])
    assert.equal(
      (await parcelPreview(h, page(h, 6000, patch))).ok,
      false,
      JSON.stringify(patch),
    );
  for (const patch of [
    { read: now - 20 },
    { read: now + 3 },
    { until: now + 86400 },
    { sale_from: now, sale_end: now + 600 },
  ])
    assert.equal(
      (await parcelPreview(h, page(h, 6000, patch))).ok,
      true,
      JSON.stringify(patch),
    );
  const { preview } = await parcelPreview(
    h,
    page(h, 6000, { until: now + 62, sale_end: now + 62 }),
  );
  h.time += 1; // Preview token is still fresh, but 61.999 seconds is too short.
  assert.equal(
    (await h.send("start", { token: preview.token, count: 1, limit: LIMIT }))
      .ok,
    false,
  );
  assert.equal(h.local.data.plan, undefined);
  assert.equal(h.alarms.has("pin"), false);
});

test("delivered: 62 seconds at the second read is inclusive, 61.999 is held", async () => {
  const h = parcelBrowser();
  await parcelWatch(h);
  for (const delay of [1001, 1000]) {
    const until = seconds(h) + TICK / 1000 + 63;
    const low = page(h, 0, { until, sale_end: until });
    const plan = await h.tick(low, () => {
      h.time += delay;
      return low();
    });
    if (delay === 1001) {
      assert.equal(plan.unknown, 1);
      assert.equal(plan.rows[0].left, 1);
      assert.equal(h.notifications.length, 0);
      h.time = Math.ceil(h.time / 1000) * 1000;
    } else {
      assert.equal(plan.events[0].hits[0].saleEnd, until);
      assert.equal(plan.events[0].hits[0].shipping, 0);
      assert.equal(h.notifications.length, 1);
    }
  }
});

test("delivered: confirmation requires the same breakdown, validity and sale interval", async () => {
  const h = parcelBrowser();
  await parcelWatch(h);
  const low = page(h, 5000);
  const replayFirst = () => [
    parcel(h, 5000, { check: params(h.calls.at(-2)).get("offerwatch_check") }),
  ];
  for (const bad of [
    [],
    [offer(7, 90000)],
    replayFirst,
    page(h, 5001),
    page(h, 4999),
    page(h, 4000, {}, 91000),
    () => [parcel(h, 5000, { until: seconds(h) + 601 })],
    () => [parcel(h, 5000, { sale_from: seconds(h) - 1 })],
    () => [parcel(h, 5000, { sale_end: seconds(h) + 700 })],
  ]) {
    const plan = await h.tick(low, bad);
    assert.equal(plan.unknown, 1);
    assert.equal(plan.rows[0].left, 1);
    assert.equal(plan.rows[0].ready, true);
    assert.equal(plan.events.length, 0);
  }
  assert.equal(h.notifications.length, 0);
  const done = await h.tick(low, low);
  assert.equal(done.events.length, 1);
  assert.equal(h.notifications.length, 1);
});

test("delivered: only two matching highs rearm the same delivered total across restarts", async () => {
  const h = parcelBrowser();
  await parcelWatch(h, 3);
  const low = page(h, 5000),
    high = page(h, 5001);
  assert.equal((await h.tick(low, low)).rows[0].left, 2);
  for (const inputs of [
    [[]],
    [[offer(7, 120000)]],
    [page(h, 5001, { total: 0 })],
    [high, []],
    [high, low],
    [high, page(h, 6000)],
    [high, page(h, 4001, {}, 91000)],
    [high, page(h, 5001, { check: "0".repeat(32) })],
    [high, () => [parcel(h, 5001, { until: seconds(h) + 601 })]],
  ]) {
    const plan = await h.tick(...inputs);
    assert.equal(plan.unknown, 1);
    assert.equal(plan.rows[0].ready, false);
    assert.equal(plan.rows[0].left, 2);
    assert.equal((await h.tick(low)).events.length, 1);
  }
  assert.equal(h.notifications.length, 1);
  h.alarms.clear();
  const restored = (await h.boot()).plan;
  assert.equal(restored.delivered, true);
  assert.equal(restored.rows[0].ready, false);
  assert.equal(h.alarms.get("pin").when, restored.next);
  for (const remaining of [1, 0]) {
    assert.equal((await h.tick(high, high)).rows[0].ready, true);
    const plan = await h.tick(low, low);
    assert.equal(plan.rows[0].left, remaining);
    assert.equal(plan.rows[0].ready, false);
  }
  assert.equal(h.notifications.length, 3);
  assert.equal(h.alarms.has("pin"), false);
  assert.equal((await h.tick()).events.length, 3);
});

async function twoParcels(h, count = 1) {
  await h.boot();
  const rows = [offer(8), offer(7)];
  h.replies.push(lookup(rows), () => [
    parcel(h),
    parcel(h, 6000, {}, 90000, 8),
  ]);
  const { preview } = await h.send("read", {
    raw: rows.map((r) => r.permalink).join("\n"),
    delivered: true,
  });
  const { plan } = await h.send("start", {
    token: preview.token,
    count,
    limit: LIMIT,
  });
  assert.deepEqual(
    plan.rows.map((r) => r.id),
    [8, 7],
  );
}
test("delivered: one unavailable seller quote never masks a valid peer or triggers item fallback", async () => {
  const h = parcelBrowser();
  await twoParcels(h, 3);
  const pair = (a, b) => () => [parcel(h, a), parcel(h, b, {}, 90000, 8)];
  let plan = await h.tick(
    () => [offer(8, 90000), parcel(h, 5000)],
    page(h, 5000),
  );
  assert.equal(params(h.calls.at(-1)).get("include"), "7");
  assert.equal(plan.unknown, 1);
  assert.deepEqual(
    plan.events[0].hits.map((r) => r.id),
    [7],
  );
  // A high on #7 and a low on #8 now both need independent confirmation.
  plan = await h.tick(pair(6000, 5000), pair(6001, 5000));
  assert.equal(params(h.calls.at(-1)).get("include"), "7,8");
  assert.equal(plan.unknown, 1);
  assert.deepEqual(
    plan.events[0].hits.map((r) => r.id),
    [8],
  );
  assert.deepEqual(
    plan.rows.map((r) => [r.ready, r.left]),
    [
      [false, 2],
      [false, 2],
    ],
  );
  assert.equal((await h.tick(pair(5000, 5000))).events.length, 2);
  assert.equal(h.notifications.length, 2);
});

// Advance the clock during the reservation write, when neither notification
// creation nor a second read can be blamed for the loss of a seller deadline.
function expiringPair(h, onResize = () => {}) {
  const save = h.local.set;
  h.local.set = async (data) => {
    await save.call(h.local, data);
    const event = data.plan?.events[0];
    if (event?.receipt !== "pending") return;
    if (event.hits.length === 2) h.time += 1;
    else onResize();
  };
  return () => [
    parcel(h, 5000, { until: seconds(h) + 62 }),
    parcel(h, 4000, {}, 90000, 8),
  ];
}

test("delivered: prune only the expired item, recompute the notice count and keep watching it", async () => {
  const h = parcelBrowser();
  await twoParcels(h);
  const both = expiringPair(h);
  const result = await h.tick(both, both);
  assert.equal(result.unknown, 1);
  assert.deepEqual(
    result.rows.map((r) => [r.id, r.left, r.ready]),
    [
      [8, 0, false],
      [7, 1, true],
    ],
  );
  assert.deepEqual(
    result.events[0].hits.map((r) => r.id),
    [8],
  );
  assert.equal(result.events[0].receipt, "accepted");
  assert.equal(h.notifications.length, 1);
  assert.match(h.notifications[0].payload.message, /1개/);
  assert.equal(h.alarms.has("pin"), true);
  await h.boot();
  const low = page(h, 5000);
  const done = await h.tick(low, low);
  assert.equal(params(h.calls.at(-2)).get("include"), "7");
  assert.deepEqual(
    done.events.map((e) => e.hits.map((r) => r.id)),
    [[7], [8]],
  );
  assert.equal(h.notifications.length, 2);
  assert.equal(h.alarms.has("pin"), false);
});

test("delivered: withdrawal while shrinking the pending notice suppresses both products", async () => {
  const h = parcelBrowser();
  await twoParcels(h);
  let stop;
  const both = expiringPair(h, () => {
    stop = h.send("stop");
  });
  h.replies.push(both, both);
  await h.send("now");
  assert.ok(stop);
  assert.equal((await stop).ok, true);
  assert.equal(h.notifications.length, 0);
  assert.equal(h.visible, undefined);
  assert.equal(h.badge, "");
  assert.deepEqual(h.local.data, {});
  assert.deepEqual(h.session.data, {});
  assert.equal(h.alarms.size, 0);
  assert.equal((await h.boot()).plan, undefined);
  await h.tick();
});

test("delivered: icon generation failure before a browser request releases the reservation", async () => {
  const h = parcelBrowser();
  await parcelWatch(h);
  const low = page(h, 5000);
  h.rejectIcon = true;
  const plan = await h.tick(low, low);
  assert.equal(plan.failed, true);
  assert.equal(plan.rows[0].ready, true);
  assert.equal(plan.rows[0].left, 1);
  assert.equal(plan.events.length, 0);
  assert.equal(h.notifications.length, 0);
  h.rejectIcon = false;
  assert.equal((await h.tick(low, low)).events[0].receipt, "accepted");
  assert.equal(h.notifications.length, 1);
});

test("delivered: popup explains the selected basis, shows the actual hit breakdown and resets on stop", async () => {
  const h = parcelBrowser();
  await h.boot();
  h.activeTab = url(7);
  const ui = await h.popup();
  assert.match(src("popup.html"), /<option value="delivery">배송 포함/);
  ui.basis.value = "delivery";
  ui.basis.onchange();
  assert.equal(ui.scope.hidden, false);
  h.replies.push(lookup([offer()]), [offer()]);
  await ui.read.onclick();
  assert.equal(ui.setup.hidden, false);
  assert.equal(ui.approve.hidden, true);
  assert.match(ui.status.textContent, /배송 포함.*상품가만으로 대신 알리지 않/);
  h.replies.push(lookup([offer()]), page(h));
  await ui.read.onclick();
  assert.equal(ui.approve.hidden, false);
  assert.equal(h.session.data.preview.delivered, true);
  assert.match(ui.terms.textContent, /한국.*1개.*비회원.*쿠폰 없음/);
  assert.match(ui.basisLimit.textContent, /배송 포함/);
  assert.match(ui.items.children[0].textContent, /배송 포함 96,000원/);
  assert.match(
    ui.items.children[0].children[0].textContent,
    /90,000원.*배송 6,000원/,
  );
  ui.limit.value = "96000";
  await ui.start.onclick();
  assert.equal(h.local.data.plan, undefined);
  assert.equal(ui.approve.hidden, false);
  ui.limit.value = String(LIMIT);
  ui.count.value = "3";
  ui.minutes.value = "1";
  await ui.start.onclick();
  assert.equal(ui.live.hidden, false);
  assert.equal(h.local.data.plan.delivered, true);
  assert.equal(h.local.data.plan.interval, MIN);
  assert.equal(h.local.data.plan.count, 3);
  assert.match(ui.title.textContent, /배송 포함 95,000원/);
  const end = seconds(h) + 1200;
  const low = page(h, 5000, { sale_end: end });
  h.replies.push(low, low);
  await ui.now.onclick();
  const hit = ui.events.children[1].children[0];
  assert.match(hit.textContent, /배송 포함 95,000원/);
  assert.match(
    hit.children[0].textContent,
    /90,000원.*배송 5,000원.*할인 종료/,
  );
  assert.ok(
    hit.children[0].textContent.endsWith(
      new Date(end * 1000).toLocaleString("ko-KR", {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      }),
    ),
  );
  assert.equal(hit.children.at(-1).href, url(7));
  assert.match(ui.watched.children[0].textContent, /배송 포함 96,000원/);
  assert.equal(h.opened, undefined);
  await ui.stop.onclick();
  assert.equal(ui.basis.value, "item");
  assert.equal(ui.scope.hidden, true);
  assert.equal(ui.minutes.value, "15");
  assert.equal(ui.count.value, "1");
  assert.equal(ui.events.children.length, 0);
  assert.deepEqual(h.local.data, {});
  assert.equal(h.visible, undefined);
});

test("delivered: popup explains an expired seller confirmation even before the 2-minute preview expires", async () => {
  const h = parcelBrowser();
  await h.boot();
  h.activeTab = url(7);
  const ui = await h.popup();
  ui.basis.value = "delivery";
  ui.basis.onchange();
  h.replies.push(lookup([offer()]), page(h, 6000, { until: seconds(h) + 62 }));
  await ui.read.onclick();
  h.time += 1;
  ui.limit.value = String(LIMIT);
  await ui.start.onclick();
  assert.equal(h.local.data.plan, undefined);
  assert.equal(ui.approve.hidden, false);
  assert.match(ui.status.textContent, /배송 포함.*합계/);
  assert.match(ui.status.textContent, /기한.*다시 확인/);
});

function boardPage(h, fee = 6000, changes = {}) {
  return () => ({
    body: {
      format: "offerwatch-kr-1",
      origin: SITE,
      read: seconds(h),
      rows: [[7, "SKU-7", 90000, fee, seconds(h) + 600]],
      ...changes,
    },
  });
}
async function boardWatch(h, count = 1) {
  await h.boot();
  h.replies.push(lookup([offer()]), page(h));
  const sample = await h.send("read", {
    raw: url(7),
    delivered: true,
    board: true,
  });
  assert.equal(sample.preview.board, true);
  const result = await h.send("start", {
    token: sample.preview.token,
    count,
    limit: LIMIT,
  });
  assert.ok(result.plan.board);
}
test("shared prices: only an explicit delivered watch may skip a direct reading", async () => {
  const h = parcelBrowser();
  await h.boot();
  assert.equal((await h.send("read", { raw: url(7), board: true })).ok, false);
  assert.equal(
    (await h.send("read", { raw: url(7), delivered: true, board: "yes" })).ok,
    false,
  );
  assert.equal(h.calls.length, 0);
  await boardWatch(h);
  await h.boot();
  const p = await h.tick(boardPage(h));
  assert.equal(p.screened, true);
  assert.equal(h.calls.at(-1).url, SITE + "/offerwatch-board.json");
  assert.equal(h.calls.at(-1).opts.credentials, "omit");
  assert.equal(h.notifications.length, 0);
  const l = page(h, 5000);
  const done = await h.tick(boardPage(h, 5000), l, l);
  assert.equal(done.events[0].hits[0].total, LIMIT);
  assert.equal(h.notifications.length, 1);
});
test("shared prices: false low, false rise and rerun cannot change the alarm budget", async () => {
  const h = parcelBrowser();
  await boardWatch(h, 3);
  const low = page(h, 5000),
    high = page(h);
  assert.equal((await h.tick(boardPage(h, 4000), high)).rows[0].left, 3);
  const first = await h.tick(boardPage(h, 5000), low, low);
  assert.equal(first.rows[0].left, 2);
  await h.tick(boardPage(h, 5000));
  const still = await h.tick(boardPage(h), high, low);
  assert.equal(still.rows[0].ready, false);
  const reset = await h.tick(boardPage(h), high, high);
  assert.equal(reset.rows[0].ready, true);
  await h.tick(boardPage(h, 5000), low, low);
  assert.equal(h.notifications.length, 2);
});
test("shared prices: stale high in the 15-second window can delay the alert until the next round", async () => {
  const h = parcelBrowser();
  await boardWatch(h);
  const low = page(h, 5000);
  const one = await h.tick(() =>
    boardPage(h, 6000, { read: seconds(h) - 15 })(),
  );
  assert.equal(one.screened, true);
  assert.equal(one.events.length, 0);
  const next = await h.tick(
    () => boardPage(h, 6000, { read: seconds(h) - 16 })(),
    low,
    low,
  );
  assert.equal(next.screened, false);
  assert.equal(next.events[0].hits[0].total, LIMIT);
});
test("shared prices: incomplete, expired, misbound, conflicting or invalid observations require direct checks", async () => {
  const bad = [
    (h) => ({ origin: "https://other.example" }),
    (h) => ({ read: seconds(h) + 1 }),
    (h) => ({ format: "different" }),
    (h) => ({ rows: [] }),
    (h) => ({ rows: [[8, "SKU-7", 90000, 6000, seconds(h) + 700]] }),
    (h) => ({ rows: [[7, "sku-7", 90000, 6000, seconds(h) + 700]] }),
    (h) => ({ rows: [[7, "SKU-7", 90000, 6000, seconds(h) + 61]] }),
    (h) => ({ rows: [[7, "SKU-7", 90000, "6000", seconds(h) + 700]] }),
    (h) => ({
      rows: [
        [7, "SKU-7", 90000, 6000, seconds(h) + 700],
        [7, "OTHER", 90000, 6000, seconds(h) + 700],
      ],
    }),
    (h) => ({
      rows: [
        [7, "SKU-7", 90000, 6000, seconds(h) + 700],
        [8, "sku-7", 90000, 5000, seconds(h) + 700],
      ],
    }),
    (h) => ({
      rows: Array.from({ length: 101 }, (_, i) => [
        7 + i,
        "SKU-" + (7 + i),
        90000,
        6000,
        seconds(h) + 700,
      ]),
    }),
    (h) => ({ padding: "x".repeat(16384) }),
  ];
  for (const change of bad) {
    const h = parcelBrowser();
    await boardWatch(h);
    const p = await h.tick(() => boardPage(h, 6000, change(h))(), page(h));
    assert.equal(p.failed, false);
    assert.equal(p.screened, false);
    assert.ok(params(h.calls.at(-1)).get("offerwatch_check"));
  }
});
test("shared prices: cache age relaxation never applies to personal product reads", async () => {
  const h = parcelBrowser();
  await boardWatch(h);
  const aged = (age) => () => ({ ...boardPage(h)(), headers: { age } });
  assert.ok((await h.tick(aged("10"))).screened);
  assert.ok(!(await h.tick(aged("16"), page(h))).screened);
  const bad = await h.tick({ status: 404 }, () => ({
    body: [parcel(h)],
    headers: { age: "1" },
  }));
  assert.equal(bad.failed, true);
  assert.equal(bad.events.length, 0);
});
test("shared prices: manual check bypasses the board, even after a skipped automatic round", async () => {
  const h = parcelBrowser();
  await boardWatch(h);
  await h.tick(boardPage(h));
  h.time += MIN;
  h.replies.push(page(h, 5000), page(h, 5000));
  const { plan } = await h.send("now");
  assert.equal(plan.screened, false);
  assert.equal(plan.events[0].hits[0].total, LIMIT);
  await h.send("stop");
  assert.deepEqual(h.local.data, {});
});
test("shared prices: cancellation during loading never starts the fallback", async () => {
  const h = parcelBrowser();
  await boardWatch(h);
  const ready = pending();
  const load = (signal) =>
    new Promise((_, reject) => {
      signal.addEventListener("abort", () => reject(Error("closed")));
      ready.resolve();
    });
  const run = h.tick(load);
  await ready.promise;
  const stop = h.send("stop");
  await run;
  await stop;
  assert.equal(h.notifications.length, 0);
  assert.deepEqual(h.local.data, {});
});
test("shared prices: explicit selection and disclosure survive preview, reset after withdrawal", async () => {
  const h = parcelBrowser();
  await h.boot();
  const ui = await h.popup();
  ui.urls.value = url(7);
  ui.basis.value = "board";
  ui.basis.onchange();
  assert.equal(ui.boardNote.hidden, false);
  h.replies.push(lookup([offer()]), page(h));
  await ui.read.onclick();
  assert.match(ui.terms.textContent, /15초/);
  ui.limit.value = String(LIMIT);
  await ui.start.onclick();
  assert.match(ui.progress.textContent, /가격표 우선/);
  await ui.stop.onclick();
  assert.equal(ui.boardNote.hidden, true);
  assert.equal(ui.basis.value, "item");
});

const rev1 = "f".repeat(32),
  rev2 = "a".repeat(32);
const marker =
  (h, tag = rev1, upd = {}) =>
  () => ({
    body: {
      format: "ow-signal-1",
      origin: SITE,
      tag,
      at: seconds(h),
      read: seconds(h),
      ...upd,
    },
  });
const snapshot = (h, tag = rev1, fee = 6000, upd = {}) =>
  boardPage(h, fee, { tag, ...upd });
async function watchingPulse() {
  const h = parcelBrowser();
  await h.boot();
  h.replies.push(lookup([offer()]), page(h));
  const sample = await h.send("read", {
    raw: url(7),
    delivered: true,
    board: true,
    pulse: true,
  });
  const result = await h.send("start", {
    token: sample.preview.token,
    count: 3,
    limit: LIMIT,
    minutes: 1,
  });
  assert.equal(result.plan.pulse, true);
  h.minute = (...args) => {
    h.time -= TICK - MIN;
    return h.tick(...args);
  };
  return h;
}
test("pulse: fresh signal reuses a matching quiet decision after restart and unchanged re-audit", async () => {
  const h = await watchingPulse(),
    read = seconds(h);
  const first = await h.minute(
    marker(h, rev1, { read }),
    snapshot(h, rev1, 6000, { read }),
  );
  assert.equal(first.screened, true);
  assert.equal(first.reused, false);
  assert.deepEqual(Object.keys(first.memo).sort(), [
    "at",
    "read",
    "tag",
    "until",
  ]);
  assert.equal(h.calls.at(-2).url, SITE + "/offerwatch-pulse.json");
  await h.boot();
  assert.equal((await h.minute(marker(h, rev1, { read }))).reused, true);
  const next = await h.minute(marker(h));
  assert.equal(next.memo.read, seconds(h));
  assert.equal(next.reused, true);
  assert.equal(h.notifications.length, 0);
});
test("pulse: both drop and rearm require two agreeing direct observations", async () => {
  const h = await watchingPulse(),
    low = page(h, 5000),
    high = page(h);
  await h.minute(marker(h), snapshot(h));
  const drop = () =>
    h.minute(marker(h, rev2), snapshot(h, rev2, 5000), low, low);
  assert.equal((await drop()).memo, undefined);
  assert.equal(
    (await h.minute(marker(h, rev2), snapshot(h, rev2, 5000))).screened,
    true,
  );
  assert.equal(
    (await h.minute(marker(h), snapshot(h), high, low)).rows[0].ready,
    false,
  );
  assert.equal(
    (await h.minute(marker(h), snapshot(h), high, high)).rows[0].ready,
    true,
  );
  assert.equal((await drop()).events.length, 2);
});
test("pulse: stale, malformed, reversed or cross-origin signals fail over even when tag matches", async () => {
  for (const bad of [
    (t) => ({ at: t + 1 }),
    (t) => ({ at: t - 6, read: t - 6 }),
    (t) => ({ read: t - 300 }),
    (t) => ({ read: t - 61 }),
    (t) => ({ read: t + 1 }),
    () => ({ origin: "https://other.example" }),
    () => ({ tag: "z".repeat(32) }),
    () => ({ format: "ow-signal-2" }),
  ]) {
    const h = await watchingPulse();
    await h.minute(marker(h), snapshot(h));
    const low = page(h, 5000);
    const result = await h.minute(
      () => marker(h, rev1, bad(seconds(h)))(),
      low,
      low,
    );
    assert.equal(result.events.length, 1);
    assert.equal(result.memo, undefined);
  }
});
test("pulse: tag/read mismatch, absent row, near expiry and expired signal after I/O never suppress", async () => {
  for (const which of ["tag", "read", "absent", "expiry", "slow"]) {
    const h = await watchingPulse();
    const sheet = () => {
      const now = seconds(h);
      const body = snapshot(h, which === "tag" ? rev2 : rev1, 6000, {
        read: which === "read" ? now - 1 : now,
        rows: [
          [
            which === "absent" ? 8 : 7,
            "SKU-7",
            90000,
            6000,
            now + (which === "expiry" ? 61 : 600),
          ],
        ],
      })();
      if (which === "slow") h.time += 5100;
      return body;
    };
    assert.equal((await h.minute(marker(h), sheet, page(h))).screened, false);
  }
});
test("pulse: reused verdict cannot outlive row expiry or a failed direct attempt", async () => {
  const h = await watchingPulse();
  await h.minute(
    marker(h),
    snapshot(h, rev1, 6000, {
      rows: [[7, "SKU-7", 90000, 6000, seconds(h) + 181]],
    }),
  );
  assert.equal(
    (
      await h.minute(
        marker(h),
        snapshot(h, rev1, 6000, {
          rows: [[7, "SKU-7", 90000, 6000, seconds(h) + 121]],
        }),
        page(h),
      )
    ).screened,
    false,
  );
  await h.minute(marker(h), snapshot(h));
  h.time += MIN;
  h.replies.push({ status: 503 });
  const { plan } = await h.send("now");
  assert.equal(plan.memo, undefined);
  assert.equal(plan.failed, true);
  await h.minute(marker(h), snapshot(h));
  await h.send("stop");
  assert.deepEqual(h.local.data, {});
});
test("pulse: one slow public signal cannot start requests past cancellation", async () => {
  const h = await watchingPulse(),
    waiting = pending();
  const run = h.minute(
    (signal) =>
      new Promise((_, reject) => {
        signal.addEventListener("abort", () => reject(Error("cancelled")));
        waiting.resolve();
      }),
  );
  await waiting.promise;
  const stop = h.send("stop");
  await run;
  await stop;
  assert.deepEqual(h.local.data, {});
});
test("pulse: explicit approval in the popup and mandatory delivery and board flags", async () => {
  const h = parcelBrowser();
  await h.boot();
  for (const fields of [
    { pulse: true },
    { pulse: true, delivered: true },
    { pulse: true, board: true },
    { pulse: 1, board: true, delivered: true },
  ])
    assert.equal((await h.send("read", { raw: url(7), ...fields })).ok, false);
  assert.equal(h.calls.length, 0);
  const ui = await h.popup();
  ui.urls.value = url(7);
  ui.basis.value = "pulse";
  ui.basis.onchange();
  assert.equal(ui.pulseNote.hidden, false);
  assert.equal(ui.boardNote.hidden, true);
  h.replies.push(lookup([offer()]), page(h));
  await ui.read.onclick();
  assert.match(ui.terms.textContent, /5분/);
  ui.limit.value = String(LIMIT);
  await ui.start.onclick();
  assert.match(ui.progress.textContent, /변경 신호 우선/);
  await ui.stop.onclick();
  assert.equal(ui.pulseNote.hidden, true);
  assert.equal(ui.basis.value, "item");
});

const trail = (h, from, tag, rows, more = {}) =>
  marker(h, tag, { format: "ow-trail-1", from, rows, ...more });
const amendment = (h, fee = 6000, key = 7) => [
  key,
  "SKU-" + key,
  90000,
  fee,
  seconds(h) + 600,
];
async function watchedTrail() {
  const h = await watchingPulse();
  await h.minute(trail(h, null, rev1, []), snapshot(h));
  return h;
}
test("changed rows: unrelated updates survive restart and never require a per-watch URL", async () => {
  const h = await watchedTrail(),
    extra = amendment(h, 1, 9);
  await h.boot();
  const next = await h.minute(trail(h, rev1, rev2, [extra]));
  assert.equal(next.applied, true);
  assert.equal(next.reused, false);
  assert.equal(next.memo.tag, rev2);
  assert.equal(next.rows[0].ready, true);
  assert.equal(h.calls.at(-1).url, SITE + "/offerwatch-pulse.json");
  const same = await h.minute(trail(h, rev1, rev2, [extra]));
  assert.equal(same.reused, true);
  assert.equal(same.applied, false);
  assert.equal(h.notifications.length, 0);
});
test("changed rows: watched high remains quiet, new deadline preserved, two fresh quotes required at crossing", async () => {
  const h = await watchedTrail();
  const next = await h.minute(trail(h, rev1, rev2, [amendment(h, 5500)]));
  assert.equal(next.applied, true);
  assert.equal(next.memo.until, seconds(h) + 540);
  const low = page(h, 5000);
  const match = await h.minute(
    trail(h, rev2, rev1, [amendment(h, 5000)]),
    low,
    low,
  );
  assert.equal(match.events.length, 1);
  assert.equal(match.events[0].hits[0].total, LIMIT);
  assert.equal(match.memo, undefined);
  assert.equal(
    h.calls.slice(-3).some((x) => x.url.endsWith("board.json")),
    false,
  );
  assert.equal(h.notifications.length, 1);
});
test("changed rows: a changed fee alone or a single live quote cannot create or rearm a notice", async () => {
  const h = await watchedTrail(),
    high = page(h),
    low = page(h, 5000);
  const mismatch = await h.minute(
    trail(h, rev1, rev2, [amendment(h, 5000)]),
    low,
    high,
  );
  assert.equal(mismatch.unknown, 1);
  assert.equal(mismatch.events.length, 0);
  await h.minute(trail(h, null, rev2, []), snapshot(h, rev2, 5000), low, low);
  await h.minute(trail(h, null, rev2, []), snapshot(h, rev2, 5000));
  const kept = await h.minute(trail(h, rev2, rev1, [amendment(h)]), high, low);
  assert.equal(kept.rows[0].ready, false);
  assert.equal(h.notifications.length, 1);
});
test("changed rows: missed intermediate board, deletion or publisher restart needs full resync", async () => {
  for (const from of [null, "c".repeat(32)]) {
    const h = await watchedTrail();
    const rows = from ? [amendment(h)] : [];
    const current = await h.minute(
      trail(h, from, rev2, rows),
      snapshot(h, rev2, 6000, from ? { rows } : {}),
    );
    assert.equal(current.applied, false);
    assert.equal(current.screened, true);
    assert.equal(current.memo.tag, rev2);
    assert.equal(h.calls.at(-1).url, SITE + "/offerwatch-board.json");
  }
});
test("changed rows: reject malformed, expired, duplicate or mixed versions even on cached tag", async () => {
  for (const fault of [
    "expiry",
    "duplicate",
    "sku",
    "empty",
    "loop",
    "unknown",
    "short",
    "stale",
    "overflow",
    "unexpected",
    "invalid",
  ]) {
    const h = await watchedTrail();
    const update = () => {
      const a = amendment(h);
      let from = rev1,
        tag = rev2,
        rows = [a],
        patch = {};
      if (fault === "expiry") a[4] = seconds(h) + 61;
      if (fault === "duplicate") {
        rows = [a, a];
        tag = rev1;
        from = rev2;
      }
      if (fault === "sku") a[1] = "REPLACED";
      if (fault === "empty") rows = [];
      if (fault === "loop") from = tag;
      if (fault === "unknown") from = "invalid";
      if (fault === "short") a.pop();
      if (fault === "stale") patch.read = seconds(h) - 90;
      if (fault === "overflow")
        rows = Array.from({ length: 17 }, (_, i) => amendment(h, 6000, i + 1));
      if (fault === "unexpected") from = null;
      if (fault === "invalid") a[2] = -1;
      return trail(h, from, tag, rows, patch)();
    };
    const direct = await h.minute(update, page(h));
    assert.equal(direct.memo, undefined);
    assert.equal(direct.screened, false);
  }
});
test("changed rows: a conflicting bootstrap board or missing requested row needs a direct check", async () => {
  const h = await watchingPulse();
  const a = amendment(h, 5000);
  const res = await h.minute(
    trail(h, rev1, rev2, [a]),
    snapshot(h, rev2),
    page(h),
  );
  assert.equal(res.screened, false);
  assert.equal(res.memo, undefined);
});
test("two consecutive updates: verify every supplied row and the exact earlier base", async () => {
  const h = await watchedTrail(),
    previous = "b".repeat(32);
  const two = trail(h, previous, rev2, [amendment(h), amendment(h, 5500, 8)], {
    via: rev1,
  });
  const updated = await h.minute(two);
  assert.ok(updated.applied);
  assert.equal(updated.memo.tag, rev2);
  const low = page(h, 5000);
  const fee = trail(
    h,
    previous,
    rev1,
    [amendment(h, 5000), amendment(h, 7000, 8)],
    { via: rev2 },
  );
  const done = await h.minute(fee, low, low);
  assert.equal(done.events.length, 1);
  assert.equal(done.events[0].hits[0].shipping, 5000);
  assert.equal(done.memo, undefined);
});
test("two consecutive updates: broken links fail closed to the shop", async () => {
  for (const invalid of [null, 123, rev1, rev2, "bad"]) {
    const h = await watchedTrail();
    const fallback = await h.minute(
      trail(h, rev1, rev2, [amendment(h)], { via: invalid }),
      page(h),
    );
    assert.equal(fallback.screened, false);
    assert.equal(fallback.memo, undefined);
  }
});
test("unrecognized earlier version needs the full price list", async () => {
  const h = await watchedTrail();
  const rows = [amendment(h)];
  const next = await h.minute(
    trail(h, "b".repeat(32), rev2, rows, { via: "c".repeat(32) }),
    snapshot(h, rev2, 6000, { rows }),
  );
  assert.ok(next.screened && !next.applied);
});
