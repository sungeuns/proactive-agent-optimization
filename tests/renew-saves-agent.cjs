"use strict";
// Replay only. No installation, browser, HTTP origin or notification is started.
const assert = require("node:assert/strict");
const saves = require("../tools/offerwatch_renew_saves.js");
const wake = require("../tools/offerwatch_renew_wake.js");
const render = require("../examples/renew-shelf/render.js");
const keys = Array.from({ length: 8 }, (_, i) => "WX-" + (101 + i));
const modes = ["price", "all", "once", "after", "wait", "reload", "merge"];
const equal = assert.deepStrictEqual;
function denied(f) {
  assert.throws(f, /hold/);
}
function changed(obj, edit) {
  const out = structuredClone(obj);
  edit(out);
  return out;
}
function watches(since) {
  return new Map(keys.map((k) => [k, [since, 100000]]));
}

// Bind every observed sheet to the independent price and proof records.
function observed(doc, phase, mode, partial) {
  const start = doc.observations.find(
    ([i, op]) => i === phase && op === "reset",
  );
  const latest = doc.observations.find(
    ([i, op]) => i === phase && op === "again",
  );
  const until = doc.trial.cases[phase].due + 9600;
  const delayed = phase && ["merge", "reload", "wait"].includes(mode);
  const pending = delayed
    ? keys.filter(
        (k) => !partial || !["WX-101", "WX-102", "WX-106"].includes(k),
      )
    : [];
  const items = keys.map((k, i) => {
    const [sku, unit, on, , deadline] = latest[5][i];
    equal([sku, on], [k, true]);
    const info = (pending.includes(k) ? start : latest)[4][i];
    equal(info[0], k);
    return [
      sku,
      unit,
      deadline,
      ...(mode === "price" ? [0, 0] : info.slice(1)),
    ];
  });
  return ["obs1", latest[3], until, pending, items];
}

function replay(doc, mode, partial) {
  const { reads, records, cases } = doc.trial;
  const stream = reads[mode],
    logs = records[mode];
  const [op, registeredAt, { since, times }] = logs[0];
  equal(op, "armed");
  equal(
    times,
    cases.map((c) => c.due),
  );
  assert(since <= registeredAt && registeredAt < times[0]);
  const prior = [];
  let cursor = 0,
    n = 0,
    bytes = 0,
    operation = 1;
  function consume(name, request) {
    const [tag, at, params, size, body] = stream[cursor++];
    equal([tag, params], [name, request]);
    equal(size, Buffer.byteLength(JSON.stringify(body)));
    bytes += size;
    return { at, body };
  }
  for (const [phase, due] of times.entries()) {
    const [status, checkedAt, { phase: index, event }] = logs[operation++];
    equal([status, index, event.due], ["checked", phase, due]);
    let { at, body: sheet } = consume("read", phase);
    equal(sheet, observed(doc, phase, mode, partial));
    assert(due <= event.time && event.time <= at);
    saves.rows(sheet, at);
    if (sheet[3].length && ["merge", "reload"].includes(mode)) {
      const answer = consume(mode, [phase, sheet[1]]);
      assert(at <= answer.at);
      at = answer.at;
      sheet = saves[mode](sheet, answer.body, at);
      equal(sheet, observed(doc, phase, "after", partial));
    }
    const kind = ["price", "all", "once"].includes(mode) ? mode : "after";
    const rows = saves.screen(sheet, prior, at, kind);
    const choices = wake.choose(rows, watches(since), at, 5, true);
    const checks = [];
    for (const item of choices) {
      const [action, before, done, sku, http, amounts] = stream[cursor++];
      equal([action, sku, http], ["quote", item.name, 200]);
      assert(at <= before && before < done && done < sheet[2]);
      equal(amounts, [item.unit, 4000, item.unit + 4000, true]);
      // The log retains only the cart amounts and server interval. The nonce
      // and observation stamp here are local test inputs, not captured secrets.
      const token = (++n).toString(16).padStart(24, "0");
      const query = wake.request(item, token, before);
      const reply = ["q1", sku, "KRW", ...amounts, done, token];
      checks.push(wake.verify(item, query, reply, before, done));
      at = done;
    }
    equal(event.items, checks);
    const visual = cases[phase].visual[mode];
    if (checks.length) {
      equal(event.state, "registered");
      assert(
        at <= event.shown &&
          event.shown <= event.accepted &&
          event.accepted <= checkedAt,
      );
      const deadline = Math.min(...checks.map((item) => item[2]));
      assert(event.shown + 2500 < deadline);
      equal(event.clear, Math.min(event.shown + 4000, deadline - 500));
      assert(event.accepted < event.clear);
      assert(wake.message(checks, event.shown, true));
      const { title, message } = render(checks, "brief");
      equal(visual.text, [title, message]);
      const [removed, observedAt, receipt] = logs[operation++];
      equal(
        [removed, receipt.phase, receipt.removed],
        ["removed", phase, true],
      );
      assert(event.clear <= receipt.time && receipt.time <= observedAt);
    } else {
      equal([partial, mode, phase, event.state], [false, "wait", 1, "hold"]);
      equal(wake.message([], checkedAt, true), null);
      assert(visual.frames.every(([digest]) => digest === visual.blank));
    }
    prior.push(event);
  }
  equal([cursor, operation], [stream.length, logs.length]);
  return { checks: n, bytes, items: prior.map((x) => x.items) };
}

