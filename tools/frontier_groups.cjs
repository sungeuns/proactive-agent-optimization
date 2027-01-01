"use strict";
// One public issue per step. Host authenticates the manifest independently.
// A bit in a row means a public registration edition, never a subscriber.
const F = require("./frontier.js");
const { createHash } = require("node:crypto");
const hash = (text) => createHash("sha256").update(text).digest("hex");
const check = (ok) => {
  if (!ok) throw Error("등록 시점, 상품 목록, 묶음과 발행 원문을 확인하세요.");
};
const tick = (n) => Number.isSafeInteger(n) && n >= 0 && !Object.is(n, -0);

function metadata(spec) {
  const { registeredSteps: joins, step, observedAt, validUntil, depth, catalog, width } = spec;
  check(
    spec.approved === true &&
      [1, 2].includes(depth) &&
      tick(width) &&
      width > 0 &&
      width <= F.maximum,
  );
  check(tick(step) && tick(observedAt) && tick(validUntil) && observedAt < validUntil);
  check(Array.isArray(joins) && joins.length > 0 && joins.length < 64 && step - joins[0] < 64);
  for (const [i, start] of joins.entries())
    check(tick(start) && start < step && (!i || joins[i - 1] < start));
  check(Array.isArray(catalog) && catalog.length >= 1 && catalog.length <= F.maximum);
  F.validateRows(catalog.map((id) => [id, null, null]));
  check(catalog.every((id, i) => !i || catalog[i - 1] < id));
  return {
    scope: F.context(spec.scope),
    registeredSteps: [...joins],
    step,
    observedAt,
    validUntil,
    depth,
    catalog: [...catalog],
    width,
    groups: Math.ceil(catalog.length / width),
  };
}

function frame(m, index, rows) {
  return JSON.stringify([
    "front-g1",
    Object.values(m.scope),
    hash(JSON.stringify(m.catalog)),
    m.width,
    m.groups,
    index,
    m.registeredSteps,
    m.step,
    m.observedAt,
    m.validUntil,
    m.depth,
    rows,
  ]);
}

function issue({ scope, history, registeredSteps, depth, width, approved }) {
  check(Array.isArray(history) && history.length >= 2 && history.length <= 64);
  const first = F.issue({ scope, history, depth, approved });
  const catalog = history[0].rows.map((r) => r[0]).sort();
  const m = metadata({ ...first, catalog, registeredSteps, width, approved });
  check(first.registeredStep === registeredSteps[0]);
  const masks = new Map();
  for (const [i, step] of registeredSteps.entries()) {
    // issue() requires every item to be available at each requested enrollment.
    const rows = i
      ? F.issue({ scope, history: history.slice(step - first.registeredStep), depth, approved }).rows
      : first.rows;
    for (const [id] of rows) masks.set(id, (masks.get(id) ?? 0n) | (1n << BigInt(i)));
  }
  const current = F.validateRows(history.at(-1).rows);
  const packets = [],
    pins = Array(m.groups).fill(null);
  const cost = { signals: 0, fetches: 0, publisherBytes: 0, receiverBytes: 0 };
  for (let index = 0; index < m.groups; index++) {
    const ids = catalog.slice(index * width, (index + 1) * width);
    const rows = ids
      .filter((id) => masks.has(id))
      .map((id) => [...current.get(id), masks.get(id).toString(16)]);
    if (!rows.length) continue;
    const full = frame(m, index, rows);
    const overflow = full.length > F.limit;
    const text = overflow ? frame(m, index, null) : full;
    check(text.length <= F.limit);
    pins[index] = hash(full);
    packets.push({ index, text, body: overflow ? full : null });
    const bytes = text.length + (overflow ? full.length : 0);
    cost.signals++;
    if (overflow) cost.fetches++;
    cost.publisherBytes += bytes;
    cost.receiverBytes += bytes * ids.length * registeredSteps.length;
  }
  const manifest = { ...m, pins };
  cost.manifestBytes = JSON.stringify(manifest).length;
  return { manifest, packets, cost };
}

// Supply the authenticated manifest plus local approval, index and registeredStep.
// Every overflow body represents the current union only. Never project other cohorts.
function adapt(packet, expected) {
  const m = metadata(expected);
  const { registeredStep, index, pins } = expected;
  const cohort = m.registeredSteps.indexOf(registeredStep);
  check(
    tick(registeredStep) &&
      cohort >= 0 &&
      tick(index) &&
      index < m.groups &&
      m.groups === expected.groups,
  );
  check(Array.isArray(pins) && pins.length === m.groups && typeof pins[index] === "string");
  check(packet && Object.keys(packet).length === 3 && packet.index === index && tick(packet.index));
  const { text, body } = packet;
  check(typeof text === "string" && text.length <= F.limit);
  const full = body === null ? text : body;
  check(typeof full === "string" && full.length <= 65536 && hash(full) === pins[index]);
  const overflow = full.length > F.limit;
  check(overflow ? text === frame(m, index, null) : body === null);
  const records = JSON.parse(full)[11];
  check(
    Array.isArray(records) &&
      records.length > 0 &&
      records.length <= m.width &&
      frame(m, index, records) === full,
  );
  const members = m.catalog.slice(index * m.width, (index + 1) * m.width);
  const rows = [];
  let previous = -1;
  for (const entry of records) {
    check(Array.isArray(entry) && entry.length === 4);
    const [id, price, total, mask] = entry;
    const position = members.indexOf(id);
    check(
      position > previous &&
        price !== null &&
        typeof mask === "string" &&
        /^[1-9a-f][0-9a-f]{0,15}$/.test(mask),
    );
    previous = position;
    const bits = BigInt("0x" + mask);
    check(bits < 1n << BigInt(m.registeredSteps.length));
    if (bits & (1n << BigInt(cohort))) rows.push([id, price, total]);
  }
  F.validateRows(records.map((row) => row.slice(0, 3)));
  if (!rows.length) return null;
  const { scope, step, observedAt, validUntil, depth } = m;
  const stamp = { scope, registeredStep, step, observedAt, validUntil, depth };
  const wire = JSON.stringify([
    "front-1",
    Object.values(scope),
    registeredStep,
    step,
    observedAt,
    validUntil,
    depth,
    overflow ? null : rows,
  ]);
  F.read(wire, { ...stamp, approved: true });
  return { text: wire, stamp, view: overflow ? { ...stamp, rows } : null };
}
module.exports = { issue, adapt };
