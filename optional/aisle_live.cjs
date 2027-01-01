"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { lab } = require("./postage_live.cjs");
const { htmlPrice, palette } = require("./pricewindow_live.cjs");
const earlier = require("./since_live.cjs");
const { scope, awake, settle } = earlier;
const a = require("../tools/aisle.js");
const agent = require("../tools/aisle_agent.cjs");
const base = require("../tools/pricewindow_agent.cjs");
const hash = (s) => require("node:crypto").createHash("sha256").update(s).digest("hex");
const out = path.resolve(__dirname, "../results/aisle-live.json");
const pin = "7327bfeaf84ba397486504a3d09b1f781c9769a3d4573017d788be9b2a3bf077";
const repeatPin = "cc1aa0ebc15be23d30e835ef73a8decde26a9426158b38f1318c6950c8f45098";
const modes = ["html", "json", "all", "range", "ignored", "gzip", "broken", "recover"];
function register(_, first) {
  return earlier.register(_, first, modes, (mode) =>
    ["html", "json"].includes(mode) ? base.watch : agent.watch,
  );
}
function select(group, r) {
  const { step, observedAt, deadline: validUntil, now } = r;
  group.step = step;
  if (!step) return Array(120).fill(null);
  const available = r.rows.filter((x) => x.stock);
  const prices = available.map((x) => [x.id, x.price]);
  const page = available.map((x) => [x.id, htmlPrice(x.html)]);
  assert.deepEqual(page, prices);
  const spec = { scope, step, observedAt, validUntil, parts: 16 };
  const text = a.create({ ...spec, prices, approved: true });
  const archive = agent.pack(text),
    items = r.rows.map((x) => x.id);
  const asFull = (rows) => {
    const raw = JSON.stringify({
      v: 1,
      scope,
      step,
      observedAt,
      validUntil,
      from: step,
      kind: "full",
      prices: rows,
    });
    return base.read(raw, { scope, step, pin: hash(raw) });
  };
  const shared = { html: asFull(page), json: asFull(prices), all: agent.whole(spec, items, text) };
  return group.entries.map((x) => {
    x.task = null;
    if (!awake(x.when, step) || x.watch.anchor() === null) return null;
    const keys = [x.item];
    let packet = shared[x.mode];
    if (x.mode === "gzip") {
      const selected = new Map(agent.files(spec, keys, true).map((n) => [n, archive.get(n)]));
      assert.equal(selected.size, 1);
      packet = agent.unpack(spec, keys, true, selected);
    } else if (!packet) {
      const details = { ...spec, bytes: text.length };
      const [{ index }] = a.plan({ ...details, groupApproved: true, items: keys });
      const width = text.length / spec.parts,
        start = index * width;
      const sliced = text.slice(start, start + width);
      const complete = { status: 200, text, headers: { "content-length": String(text.length) } };
      const damaged = step === 2 && ["broken", "recover"].includes(x.mode);
      const part = {
        status: 206,
        text: sliced,
        headers: {
          "content-length": String(width),
          "content-range":
            "bytes " + (start + Number(damaged)) + "-" + (start + width - 1) + "/" + text.length,
        },
      };
      const parse = (reply) => agent.ranges(details, keys, true, [reply]);
      if (damaged) {
        assert.throws(() => parse(part));
        if (x.mode === "broken") return null;
        packet = parse(complete);
      } else packet = parse(x.mode === "ignored" ? complete : part);
    }
    const decision = x.watch.observe(packet, now);
    assert.ok(["check", "quiet"].includes(decision.state));
    x.task = decision.task;
    return x.task?.price ?? null;
  });
}
function audit(data) {
  return earlier.audit(data, { modes, register, select });
}
function read(repeat = false) {
  const file = repeat ? "aisle-repeat.json" : "aisle-live.json";
  const raw = fs.readFileSync(path.join(path.dirname(out), "measured", file));
  assert.equal(hash(raw), repeat ? repeatPin : pin);
  return JSON.parse(raw);
}
function report() {
  const main = audit(read()),
    repeat = audit(read(true));
  for (const key of ["summary", "bySchedule", "histories"]) assert.deepEqual(main[key], repeat[key]);
  const { diagnostics, version, timings } = repeat;
  return { pin, ...main, replication: { pin: repeatPin, diagnostics, version, timings } };
}
if (require.main === module) {
  const mode = process.argv[2];
  if (mode === "--lab") {
    lab({ register, select, settle, palette }).catch((e) => {
      console.error(e);
      process.stdin.destroy();
      process.exitCode = 1;
    });
  } else {
    const result = mode === "--pipe" ? audit(JSON.parse(fs.readFileSync(0))) : report();
    if (mode === "--record") fs.writeFileSync(out, JSON.stringify(result, null, 2) + "\n");
    if (!mode) assert.deepEqual(result, JSON.parse(fs.readFileSync(out)));
    console.table(result.summary);
  }
}
module.exports = { read, audit, report };
