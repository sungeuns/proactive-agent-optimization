"use strict";

// Tiny synchronous stand-in lets tests inject failures on either side of the
// native DOM replacement. Browser visibility is measured in the separate trial.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const vm = require("node:vm");
const mount = require("../docs/catch-mount.js");

const watch = { series: "Coast", sku: "SKU0000", cap: 100000, stop: 130 };
function packet(observed = 100) {
  const { series, sku, cap } = watch;
  const t = observed * 1000;
  const sale = t + 12000;
  return {
    series,
    sku,
    cap,
    observed,
    sale,
    firm: t + 5000,
    consent: true,
    ticket: {
      status: "review",
      sent: false,
      scheduled: false,
      may_display: false,
      total: 99000,
      over_at: observed - 1,
      observed,
    },
    quote: {
      sku,
      stock: true,
      quantity: 1,
      currency: "KRW",
      unit: 95000,
      fee: 4000,
      total: 99000,
      at: t + 10,
      end: t + 20,
      until: sale,
    },
  };
}
function makeDocument() {
  class Element {
    constructor(localName) {
      this.localName = localName;
      this.parentNode = null;
      this.childNodes = [];
      this.ownerDocument = doc;
      this.textContent = "";
      this.hidden = false;
      this.isConnected = true;
      this.failAt = null;
      this.changes = [];
    }
    get firstChild() {
      return this.childNodes[0] ?? null;
    }
    get childElementCount() {
      return this.childNodes.length;
    }
    replaceChildren(...nodes) {
      if (this.failAt === "before") throw Error("did not mount");
      for (const child of this.childNodes) child.parentNode = null;
      this.childNodes = nodes;
      for (const child of nodes) child.parentNode = this;
      this.changes.push(nodes.map((n) => n.localName));
      if (this.failAt === "after") {
        this.failAt = null;
        throw Error("lost result");
      }
    }
  }
  class Paragraph extends Element {}
  const doc = {
    createElement: (name) =>
      name === "p" ? new Paragraph(name) : new Element(name),
    defaultView: { HTMLParagraphElement: Paragraph },
  };
  return doc;
}
function setup(api = mount) {
  const doc = makeDocument();
  const slot = doc.createElement("section");
  const ui = {
    doc,
    slot,
    now: 100300,
    timers: [],
    builds: [],
    build(card) {
      ui.builds.push({ ...card });
      const p = doc.createElement("p");
      p.textContent = card.sku + " " + card.total;
      return p;
    },
    open(overrides = {}) {
      return api.create({
        slot,
        clock: () => ui.now,
        build: ui.build,
        schedule: (fn, ms) => ui.timers.push({ fn, ms }),
        ...overrides,
      });
    },
    empty() {
      assert.equal(slot.childNodes.length, 1);
      assert.equal(slot.firstChild.localName, "span");
      assert.equal(slot.firstChild.hidden, true);
      assert.equal(slot.firstChild.textContent, "");
    },
  };
  assert.equal(api.bind(slot, watch), "bound");
  ui.empty();
  return ui;
}

test("one blank marker becomes a paragraph and survives a lost response", () => {
  const browser = {};
  for (const script of ["catch-surface.js", "catch-mount.js"])
    vm.runInNewContext(
      readFileSync(join(__dirname, "../docs", script), "utf8"),
      browser,
    );
  for (const api of [mount, browser.OfferMount]) {
    const ui = setup(api);
    const h = ui.open();
    assert.equal(h.present(packet()), "shown");
    assert.deepEqual(ui.builds, [{ sku: watch.sku, total: 99000 }]);
    assert.deepEqual(ui.slot.changes, [["span"], ["p"]]);
    assert.equal(ui.slot.firstChild.textContent, "SKU0000 99000");
    assert.equal(ui.slot.firstChild.hidden, false);
    assert.equal(h.present(packet()), "duplicate");
    assert.equal(h.close(), "closed");
    assert.equal(h.present(packet()), "closed");
    ui.empty();
    assert.equal(ui.open().present(packet()), "duplicate");
    assert.equal(ui.builds.length, 1);
    assert.equal(api.bind(ui.slot, watch), "hold");
  }
});

test("failures before replacement retain the same retryable observation", () => {
  const fail = () => {
    throw Error("sender interrupted");
  };
  for (const point of ["build", "schedule", "before"]) {
    const ui = setup();
    const marker = ui.slot.firstChild;
    const h = ui.open({ [point]: fail });
    if (point === "before") ui.slot.failAt = "before";
    assert.equal(h.present(packet()), "hold");
    assert.equal(ui.slot.firstChild, marker);
    h.close();
    ui.slot.failAt = null;
    const restart = ui.open();
    assert.equal(restart.present(packet()), "shown");
    assert.equal(restart.present(packet()), "duplicate");
    assert.deepEqual(ui.slot.changes, [["span"], ["p"]]);
    if (point === "before") {
      ui.now += 3500;
      ui.timers[0].fn();
      assert.equal(ui.slot.firstChild.localName, "p");
      ui.timers[1].fn();
      ui.empty();
    }
  }
});

