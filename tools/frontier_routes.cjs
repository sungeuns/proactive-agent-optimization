"use strict";
// Offline accounting. Transport, authorization and authentication belong to the host.
// Input bundles are the output of a trusted publisher, not arbitrary network bytes.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createHash } = require("node:crypto");
const F = require("./frontier.js"),
  G = require("./frontier_groups.cjs");
const per1000 = [1, 10, 100, 1000];
const bytes = (x) => Buffer.byteLength(JSON.stringify(x));
const pin = (text) => createHash("sha256").update(text).digest("hex");

function unpack(notice) {
  if (!notice) return [];
  const r = F.read(notice.text, { ...notice.stamp, approved: true });
  if (!r.refresh) return r.rows;
  const view = notice.view;
  assert.deepEqual(view, { ...notice.stamp, rows: view.rows });
  F.validateRows(view.rows);
  return view.rows;
}

// The host vouches for the exact packet and a separately routed pin.
// A warm reader already holds the sorted catalog. Recreate only its own pin.
function fromCache(packet, route, ticket, registeredStep) {
  const [index, hash] = ticket;
  assert.equal(index, packet.index);
  const [, , , , groups, , registeredSteps, step, observedAt, validUntil, depth] = JSON.parse(
    packet.text,
  );
  assert.equal(groups, Math.ceil(route.catalog.length / route.width));
  const pins = Array(groups).fill(null);
  pins[index] = hash;
  return G.adapt(packet, {
    ...route,
    groups,
    registeredSteps,
    step,
    observedAt,
    validUntil,
    depth,
    pins,
    index,
    registeredStep,
    approved: true,
  });
}

function decode({ manifest: m, packets }) {
  const route = { scope: m.scope, width: m.width, catalog: m.catalog };
  const seen = new Set();
  const rows = m.registeredSteps.map(() => []);
  let publish = 0,
    full = 0,
    cached = 0,
    visits = 0;
  const manifest = bytes(m);
  for (const packet of packets) {
    const { index, text, body } = packet;
    assert(!seen.has(index));
    seen.add(index);
    const ticket = [index, m.pins[index]];
    const size = Buffer.byteLength(text) + Buffer.byteLength(body ?? "");
    const copies = m.registeredSteps.length * Math.min(m.width, m.catalog.length - index * m.width);
    visits += copies;
    publish += size;
    full += copies * (size + manifest);
    cached += copies * (size + bytes(ticket));
    for (const [j, registeredStep] of m.registeredSteps.entries()) {
      const all = G.adapt(packet, { ...m, index, registeredStep, approved: true });
      assert.deepEqual(fromCache(packet, route, ticket, registeredStep), all);
      rows[j].push(...unpack(all));
    }
  }
  assert.deepEqual(
    [...seen],
    m.pins.flatMap((v, i) => (v === null ? [] : [i])),
  );
  return { rows, full, cached, visits, publish: publish + (packets.length ? manifest : 0) };
}

// The same function is used at the seller and at a trusted relay.
// Re-encode the recovered rows in each registration's original front-1 format.
function split(rows, catalog, width, stamp) {
  const indexOf = new Map(catalog.map((id, i) => [id, Math.floor(i / width)]));
  const groups = new Map();
  for (const row of rows) {
    const index = indexOf.get(row[0]);
    assert.notEqual(index, undefined);
    if (!groups.has(index)) groups.set(index, []);
    groups.get(index).push(row);
  }
  const { scope, registeredStep, step, observedAt, validUntil, depth } = stamp;
  const parts = [];
  for (const [index, selected] of groups) {
    const encode = (payload) =>
      JSON.stringify([
        "front-1",
        Object.values(scope),
        registeredStep,
        step,
        observedAt,
        validUntil,
        depth,
        payload,
      ]);
    let text = encode(selected),
      view = null;
    if (Buffer.byteLength(text) > F.limit) {
      text = encode(null);
      view = { ...stamp, rows: selected };
    }
    const body = view ? JSON.stringify(view) : "";
    const ticket = [index, pin(view ? JSON.stringify([text, body]) : text)];
    const size = Buffer.byteLength(text) + Buffer.byteLength(body) + bytes(ticket);
    const copies = Math.min(width, catalog.length - index * width);
    assert.deepEqual(unpack({ text, view, stamp }), selected);
    parts.push({ text, view, ticket, size, copies });
  }
  return parts;
}

function init(catalog, scope, width, depth, joins) {
  const setup = { full: 0, cached: 0, split: 0 };
  for (const join of joins) {
    for (let start = 0; start < catalog.length; start += width) {
      const members = catalog.slice(start, start + width);
      const route = [Object.values(scope), width, start / width, join, depth];
      setup.full += bytes(route) * members.length;
      setup.cached += (bytes(route) + bytes(catalog)) * members.length;
      setup.split += (bytes(route) + bytes(members)) * members.length;
    }
  }
  return setup;
}

