"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { lab } = require("./postage_live.cjs");
const { palette } = require("./pricewindow_live.cjs");
const { scope, register: enroll, settle: show } = require("./since_live.cjs");
const { watch } = require("../tools/aisle_agent.cjs");
const W = require("../tools/when.js"),
  M = require("../tools/mend.js");
const { open } = require("../tools/mend_agent.cjs");
const earlier = require("./when_live.cjs");
const modes = [
  "even",
  "initial",
  "earlyHtml",
  "earlyJson",
  "inside",
  "reset",
  "after5",
  "earlyReset",
];
const created = 1800000000,
  stamp = (step) => created + 60 * step;
const slots = Array.from({ length: 10 }, (_, i) => stamp(i + 1));
function register(_, first, legacy = false) {
  const group = enroll(_, first, legacy ? [...modes.slice(0, -1), "after8"] : modes, () => watch);
  const items = first.rows.map((x) => x.id);
  const windows = items.map((id, i) => [id, ...earlier.announced[i].map(stamp)]);
  const base = W.publish({ scope, created, windows, approved: true });
  group.plans = {};
  group.sessions = new Map();
  group.changed = items[0] === "B0";
  for (const x of group.entries) {
    x.when = { all: 1, late: 2, lost: 4 }[x.when];
    const key = x.mode + x.when;
    if (!group.sessions.has(key)) {
      const grant = {
        scope,
        created,
        registeredAt: created - 1,
        until: stamp(11),
        items,
        slots,
        budget: x.when,
        reserve: 15,
        slack: 1,
        localId: key,
        strategy: "announced",
        approved: true,
        replacements: 1,
      };
      const even = x.mode === "even";
      const agent = even ? null : open(base, grant);
      const log = (group.plans[key] = { reads: [], updates: 0, extra: 0, bytes: 0 });
      group.sessions.set(key, {
        legacy,
        base,
        grant,
        agent,
        log,
        mode: x.mode,
        even: even ? W.plan({ slots, budget: x.when, windows: [] }).times : [],
      });
    }
    x.session = group.sessions.get(key);
    x.times = x.session.log.reads;
  }
  return group;
}
// The published correction has no values for price, stock or shipping.
function correction(session, at) {
  const { legacy, base, mode, grant, agent, log } = session;
  if (!agent || log.bytes) return;
  const closed = agent.status().stopped || log.reads.length >= grant.budget;
  if (legacy && closed) return;
  let windows = ["reset", "earlyReset"].includes(mode)
    ? []
    : [
        ["B0", 3, 5],
        ["B1", 2, 6],
        ["B3", 5, 9],
        ["B4", 6, 9],
      ].map(([id, a, b]) => [id, stamp(a), stamp(b)]);
  const params = { base, scope, created: created + 50, approved: true, confirmWithdrawal: true };
  const canonical = M.publish({ ...params, windows });
  const { withdrawn, ...payload } = JSON.parse(canonical);
  let body = legacy ? JSON.stringify(payload) : canonical;
  let publication = canonical;
  if (mode === "earlyHtml") {
    const { v, scope: s, series, created: t } = JSON.parse(canonical);
    body =
      '<section data-v="' +
      v +
      '" data-scope="' +
      Object.values(s).join("/") +
      '" data-series="' +
      series +
      '" data-created="' +
      t +
      '"' +
      (legacy ? "" : ' data-withdrawn="' + withdrawn.join(",") + '"') +
      ">" +
      windows.map((row) => "<p>" + row.join(" ") + "</p>").join("") +
      "</section>";
    const [, format, where, initial, when] = body.match(
      /^<section data-v="([^"]+)" data-scope="([^"]+)" data-series="(\d+)" data-created="(\d+)"/,
    );
    const [store, country, currency, edition] = where.split("/");
    windows = Array.from(body.matchAll(/<p>(B[0-4]) (\d+) (\d+)<\/p>/g), ([, id, a, b]) => [
      id,
      +a,
      +b,
    ]);
    const decoded = JSON.stringify({
      v: format,
      scope: { store, country, currency, edition },
      series: +initial,
      created: +when,
      windows,
      ...(legacy ? {} : { withdrawn: body.match(/data-withdrawn="([^"]+)"/)[1].split(",") }),
    });
    assert.equal(decoded, legacy ? JSON.stringify(payload) : canonical);
    if (!legacy) publication = decoded;
  }
  log.bytes = Buffer.byteLength(body);
  log.extra = Number(!["inside", "reset"].includes(mode));
  if (closed) return;
  log.result = agent.replace(publication, at);
  log.updates++;
}
function select(group, r) {
  const { step } = r;
  for (const s of group.sessions.values()) {
    if (step === 6 && s.agent)
      s.agent = open(s.base, s.grant, JSON.parse(JSON.stringify(s.agent.checkpoint())));
    if (group.changed && step === 1 && s.mode.startsWith("early")) correction(s, stamp(1) - 1);
    const read = s.agent
      ? s.agent.advance(stamp(step)).state === "read"
      : s.even.includes(stamp(step));
    if (read) s.log.reads.push(step);
    assert.ok(s.log.reads.length <= s.grant.budget);
    s.read = read;
  }
  return earlier.select(group, r);
}
function settle(group, r) {
  const frame = show(group, r);
  for (const [i, x] of group.entries.entries()) if (frame[i]) x.session.agent?.remove([x.item]);
  if (group.changed)
    for (const s of group.sessions.values()) {
      if ((["inside", "reset"].includes(s.mode) && s.read) || s.mode === "after" + group.step)
        correction(s, stamp(group.step) + 2);
    }
  return frame;
}
const trial = { register, select, settle };
const audit = (data, legacy = false) =>
  earlier.audit(
    data,
    legacy ? { ...trial, register: (_, first) => register(_, first, true) } : trial,
  );
const out = path.resolve(__dirname, "../results/mend-live.json");
const legacyPins = [
  "904f926a448ccffee3f45568826593615ba167c6500aeb4f85fb8def0280e683",
  "6cc6ceb54e43de819db4c5a60507fc73245bae8b7d1a3fad79d544ab92b9dd8b",
];
const pins = [
  "41d23466bb2b1dd7300cbea3597b0c02bd97c79159d9fcbf8e2680ae982db736",
  "7dd506be9a228f0c16ec784c40ece405d9ad21817706bc1867c7a73800091a2a",
];
function load(i, legacy = false) {
  const raw = fs.readFileSync(
    path.join(
      path.dirname(out),
      "measured",
      legacy
        ? i
          ? "mend-repeat.json"
          : "mend-live.json"
        : i
          ? "mend-full-repeat.json"
          : "mend-full.json",
    ),
  );
  assert.equal(
    require("node:crypto").createHash("sha256").update(raw).digest("hex"),
    (legacy ? legacyPins : pins)[i],
  );
  return JSON.parse(raw);
}
function report() {
  const first = audit(load(0)),
    second = audit(load(1));
  for (const key of ["summary", "schedules", "histories", "bounds"])
    assert.deepEqual(first[key], second[key]);
  const prior = audit(load(0, true), true),
    again = audit(load(1, true), true);
  for (const key of ["summary", "schedules", "histories", "bounds"])
    assert.deepEqual(prior[key], again[key]);
  for (const key of ["summary", "histories"])
    for (const [id, value] of Object.entries(prior[key]))
      if (!id.includes("after8")) assert.deepEqual(value, first[key][id]);
  const { version, diagnostics, timings } = second;
  return {
    pins,
    ...first,
    repeat: { version, diagnostics, timings },
    prior: {
      pins: legacyPins,
      summary: prior.summary,
      schedules: prior.schedules,
      timings: prior.timings,
      repeat: again.timings,
    },
  };
}
if (require.main === module) {
  const mode = process.argv[2];
  if (mode === "--lab")
    lab({ ...trial, palette }).catch((e) => {
      console.error(e);
      process.stdin.destroy();
      process.exitCode = 1;
    });
  else {
    const result = mode === "--pipe" ? audit(JSON.parse(fs.readFileSync(0))) : report();
    if (mode === "--record") fs.writeFileSync(out, JSON.stringify(result, null, 2) + "\n");
    if (!mode) assert.deepEqual(result, JSON.parse(fs.readFileSync(out)));
    console.table(result.summary);
  }
}
module.exports = { report, audit, load };