test("an exception after the swap never authorizes a second insertion", () => {
  const ui = setup();
  ui.slot.failAt = "after";
  assert.equal(ui.open().present(packet()), "hold");
  ui.empty();
  assert.equal(ui.open().present(packet()), "duplicate");
  assert.deepEqual(ui.slot.changes, [["span"], ["p"], ["span"]]);
});

test("old timers cannot extend a retry, replace a new card or undo dismissal", () => {
  const ui = setup(),
    h = ui.open();
  assert.equal(h.present(packet()), "shown");
  ui.now += 500;
  assert.equal(h.present(packet()), "duplicate");
  assert.equal(ui.timers.length, 1);
  assert.equal(ui.timers[0].ms, 3500);
  assert.equal(h.dismiss(), "dismissed");
  ui.empty();
  assert.equal(h.present(packet()), "duplicate");
  ui.now = 101300;
  assert.equal(h.present(packet(101)), "shown");
  ui.now = 103800;
  ui.timers[0].fn();
  assert.equal(ui.slot.firstChild.localName, "p");
  ui.now = 104799;
  ui.timers[1].fn();
  assert.equal(ui.timers[2].ms, 1);
  ui.now++;
  ui.timers[2].fn();
  ui.empty();
});

test("withdrawal and expiry are terminal across replacement hosts", () => {
  for (const outcome of ["withdrawn", "expired"]) {
    const ui = setup(),
      h = ui.open();
    h.present(packet());
    if (outcome === "expired") ui.now = watch.stop * 1000;
    assert.equal(
      h.present({ ...packet(), consent: outcome !== "withdrawn" }),
      outcome,
    );
    ui.empty();
    h.close();
    assert.equal(ui.open().present(packet()), outcome);
  }
  const ui = setup(),
    h = ui.open();
  h.present(packet());
  assert.equal(h.withdraw(), "withdrawn");
  ui.empty();
  assert.equal(ui.open().present(packet()), "withdrawn");
});

test("a newer ineligible observation or failed build suppresses older requests", () => {
  for (const reason of ["cart", "empty", "late", "hold"]) {
    const ui = setup();
    ui.now = 101300;
    const r = packet(101);
    if (reason === "cart") r.quote.fee++;
    if (reason === "empty") r.ticket = null;
    if (reason === "late") r.firm = ui.now + 3630;
    const h = ui.open({
      build() {
        throw Error("failed");
      },
    });
    assert.equal(h.present(r), reason);
    h.close();
    assert.equal(ui.open().present(packet()), "duplicate");
    ui.empty();
    assert.equal(ui.open().present(packet(101)), "shown");
  }
});

test("invalid binding, stale clocks and elapsed deadlines do not become cards", () => {
  const ui = setup();
  for (const extra of [
    { stop: true },
    { cap: 0 },
    { sku: "" },
    { series: "!bad" },
    { secret: 1 },
  ])
    assert.equal(
      mount.bind(ui.doc.createElement("section"), { ...watch, ...extra }),
      "invalid",
    );
  const h = ui.open();
  assert.equal(h.present({ ...packet(), cap: 110000 }), "changed");
  assert.equal(h.present({ ...packet(), extra: true }), "invalid");
  assert.equal(h.present({ ...packet(), ticket: null }), "empty");
  ui.now--;
  assert.equal(ui.open().present(packet()), "hold");
  ui.now = 100300;
  const delayed = ui.open({
    build: (card) => {
      ui.now = 101370;
      return ui.build(card);
    },
  });
  assert.equal(delayed.present(packet()), "late");
  ui.empty();
  assert.equal(ui.open().present({ ...packet(), firm: 106000 }), "shown");
});

test("a missing or cloned marker, detached host or moved node cannot be rebound", () => {
  const ui = setup(),
    h = ui.open();
  ui.slot.isConnected = false;
  assert.equal(h.present(packet()), "hold");
  ui.slot.isConnected = true;
  const old = ui.slot.firstChild;
  ui.slot.replaceChildren();
  assert.equal(h.present(packet()), "hold");
  assert.equal(mount.bind(ui.slot, watch), "hold");
  ui.slot.replaceChildren(ui.doc.createElement("span"));
  assert.equal(ui.open().present(packet()), "hold");
  const other = ui.doc.createElement("section");
  other.replaceChildren(old);
  assert.equal(ui.open({ slot: other }).present(packet()), "hold");
  const restored = setup(),
    host = restored.open();
  const before = restored.slot.firstChild;
  host.present(packet());
  restored.slot.replaceChildren(before);
  assert.equal(host.present(packet()), "hold");
});

test("only a detached plain nonempty paragraph from the owning document is accepted", () => {
  const ui = setup();
  const child = ui.build({ sku: watch.sku, total: 99000 });
  child.replaceChildren(ui.doc.createElement("span"));
  const live = ui.build({ sku: watch.sku, total: 99000 });
  ui.doc.createElement("section").replaceChildren(live);
  for (const bad of [
    null,
    {},
    child,
    live,
    ui.doc.createElement("p"),
    ui.doc.createElement("span"),
    makeDocument().createElement("p"),
  ]) {
    const h = ui.open({ build: () => bad });
    assert.equal(h.present(packet()), "hold");
    h.close();
    ui.empty();
  }
  assert.equal(ui.open().present(packet()), "shown");
});
