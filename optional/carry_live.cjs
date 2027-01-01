"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { lab } = require("./postage_live.cjs");
const { palette, htmlPrice } = require("./pricewindow_live.cjs");
const { scope, register: enroll, settle } = require("./since_live.cjs");
const { watch } = require("../tools/aisle_agent.cjs");
const A = require("../tools/aisle.js"),
  C = require("../tools/carry.js");
const { subscribe } = require("../tools/carry_agent.cjs");
const earlier = require("./when_live.cjs");
const modes = [
  "dailyHtml",
  "dailyJson",
  "ping2",
  "pingAll",
  "drops",
  "groupHtml",
  "groupJson",
  "repeat",
];
const variants = ["dailyJson", "drops", "groupJson", "below", "recent", "retry", "once", "twice"];
const rates = [
  "dailyJson",
  "dailyFour",
  "below",
  "echoBelow",
  "feesGroup",
  "feesBelow",
  "feesLower",
  "feesEcho",
];
function register(_, first, refined = false, fees = false) {
  const g = enroll(_, first, fees ? rates : refined ? variants : modes, () => watch);
  g.plans = {};
  g.sessions = new Map();
  for (const x of g.entries) {
    x.when = { all: "Now", late: "Delay", lost: "Loss" }[x.when];
    const key = x.mode + x.when;
    if (!g.sessions.has(key)) {
      const log = (g.plans[key] = {
        sent: [],
        arrival: [],
        reads: [],
        used: [],
        bytes: 0,
        readBytes: 0,
      });
      const { scope, registeredStep, registeredAt, until, reserve, maxAge } = x.config;
      const grant = {
        matchingOnly: refined,
        scope,
        registeredStep,
        registeredAt,
        until,
        reserve,
        maxAge,
        localId: key,
        approved: true,
        parts: 1,
        index: 0,
        maxMessages: 10,
        maxReads: x.mode === "pingAll" ? 10 : 2,
        items: first.rows.map(({ id, price }) => ({
          item: id,
          price,
          ceiling: "100000",
          approved: true,
        })),
      };
      g.sessions.set(key, { grant, log, agent: subscribe(grant), mode: x.mode, when: x.when });
    }
    x.session = g.sessions.get(key);
    x.times = x.session.log.used;
  }
  return g;
}
function html(text, rows) {
  const [v, kind, header] = JSON.parse(text);
  const prices = rows.filter((r) => r.stock).map((x) => [x.id, htmlPrice(x.html)]);
  const body =
    "<section data-spec='" +
    JSON.stringify([v, kind, header.slice(0, 10)]) +
    "'>" +
    prices.map(([id, p]) => "<p>" + id + " " + p + "</p>").join("") +
    "</section>";
  const [version, method, stamp] = JSON.parse(body.match(/data-spec='([^']+)'/)[1]);
  const contents = Array.from(body.matchAll(/<p>([AB][0-4]) (\d+)<\/p>/g), ([, id, p]) => [id, p]);
  const decoded = JSON.stringify([version, method, [...stamp, contents]]);
  assert.equal(decoded, text);
  return { text: decoded, bytes: Buffer.byteLength(body) };
}
function select(g, r) {
  const { step, now, observedAt, deadline: validUntil } = r;
  g.step = step;
  const oldFee = g.fee;
  g.fee = r.terms.fee;
  const prices = r.rows.filter((x) => x.stock).map((x) => [x.id, x.price]);
  const fixed = A.create({ scope, step, observedAt, validUntil, parts: 1, prices, approved: true });
  g.files.push(fixed);
  const daily = JSON.stringify(["carry-1", "group", JSON.parse(fixed)]);
  const cache = new Map();
  for (const s of g.sessions.values()) {
    const { mode, when, log } = s;
    s.tasks = [];
    if (!step || step > 10) continue;
    if (step === 6) s.agent = subscribe(s.grant, JSON.parse(JSON.stringify(s.agent.checkpoint())));
    const periodic = mode.startsWith("daily");
    if (mode === "dailyFour" && ![2, 4, 6, 8].includes(step)) continue;
    const termsChanged =
      mode.startsWith("fees") && (mode === "feesLower" ? g.fee < oldFee : oldFee !== g.fee);
    const kind = mode.startsWith("ping")
      ? "refresh"
      : ({
          feesBelow: "below",
          feesEcho: "below",
          feesLower: "below",
          echoBelow: "below",
          drops: "drops",
          recent: "recent",
          retry: "recent",
          below: "below",
          once: "once",
          twice: "once",
        }[mode] ?? "group");
    if (!cache.has(mode)) {
      const text = periodic
        ? daily
        : C.issue(g.files, {
            kind,
            approved: true,
            termsChanged,
            repeat: ["repeat", "retry", "twice", "feesEcho", "echoBelow"].includes(mode),
          }).packets[0]?.text;
      cache.set(
        mode,
        text
          ? mode.endsWith("Html")
            ? html(text, r.rows)
            : { text, bytes: Buffer.byteLength(text) }
          : null,
      );
    }
    const packet = cache.get(mode);
    if (periodic) {
      log.reads.push(step);
      log.readBytes += packet.bytes;
    } else if (packet) {
      log.sent.push(step);
      log.bytes += packet.bytes;
    }
    let incoming = packet;
    if (!periodic && when === "Delay") {
      incoming = s.previous;
      s.previous = packet;
    }
    if (!periodic && when === "Loss" && log.sent.length === 1) incoming = null;
    if (!incoming) continue;
    if (!periodic) log.arrival.push(step);
    let result = s.agent.receive(incoming.text, now);
    if (result.state === "refresh") {
      log.reads.push(step);
      log.readBytes += Buffer.byteLength(fixed);
      result = s.agent.refresh(result.request, fixed, now);
    }
    assert.ok(["closed", "old", "limit"].includes(s.agent.receive(incoming.text, now).state));
    if (result.tasks) {
      s.tasks = result.tasks;
      log.used.push(step);
    }
  }
  return g.entries.map((x) => {
    x.watch = x.session.agent;
    x.task = x.session.tasks.find((t) => t.item === x.item);
    return x.task?.price ?? null;
  });
}
const trial = { register, select, settle };
const shipping = { ...trial, register: (_, first) => register(_, first, true, true) };
const revised = { ...trial, register: (_, first) => register(_, first, true) };
const audit = (data) => earlier.audit(data, trial);
const out = path.resolve(__dirname, "../results/carry-live.json");
const pins = [
  "072bc714da2ff5adbf8dfe11685570ee89a2b8e78b6b05db6a566ebaa699fc50",
  "22faaa06b5758ebc5a6e9b12a4e595418744d62b1e39739db2deb3af9e68e323",
];
function load(i) {
  const raw = fs.readFileSync(
    path.join(path.dirname(out), "measured", i ? "carry-repeat.json" : "carry-live.json"),
  );
  assert.equal(require("node:crypto").createHash("sha256").update(raw).digest("hex"), pins[i]);
  return JSON.parse(raw);
}
function report() {
  const first = audit(load(0)),
    second = audit(load(1));
  for (const key of ["summary", "histories", "bounds"]) assert.deepEqual(first[key], second[key]);
  for (const scene of ["A", "B"])
    for (const [key, log] of Object.entries(first.schedules[scene])) {
      const strip = ({ bytes, readBytes, ...rest }) => rest;
      assert.deepEqual(strip(log), strip(second.schedules[scene][key]));
    }
  const { version, diagnostics, timings, schedules } = second;
  return { pins, ...first, repeat: { version, diagnostics, timings, schedules } };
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
module.exports = { report, audit, load, trial, revised, shipping };
