"use strict";
// Run the shipped decision path against captured products, never network or notify.
const fs = require("node:fs"),
  vm = require("node:vm"),
  path = require("node:path");
const assert = require("node:assert/strict");
const root = path.join(__dirname, "..", "examples", "pin-extension");
const read = (file) => fs.readFileSync(path.join(root, file), "utf8");
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const site = input.base.board.origin;
const { createHash } = require("node:crypto");
const { gzipSync } = require("node:zlib"),
  compressedSizes = new Map();
function compressed(buf) {
  const key = buf.toString();
  if (!compressedSizes.has(key))
    compressedSizes.set(key, gzipSync(buf, { level: 6 }).length);
  return compressedSizes.get(key);
}
const LIMIT = 100000;
let now,
  catalog,
  pulse,
  list,
  stats,
  mode,
  seq = 0;
class Clock extends Date {
  static now() {
    return now;
  }
}
const listener = { addListener() {} };
const chrome = {
  runtime: {
    getManifest: () => ({ host_permissions: [site + "/*"] }),
    onMessage: listener,
    onStartup: listener,
    getURL: () => "",
  },
  alarms: { onAlarm: listener },
  notifications: { onClicked: listener },
};
const context = vm.createContext({
  URL,
  chrome,
  AbortSignal,
  AbortController,
  Date: Clock,
  TextDecoder,
  crypto: {
    randomUUID: () =>
      stats && Object.hasOwn(stats, "compressed")
        ? createHash("sha256")
            .update("replay-marker-" + now + "-" + stats.api)
            .digest("hex")
            .slice(0, 32)
        : (++seq).toString(16).padStart(32, "0"),
  },
  importScripts: (name) => assert.equal(name, "proof.js"),
  async fetch(url, options) {
    const u = new URL(url);
    assert.equal(u.origin, site);
    assert.equal(options.credentials, "omit");
    let buf;
    if (u.pathname === "/offerwatch-pulse.json") {
      assert(!u.search && pulse);
      buf = Buffer.from(JSON.stringify(pulse) + "\n");
      stats.pulses++;
      stats.bytes += buf.length;
    } else if (u.pathname === "/offerwatch-board.json") {
      assert(!u.search);
      // For HTML, the lab reader receives the very same table under a visible header.
      // Only the actual JSON file is implemented in the extension's network code.
      stats.static++;
      stats.bytes += list.bytes;
      buf = Buffer.from(JSON.stringify(list.body) + "\n");
    } else {
      stats.api++;
      assert.equal(u.pathname, "/wp-json/wc/store/v1/products");
      const ids = u.searchParams.get("include").split(",").map(Number);
      const check = u.searchParams.get("offerwatch_check");
      assert.match(check, /^[a-f0-9]{32}$/);
      const rows = ids.map((id) => {
        const p = structuredClone(catalog.get(id)),
          d = p.extensions["offerwatch-delivery"];
        if (d?.id) d.check = check;
        return p;
      });
      stats.productRows += rows.length;
      buf = Buffer.from(JSON.stringify(rows));
      stats.bytes += buf.length;
    }
    if (Object.hasOwn(stats, "compressed")) stats.compressed += compressed(buf);
    return {
      url,
      status: 200,
      redirected: false,
      body: [buf],
      headers: new Headers({
        "content-type": "application/json",
        date: new Date(now).toUTCString(),
      }),
    };
  },
});
vm.runInContext(read("proof.js"), context);
vm.runInContext(read("worker.js"), context);
const run = vm.runInContext("inspect", context);
const signal = new AbortController().signal;

async function wave(name, width, arm) {
  const phase = input[name];
  mode = arm;
  now = phase.at;
  catalog = new Map(phase.products.map((p) => [p.id, p]));
  list = { body: phase.board, bytes: phase.bytes };
  if (mode === "html" || mode === "hidden") {
    const page = phase[mode],
      block = page.match(/<pre>([^<]*)<\/pre>/);
    const [header, columns, ...rows] = block[1].trim().split("\n");
    assert.equal(columns, "번호\tSKU\t상품가\t배송비\t확인기한(Unix초)");
    const [, origin, t] = header.match(
      /^한국 비회원 1개, 쿠폰 없음 · 원 · (https:\/\/[^ ]+) · 확인 (\d+)$/,
    );
    const body = {
      format: "offerwatch-kr-1",
      origin,
      read: Number(t),
      rows: rows.map((line) => {
        const [id, sku, unit, fee, until] = line.split("\t");
        return [Number(id), sku, Number(unit), Number(fee), Number(until)];
      }),
    };
    assert.deepEqual(body, phase.board);
    list = { body, bytes: Buffer.byteLength(page) };
  }
  // A valid-looking but superseded board v. one just too old to use.
  if (mode === "late" || mode === "expired") {
    now = Math.floor(now / 1000) * 1000 + 500;
    const body = {
      ...input.base.board,
      read: Math.floor(now / 1000) - (mode === "late" ? 14 : 15),
    };
    list = { body, bytes: Buffer.byteLength(JSON.stringify(body)) + 1 };
  }
  stats = {
    api: 0,
    static: 0,
    bytes: 0,
    productRows: 0,
    screened: 0,
    hits: 0,
    groups: 0,
    missed: 0,
    false: 0,
    wrongAmount: 0,
    unknown: 0,
  };
  const original = input.base.products;
  // Equal exposure. Each of the 100 items belongs to exactly 'width' local plans.
  for (let i = 0; i < original.length; i++) {
    const rows = Array.from({ length: width }, (_, j) => {
      const p = original[(i + 17 * j) % 100],
        d = p.extensions["offerwatch-delivery"];
      assert(d.total > LIMIT);
      return {
        id: p.id,
        sku: p.sku,
        price: d.unit,
        total: d.total,
        url: p.permalink,
        ready: true,
        left: 1,
      };
    });
    const result = await run(
      {
        rows,
        plain: false,
        limit: LIMIT,
        delivered: true,
        board: mode !== "direct",
      },
      signal,
      false,
    );
    const actual = new Map(result.hits.map((h) => [h.sku, h.total]));
    assert.equal(actual.size, result.hits.length);
    stats.hits += actual.size;
    stats.groups += Number(!!actual.size);
    stats.screened += Number(!!result.screened);
    stats.unknown += result.unknown;
    for (const p of rows) {
      const total = phase.carts[p.id];
      const eligible = total !== null && total <= LIMIT;
      if (!actual.has(p.sku)) {
        if (eligible) stats.missed++;
        continue;
      }
      if (!eligible) stats.false++;
      else if (actual.get(p.sku) !== total) stats.wrongAmount++;
    }
  }
  return stats;
}
// Also used by the chronological pulse replay. All inputs stay local.
module.exports = {
  input,
  simulate: (frame, totals, plan, memo) => {
    ({ now, catalog, list, pulse } = frame);
    stats = totals;
    return run(plan, signal, false, memo);
  },
};
if (require.main === module)
  (async () => {
    const all = {};
    for (const name of Object.keys(input)) {
      all[name] = {};
      for (const width of [1, 5, 20]) {
        const rows = {};
        for (const arm of [
          "direct",
          "board",
          "html",
          "hidden",
          "late",
          "expired",
        ]) {
          rows[arm] = await wave(name, width, arm);
        }
        all[name][width] = rows;
      }
    }
    process.stdout.write(JSON.stringify(all));
  })().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
