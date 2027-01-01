"use strict";

// Offline inspection of fixed RGB Chromium frame captures and per-cart receipts.
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { inflateSync } = require("node:zlib");
const live = require("./windowcap_live.cjs");
const { start } = require("../tools/twin_agent.cjs");
const { arms, cases, orders, skus, epoch } = live;
const digest = "3c34aa28af54566db82a5879d319e2d9a79cac95cbf5ea741adb36c990f85a4c";
const secondDigest = "3580bd28f1c0f43cca7e0bb2c6a71d9750f6c1e32c4cd35463e37fef0628f146";
const secondPath = path.join(__dirname, "../results/windowcap-guard.json");
const reportPath = path.join(__dirname, "../results/windowcap-display.json");
const hash = (b) => createHash("sha256").update(b).digest("hex");
const [cw, ch] = live.dimensions;
const size = orders.length * arms.length;
const width = cw * arms.length,
  height = ch * orders.length;
const stride = width * 3;
function paeth(a, b, c) {
  const da = Math.abs(b - c),
    db = Math.abs(a - c),
    dc = Math.abs(a + b - 2 * c);
  return da <= db && da <= dc ? a : db <= dc ? b : c;
}
function cellBytes(base64) {
  const raw = Buffer.from(base64, "base64");
  assert.equal(raw.subarray(0, 8).toString("hex"), "89504e470d0a1a0a");
  assert.equal(raw.readUInt32BE(16), width);
  assert.equal(raw.readUInt32BE(20), height);
  assert.equal(raw.subarray(24, 29).toString("hex"), "0802000000");
  const chunks = [];
  for (let pos = 8; pos < raw.length;) {
    const len = raw.readUInt32BE(pos),
      type = raw.toString("ascii", pos + 4, pos + 8);
    assert.ok(pos + 12 + len <= raw.length);
    if (type === "IDAT") chunks.push(raw.subarray(pos + 8, pos + 8 + len));
    pos += 12 + len;
  }
  const expected = (stride + 1) * height;
  const rows = inflateSync(Buffer.concat(chunks), { maxOutputLength: expected });
  assert.equal(rows.length, expected);
  const rgb = Buffer.alloc(stride * height);
  let index = 0,
    k = 0;
  for (let y = 0; y < height; y++) {
    const type = rows[index++];
    assert.ok(type <= 4);
    for (let x = 0; x < stride; x++) {
      const a = x >= 3 ? rgb[k - 3] : 0,
        b = y ? rgb[k - stride] : 0,
        c = x >= 3 && y ? rgb[k - stride - 3] : 0;
      const prediction =
        type === 0
          ? 0
          : type === 1
            ? a
            : type === 2
              ? b
              : type === 3
                ? Math.floor((a + b) / 2)
                : paeth(a, b, c);
      rgb[k++] = prediction + rows[index++];
    }
  }
  return Array.from({ length: size }, (_, i) => {
    const x = (i % arms.length) * cw,
      y = Math.floor(i / arms.length) * ch;
    const cell = [];
    for (let j = 0; j < ch; j++) {
      const offset = (y + j) * stride + x * 3;
      cell.push(rgb.subarray(offset, offset + cw * 3));
    }
    return Buffer.concat(cell);
  });
}
function pixels(base64) {
  return cellBytes(base64).map(hash);
}
function classifier(calibration, version = 1) {
  const palette = live.palette(version);
  const map = new Map();
  pixels(calibration).forEach((v, i) => {
    const expected = palette[i % palette.length];
    if (map.has(v)) assert.equal(map.get(v), expected);
    map.set(v, expected);
  });
  assert.equal(map.size, palette.length);
  const cache = new Map();
  return (shot) => {
    const key = hash(shot.png);
    if (!cache.has(key))
      cache.set(
        key,
        pixels(shot.png).map((x) => {
          assert.ok(map.has(x), "unrecognized cell pixels");
          return map.get(x);
        }),
      );
    return cache.get(key);
  };
}
const integer = (t) => Number.isSafeInteger(t) && t >= 0;
function exchange(req, lo, hi, body) {
  assert.ok(integer(req.start) && integer(req.at) && integer(req.received));
  assert.ok(lo <= req.start && req.start <= req.at && req.at <= req.received && req.received <= hi);
  assert.equal(req.body, body);
  return Buffer.byteLength(body);
}
function inspect(data) {
  assert.ok(data.version === 1 || data.version === 2);
  assert.deepEqual(Object.keys(data.scenes), live.names(data.version));
  const decode = classifier(data.calibration, data.version);
  const summary = {
    sha256: data.version === 1 ? digest : secondDigest,
    browser: data.browser,
    orders: orders.length,
    scenes: {},
  };
  const blank = Array(size).fill("");
  const sessions = blank.map((_, i) => i);
  for (const [scene, log] of Object.entries(data.scenes)) {
    const states = blank.map(() => null);
    const seen = blank.map(() => new Set());
    const stats = Object.fromEntries(
      arms.map((arm) => [
        arm,
        {
          eligible: orders.length * (scene === "cart" ? 2 : 4),
          received: 0,
          bySku: [0, 0, 0, 0],
          carts: 0,
          rejected: 0,
          offerBytes: 0,
          cartBytes: 0,
        },
      ]),
    );
    assert.equal(log.ticks.length, 4);
    let latest = 0,
      minimumGap = Infinity,
      minimumSlack = Infinity;
    for (const [slot, t] of log.ticks.entries()) {
      const lo = slot * 2000,
        hi = lo + 2000;
      assert.ok(t.offers.length === arms.length && t.requests.length === size);
      let cursor = lo;
      for (const f of [t.early, t.late, t.clear]) {
        assert.ok(
          integer(f.start) &&
            integer(f.finish) &&
            cursor <= f.start &&
            f.start <= f.finish &&
            f.finish < hi,
        );
        cursor = f.finish;
      }
      minimumGap = Math.min(minimumGap, t.late.start - t.early.finish);
      assert.ok(minimumGap >= 500);
      latest = Math.max(latest, t.clear.finish - lo);
      const first = decode(t.early),
        second = decode(t.late);
      assert.deepEqual(second, first);
      assert.deepEqual(decode(t.clear), blank);
      const feeds = arms.map((arm, i) => {
        const req = t.offers[i];
        stats[arm].offerBytes += exchange(req, lo, t.early.start, live.catalog(scene, req.at, arm));
        return live.snapshot(
          live.records(scene, req.at).map((r) => r.slice(0, arm.endsWith("_end") ? 5 : 4)),
          slot,
        );
      });
      const ready = Math.max(...t.offers.map((o) => o.received));
      for (const i of sessions) {
        const col = i % arms.length,
          arm = arms[col],
          row = stats[arm];
        const session = start(live.options(i, data.version), states[i] ?? undefined);
        const [task] = session.plan(feeds[col]);
        const req = t.requests[i];
        if (!task) {
          assert.equal(req, null);
          assert.equal(first[i], "");
        } else {
          const idx = task.before - 1,
            id = skus[idx],
            quote = live.cart(scene, id, req.at);
          assert.equal(task.after, task.before);
          row.carts++;
          row.cartBytes += exchange(req, ready, t.early.start, JSON.stringify(quote));
          const end = cases[scene].actual[idx] * 1000;
          const eligible = !(scene === "cart" && (id === "A" || id === "C"));
          const expected = eligible && req.at < end;
          if (expected) {
            const lower = scene === "lowerTotal" && id === "D";
            assert.ok(
              quote.available &&
                quote.total === (lower ? 99999 : 100000) &&
                quote.shipping === (lower ? 2499 : 2500),
            );
            assert.ok(t.late.finish < end && t.late.finish < (task.checkBefore - epoch) * 1000);
            assert.equal(first[i], id + (lower ? "   99,999 KRW" : "   100,000 KRW"));
            if (live.guarded(data.version, i)) session.observeEnd(task, quote.end);
            assert.ok(!seen[i].has(id), "duplicate display");
            seen[i].add(id);
            session.remove(task.before);
            row.received++;
            row.bySku[idx]++;
            minimumSlack = Math.min(minimumSlack, end - t.late.finish);
          } else {
            assert.equal(first[i], "");
            row.rejected++;
          }
        }
        states[i] = session.checkpoint();
      }
    }
    assert.ok(
      integer(log.closed.start) &&
        integer(log.closed.finish) &&
        log.closed.start >= 8000 &&
        log.closed.start <= log.closed.finish,
    );
    assert.deepEqual(decode(log.closed), blank);
    summary.scenes[scene] = { minimumGap, minimumSlack, latestClear: latest, stats };
  }
  return summary;
}
function verify(source, target, checksum) {
  const raw = fs.readFileSync(source);
  assert.equal(hash(raw), checksum);
  const summary = inspect(JSON.parse(raw));
  if (process.argv[2] === "--record")
    fs.writeFileSync(target, JSON.stringify(summary, null, 2) + "\n");
  else assert.deepEqual(summary, JSON.parse(fs.readFileSync(target)));
  for (const [scene, t] of Object.entries(summary.scenes)) {
    console.log(
      scene,
      t.minimumGap,
      t.minimumSlack,
      arms.map((arm) => t.stats[arm].received + "/" + t.stats[arm].eligible).join(" "),
    );
  }
}
if (require.main === module) {
  verify(live.file, reportPath, digest);
  verify(live.followup, secondPath, secondDigest);
}
module.exports = { inspect, pixels, classifier, cellBytes };