function measure(markets, order, depth, widths, joins) {
  const data = widths.map((width) => ({
    width,
    upload: 0,
    direct: 0,
    full: 0,
    cached: 0,
    split: 0,
    signals: 0,
    reads: 0,
    visits: 0,
    distinct: 0,
    splitVisits: 0,
    splitReads: 0,
    setup: { full: 0, cached: 0, split: 0 },
  }));
  let candidates = 0;
  for (const market of markets) {
    const scope = F.context(market.scope);
    const frames = market.history.map((frame) => ({
      ...frame,
      rows: frame.rows.slice().sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0)),
    }));
    const catalog = frames[0].rows.map((r) => r[0]);
    assert(joins.length > 0 && joins[0] === frames[0].step && joins.at(-1) < frames.at(-1).step);
    assert(joins.every((j, i) => Number.isSafeInteger(j) && (i === 0 || joins[i - 1] < j)));
    assert(
      widths.length && widths.every((w) => Number.isInteger(w) && w >= 1 && w <= catalog.length),
    );
    for (const r of data) {
      const one = init(catalog, scope, r.width, depth, joins);
      for (const k of Object.keys(one)) r.setup[k] += one[k];
      r.direct += bytes([Object.values(scope), catalog, r.width, depth]);
    }
    for (let pos = 1; pos < frames.length; pos++) {
      const { step, observedAt, validUntil } = frames[pos];
      const registeredSteps = joins.filter((j) => j < step),
        history = frames.slice(0, pos + 1);
      const reference = registeredSteps.map(
        (j) =>
          F.issue({ scope, depth, history: history.slice(j - frames[0].step), approved: true }).rows,
      );
      candidates += reference.flat().length;
      let relayed;
      for (const r of data) {
        const { width } = r;
        const unit = G.issue({ scope, depth, history, registeredSteps, width, approved: true });
        const got = decode(unit);
        assert.deepEqual(got.rows, reference);
        relayed = got.rows;
        assert.equal(
          got.publish,
          unit.cost.publisherBytes + (unit.packets.length ? unit.cost.manifestBytes : 0),
        );
        r.upload += got.publish;
        r.full += got.full;
        r.cached += got.cached;
        r.signals += unit.cost.signals;
        r.reads += unit.cost.fetches;
        r.visits += got.visits;
      }
      for (const r of data) {
        for (const [j, registeredStep] of registeredSteps.entries()) {
          const stamp = { scope, registeredStep, step, observedAt, validUntil, depth };
          const direct = split(reference[j], catalog, r.width, stamp);
          assert.deepEqual(split(relayed[j], catalog, r.width, stamp), direct);
          for (const packet of direct) {
            r.direct += packet.size;
            r.distinct++;
            r.splitReads += Number(!!packet.view);
            r.splitVisits += packet.copies;
            r.split += packet.size * packet.copies;
          }
        }
      }
    }
  }
  const bestUp = data.reduce((a, b) => (a.upload <= b.upload ? a : b));
  const totals = data.map((r) => {
    const cost = (send, k) => per1000.map((d) => 1000 * send + d * (r[k] + r.setup[k]));
    return {
      width: r.width,
      full: cost(r.upload, "full"),
      cached: cost(r.upload, "cached"),
      direct: cost(r.direct, "split"),
      relay: cost(bestUp.upload, "split"),
    };
  });
  return { order, depth, candidates, data, bestUploadWidth: bestUp.width, totals };
}
function estimate(csv, scope, depth = 1, starts) {
  const history = F.parse(csv);
  const size = history[0].rows.length;
  const widths = [5, 10, 20, 50, 100, 250].filter((x) => x < size).concat(size);
  const joins = starts ?? [history[0].step];
  const t = measure([{ scope, history }], "csv", depth, widths, joins);
  const best = (key, i) => t.totals.reduce((a, b) => (a[key][i] <= b[key][i] ? a : b));
  const choices = per1000.map((density, i) => {
    const options = ["full", "cached", "direct", "relay"].map((key) => {
      const r = best(key, i);
      return {
        method: key,
        send: key === "relay" ? t.bestUploadWidth : r.width,
        receive: r.width,
        bytes: r[key][i] / 1000,
      };
    });
    return { density, options };
  });
  return {
    size,
    steps: history.length,
    enrollments: joins.length,
    depth,
    candidates: t.candidates,
    choices,
  };
}
function example() {
  const lines = [F.header];
  const prices = [110000, 80000, 120000, 95000, 95000];
  for (const [step, price] of prices.entries()) {
    const begin = 1800000000000 + step * 1000;
    for (let id = 0; id < 50; id++) {
      const value = id % 5 === 0 ? price : 110000;
      lines.push(
        [step, begin, begin + 900, "P" + String(id).padStart(2, "0"), value, 2000, "in"].join(","),
      );
    }
  }
  return lines.join("\n");
}
function run(args) {
  const [cmd, path, store, edition, d, starts] = args;
  if (cmd === "demo" && args.length === 1)
    return estimate(
      example(),
      { store: "shop", edition: "winter", country: "KR", currency: "KRW" },
      2,
      [0, 2],
    );
  assert(cmd === "estimate" && [5, 6].includes(args.length) && ["1", "2"].includes(d));
  const stat = fs.lstatSync(path);
  assert(stat.isFile() && stat.size <= 4 * 1024 * 1024);
  const csv = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(
    fs.readFileSync(path),
  );
  if (starts !== undefined)
    assert(/^(?:0|[1-9][0-9]{0,14})(?:,(?:0|[1-9][0-9]{0,14})){0,62}$/.test(starts));
  return estimate(
    csv,
    { store, edition, country: "KR", currency: "KRW" },
    Number(d),
    starts?.split(",").map(Number),
  );
}
if (require.main === module) {
  try {
    const { choices, ...summary } = run(process.argv.slice(2));
    console.log("로컬 추정치 · 상품·등록일 1,000건당 기기 수와 예상 바이트 · 발송 없음");
    console.log(summary);
    console.table(choices.flatMap(({ density, options }) => options.map((o) => ({ density, ...o }))));
  } catch {
    console.error(
      "node tools/frontier_routes.cjs estimate prices.csv shop winter 2 0,2\nCSV, 매장과 발행판, 발행 범위(1/2), 첫 회차부터 마지막 직전까지 등록 가능한 회차 목록을 확인하세요.",
    );
    process.exitCode = 1;
  }
}
module.exports = { estimate, measure, per1000, fromCache, decode, split, unpack, example, run };