function failures(trial) {
  function body(mode, op) {
    return trial.reads[mode].find(
      (r) => r[0] === op && (op !== "read" || r[2] === 1),
    )[4];
  }
  const base = body("merge", "read"),
    delta = body("merge", "merge"),
    full = body("reload", "reload");
  const first = trial.reads.merge[0][4],
    at = trial.cases[1].due;
  const prior = trial.records.merge[1][2].event;
  const watch = watches(trial.records.merge[0][2].since);
  const before = structuredClone([base, delta, full]);
  equal(saves.merge(base, delta, at), full);
  equal(saves.reload(base, full, at), full);
  equal(saves.merge(base, delta, base[2] - 1), full);
  denied(() => saves.merge(base, delta, base[2]));
  denied(() => saves.reload(base, full, base[2]));
  denied(() => saves.rows(first, at));
  denied(() => saves.rows(base, base[1] - 1));
  denied(() => saves.merge(full, delta, at));
  denied(() => saves.reload(base, first, at));
  for (const mutate of [
    (d) => (d[0] = "other"),
    (d) => d[1]--,
    (d) => d[2]--,
    (d) => d[3].reverse(),
    (d) => d[3].pop(),
    (d) => d[3].push(d[3][0]),
    (d) => (d[3][0][0] = "WX-999"),
    (d) => (d[3][0][1] = base[1] + 1),
    (d) => (d[3][0][2] = 0),
    (d) => d[3].find((row) => row[0] === "WX-103").splice(1, 2, 0, 0),
    (d) =>
      d[3]
        .find((row) => row[0] === "WX-103")
        .splice(1, 2, base[4][2][3], 119999),
  ])
    denied(() => saves.merge(base, changed(delta, mutate), at));
  for (const mutate of [
    (d) => d[3].reverse(),
    (d) => d[3].pop(),
    (d) => (d[3][0] = d[3][1]),
    (d) => (d[3][0] = "WX-999"),
    (d) => (d[4][0][0] = "WX-102"),
    (d) => (d[4][0][2] = base[2] - 1),
    (d) => (d[4][0][1] = false),
  ])
    denied(() => saves.merge(changed(base, mutate), delta, at));
  for (const mutate of [
    (d) => d[1]--,
    (d) => d[2]--,
    (d) => d[3].push("WX-101"),
    (d) => d[4].pop(),
    (d) => d[4].reverse(),
    (d) => d[4][0][1]++,
    (d) => d[4][0][2]++,
    (d) => (d[4][0][0] = "WX-109"),
  ])
    denied(() => saves.reload(base, changed(full, mutate), at));
  const filtered = saves.screen(base, [prior], at);
  assert(
    filtered
      .filter((r) => base[3].includes(r[0]))
      .every((r) => r[3] === 0 && r[4] === 0),
  );
  for (const mutate of [
    (r) => (r.state = "pending"),
    (r) => (r.accepted = at + 1),
    (r) => (r.accepted = r.items[0][2]),
    (r) => (r.items[0] = r.items[1]),
    (r) => (r.items[0][1] = 0),
    (r) => (r.items.length = 0),
  ])
    denied(() => saves.screen(full, [changed(prior, mutate)], at));
  const candidates = saves.screen(full, [prior], at);
  equal(saves.screen(full, [null, prior, { state: "hold" }], at), candidates);
  const list = wake.choose(candidates, watch, at, 5, true);
  equal(
    list.map((x) => x.name),
    keys.slice(0, 5).reverse(),
  );
  // A registration at the exact witness time consumes it. A proof even
  // one millisecond newer than the last registration can qualify again.
  const chosenSku = "WX-103";
  const witness = full[4].find((r) => r[0] === chosenSku)[3];
  function receipt(accepted) {
    return {
      state: "registered",
      accepted,
      items: [[chosenSku, 98800, full[2]]],
    };
  }
  const older = receipt(witness - 1),
    equalTime = receipt(witness);
  const lookup = (entries) =>
    saves
      .screen(full, entries, at)
      .find((r) => r[0] === chosenSku)
      .slice(-2);
  equal(lookup([older]), [witness, 120000]);
  equal(lookup([equalTime, older]), [0, 0]);
  equal(lookup([older, equalTime]), [0, 0]);
  equal(lookup([older, { state: "hold" }]), [witness, 120000]);
  const missing = new Map(watch);
  missing.delete(chosenSku);
  assert(
    !wake
      .choose(candidates, missing, at, 5, true)
      .some((x) => x.name === chosenSku),
  );
  denied(() => wake.choose(candidates, watch, at, 5, false));
  denied(() => wake.message(prior.items, prior.accepted, false));
  equal(wake.message(prior.items, at, true), null);
  const item = list[0],
    token = "a".repeat(24),
    ask = wake.request(item, token, at);
  const ok = [
    "q1",
    item.name,
    "KRW",
    item.unit,
    4000,
    item.unit + 4000,
    true,
    at,
    token,
  ];
  for (const mutate of [
    (r) => r[3]++,
    (r) => r[5]++,
    (r) => (r[6] = false),
    (r) => r[7]--,
    (r) => (r[8] = "f".repeat(24)),
    (r) => r.splice(4, 2, 10000, item.unit + 10000),
  ])
    denied(() => wake.verify(item, ask, changed(ok, mutate), at, at + 1));
  denied(() => wake.verify(item, ask, ok, at, ask[6]));
  equal([base, delta, full], before);
}

for (const label of ["partial", "total"]) {
  const doc = require(
    "../results/measured/catch-renew-saves-" + label + ".json",
  );
  const { trial } = doc;
  equal(Object.keys(trial.reads).sort(), [...modes].sort());
  const result = Object.fromEntries(
    modes.map((m) => [m, replay(doc, m, label === "partial")]),
  );
  equal(result.merge.items, result.reload.items);
  equal(result.merge.items, result.after.items);
  equal(
    result.merge.bytes,
    result.reload.bytes - (label === "partial" ? 257 : 161),
  );
  const checks = Object.values(result).reduce((sum, r) => sum + r.checks, 0);
  equal(
    [trial.php, trial.callbacks, trial.sessions, trial.before, trial.after],
    [checks, 3 * checks, 0, 0, 0],
  );
  equal(
    trial.codes,
    Array.from({ length: checks }, () => [200, 200, 201]),
  );
  failures(trial);
  console.log(
    label,
    checks,
    "cart checks",
    result.merge.bytes,
    "merge bytes",
    result.reload.bytes,
    "reload bytes",
  );
}
