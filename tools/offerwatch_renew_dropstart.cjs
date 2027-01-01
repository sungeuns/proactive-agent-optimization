"use strict";
// A single merchant, virtual OW-D guest basket, integer won. Local research only.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { DatabaseSync } = require("node:sqlite");
const modes = [
  "current",
  "basic",
  "dates",
  "sticker",
  "markup",
  "json",
  "firm",
];
const scope = "OW-D/1/guest/KRW";
function integer(x, min = 0, max = Number.MAX_SAFE_INTEGER - 100000000) {
  assert(Number.isSafeInteger(x) && min <= x && x <= max);
  return x;
}
function fields(o, names) {
  assert(o && typeof o === "object" && !Array.isArray(o));
  assert.deepEqual(
    Object.keys(o).sort(),
    names.split(" ").filter(Boolean).sort(),
  );
}
function verify(p) {
  fields(p, "scope version open close total stock fixed");
  assert.equal(p.scope, scope);
  integer(p.version, 1);
  integer(p.open, 1);
  integer(p.close, p.open + 1, p.open + 86400000);
  integer(p.total, 95000, 145000);
  integer(p.stock, 0, 1);
  assert.equal(typeof p.fixed, "boolean");
  return p;
}
function html(p) {
  verify(p);
  const iso = (t) => new Date(t).toISOString();
  return (
    '<article data-watch="' +
    scope +
    '" data-version="' +
    p.version +
    '">' +
    '<time datetime="' +
    iso(p.open) +
    '">시작</time>' +
    '<time datetime="' +
    iso(p.close) +
    '">종료</time>' +
    '<data value="' +
    p.total +
    '">' +
    p.total +
    "원</data>" +
    '<data value="' +
    p.stock +
    '">' +
    (p.stock ? "구매 가능" : "품절") +
    "</data>" +
    '<data value="' +
    Number(p.fixed) +
    '">' +
    (p.fixed ? "조건 유지" : "변경 가능") +
    "</data></article>"
  );
}
function parse(source) {
  assert(typeof source === "string" && source.length < 1024);
  const m = source.match(
    /^<article data-watch="([^"]+)" data-version="(\d+)"><time datetime="([^"]+)">시작<\/time><time datetime="([^"]+)">종료<\/time><data value="(\d+)">\d+원<\/data><data value="([01])">[^<]+<\/data><data value="([01])">[^<]+<\/data><\/article>$/,
  );
  assert(m);
  const p = verify({
    scope: m[1],
    version: Number(m[2]),
    open: Date.parse(m[3]),
    close: Date.parse(m[4]),
    total: Number(m[5]),
    stock: Number(m[6]),
    fixed: m[7] === "1",
  });
  assert.equal(source, html(p));
  return p;
}
function packet(plan, fixed) {
  const { open, close, version, price, stock, fee } = plan;
  const p = verify({
    scope,
    version,
    open,
    close,
    total: price + fee,
    stock,
    fixed,
  });
  return {
    current: plan.html,
    basic: JSON.stringify({ price: 120000 }),
    dates: { open, close },
    sticker: { open, close, price },
    markup: html(p),
    json: JSON.stringify(p),
  };
}
function receive(source) {
  fields(source, "current basic dates sticker markup json");
  const match = source.current.match(/<bdi>[^]*?([0-9,]+)<\/bdi>/);
  assert(match);
  const current = Number(match[1].replaceAll(",", ""));
  assert.equal(current, 120000);
  const basic = JSON.parse(source.basic);
  fields(basic, "price");
  assert.equal(basic.price, current);
  const markup = parse(source.markup);
  const json = verify(JSON.parse(source.json));
  assert.deepEqual(markup, json);
  const dates = source.dates;
  assert.deepEqual(dates, { open: json.open, close: json.close });
  const { price } = source.sticker;
  assert.deepEqual(source.sticker, {
    ...dates,
    price: integer(price, 95000, 120000),
  });
  assert(price <= json.total);
  return {
    current: { price: current },
    basic,
    dates,
    sticker: source.sticker,
    markup,
    json,
    firm: json,
  };
}
function candidate(mode, terms, cap, now) {
  assert(modes.includes(mode));
  if (["current", "basic", "dates"].includes(mode)) return null;
  if (now < terms.open + 20 || now >= terms.close) return null;
  if (mode === "firm" && !terms.fixed) return null;
  const total = mode === "sticker" ? terms.price : terms.total;
  if (mode !== "sticker" && !terms.stock) return null;
  return total <= cap ? total : null;
}
function initial(o, now) {
  fields(o, "cap");
  return {
    cap: integer(o.cap, 1, 119999),
    since: now,
    seen: now,
    terms: null,
    revision: 0,
    first: {},
  };
}
function step(w, op, data, now) {
  if (op === "retire") {
    fields(data, "");
    for (const k of Object.keys(w)) delete w[k];
  }
  if (!w.cap) return { status: "retired" };
  if (now < w.seen) {
    w.blocked = true;
    return { status: "hold" };
  }
  w.seen = now;
  if (op === "plan") {
    const facts = receive(data);
    const p = facts.json;
    if (p.version < w.revision) return { status: "old" };
    if (p.version === w.revision) {
      if (!w.terms || !require("node:util").isDeepStrictEqual(w.terms, facts))
        w.blocked = true;
      return { status: w.blocked ? "hold" : "duplicate" };
    }
    if (
      w.terms &&
      (p.open !== w.terms.json.open || p.close !== w.terms.json.close)
    ) {
      assert(now >= w.terms.json.close && p.open >= w.terms.json.close);
      w.first = {};
    }
    assert(w.since < p.open && now < p.open);
    w.revision = p.version;
    w.terms = facts;
    w.confirmed = false;
    w.blocked = false;
    return { status: "armed", wake: p.open + 20 };
  }
  if (op === "withdraw") {
    fields(data, "");
    w.blocked = true;
    return { status: "hold" };
  }
  if (w.blocked || !w.terms) return { status: "hold" };
  if (op === "timer") {
    fields(data, "");
    return { status: "armed", wake: w.terms.json.open + 20 };
  }
  if (op === "alarm") fields(data, "");
  else {
    assert.equal(op, "cart");
    fields(data, "amount end at status version");
    if (
      integer(data.version, 1) < w.revision ||
      integer(data.at, 1) < w.since ||
      integer(data.end, data.at) > now ||
      now - data.end >= 250
    )
      return { status: "hold" };
    if (data.status === 400) assert.equal(data.amount, null);
    else {
      assert.equal(data.status, 201);
      integer(data.amount, 95000, 145000);
    }
    if (data.version > w.revision || data.at >= w.terms.json.open)
      w.confirmed = true;
  }
  const added = {};
  for (const mode of modes) {
    if (Object.hasOwn(w.first, mode)) continue;
    let amount = null;
    if (op === "alarm" && !w.confirmed)
      amount = candidate(mode, w.terms[mode], w.cap, now);
    if (op === "cart" && data.amount !== null && data.amount <= w.cap) {
      const p = w.terms[mode];
      if (!p.close || (data.at >= p.open && now < p.close))
        amount = data.amount;
    }
    if (amount !== null)
      w.first[mode] = added[mode] = { amount, at: now, source: op };
  }
  return { status: "evaluated", added };
}
function act(file, op, data = {}, clock = Date.now) {
  const name = path.resolve(file);
  assert.equal(fs.realpathSync(path.dirname(name)), path.dirname(name));
  if (op === "enroll") {
    initial(data, 1);
    fs.closeSync(fs.openSync(name, "wx", 0o600));
  }
  const info = fs.lstatSync(name);
  assert(info.isFile() && info.nlink === 1 && (info.mode & 0o077) === 0);
  const db = new DatabaseSync(name, { timeout: 4000, allowExtension: false });
  try {
    db.exec(
      "PRAGMA trusted_schema=OFF; PRAGMA secure_delete=ON; PRAGMA synchronous=FULL;",
    );
    assert.equal(
      db.prepare("PRAGMA journal_mode").get().journal_mode,
      "delete",
    );
    db.exec("BEGIN IMMEDIATE");
    const now = integer(clock(), 1);
    let answer;
    if (op === "enroll") {
      db.exec(
        "CREATE TABLE start(id INTEGER PRIMARY KEY CHECK(id=1),data TEXT NOT NULL)",
      );
      db.prepare("INSERT INTO start VALUES(1,?)").run(
        JSON.stringify(initial(data, now)),
      );
      answer = { status: "watching" };
    } else {
      const w = JSON.parse(
        db.prepare("SELECT data FROM start WHERE id=1").get().data,
      );
      answer = step(w, op, data, now);
      db.prepare("UPDATE start SET data=? WHERE id=1").run(JSON.stringify(w));
    }
    db.exec("COMMIT");
    return answer;
  } finally {
    db.close();
  }
}
module.exports = {
  act,
  verify,
  html,
  parse,
  packet,
  receive,
  candidate,
  modes,
  scope,
};
