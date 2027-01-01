"use strict";

// The shop publishes one approved public file. Pin the chosen file's
// digest and revision via the host's trusted catalog. A hash is not consent.
const { createHash } = require("node:crypto");
const { gzipSync } = require("node:zlib");
const Relay = require("./relaytime.js");
const Split = require("./splitfare.js");
const Clear = require("./clearwin.js");
const digest = (s) => createHash("sha256").update(s).digest("hex");
function check(ok) {
  if (!ok) throw new Error("승인된 상점 자료와 원본 버전, 지역 조건, 감시 기한을 확인하세요.");
}
const tuples = (rows) => rows.map(({ start, end, id, amount }) => [start, end, id, amount]);
const whole = (info, rows) => JSON.stringify({ version: 1, info, offers: tuples(rows) });
function subset(info, rows, full, count) {
  return JSON.stringify({ version: 1, info, count, source: digest(full), bands: tuples(rows) });
}
// Pre-group public products at the shop. Never form a request from a buyer's
// watch list. All rows are shop outputs, pinned together before extraction.
const publicFiles = new WeakSet();
const limit = 8 * 1024 * 1024;
function bundle(files, approved) {
  check(approved === true && Array.isArray(files) && files.length > 0 && files.length <= 32);
  const seen = new Set();
  let key,
    size = 0;
  for (const file of files) {
    check(publicFiles.has(file));
    size += Buffer.byteLength(file.text) + 1;
    check(size <= limit);
    const { store, country, currency, reserve, product } = JSON.parse(file.text).info;
    const identity = JSON.stringify([store, country, currency, reserve]);
    key ??= identity;
    check(key === identity && !seen.has(product));
    seen.add(product);
  }
  const text = files.map((f) => f.text).join("\n") + "\n";
  return Object.freeze({ text, pin: digest(text) });
}
function extract(text, pin, scope, revision) {
  check(
    typeof text === "string" &&
      text.length <= limit &&
      Buffer.byteLength(text) <= limit &&
      digest(text) === pin &&
      text.endsWith("\n"),
  );
  const lines = text.slice(0, -1).split("\n");
  check(lines.length <= 32);
  const seen = new Set();
  let match;
  for (const line of lines) {
    const { info } = JSON.parse(line);
    check(["store", "country", "currency", "reserve"].every((k) => info[k] === scope[k]));
    check(!seen.has(info.product));
    seen.add(info.product);
    if (info.product === scope.product) {
      check(info.revision === revision);
      match = line;
    }
  }
  check(match);
  return Object.freeze({ text: match, pin: digest(match) });
}
function build(info, offers, approved, encoding = "identity") {
  check(["identity", "gzip"].includes(encoding));
  const header = JSON.parse(Relay.publish(info, offers, approved)).info;
  const kept = Split.retain(header, offers);
  const full = whole(header, offers),
    reduced = subset(header, kept, full, offers.length);
  const bytes = (s) =>
    encoding === "gzip" ? gzipSync(s, { level: 6 }).length : Buffer.byteLength(s);
  const fullBytes = bytes(full),
    reducedBytes = bytes(reduced);
  const text = reducedBytes < fullBytes ? reduced : full;
  const output = Object.freeze({
    text,
    pin: digest(text),
    full,
    reduced,
    fullBytes,
    reducedBytes,
    kept: kept.length,
  });
  publicFiles.add(output);
  return output;
}
function read(text, scope) {
  check(typeof text === "string" && text.length <= 25165824);
  const v = JSON.parse(text);
  const small = Object.hasOwn(v, "bands"),
    list = small ? v.bands : v.offers;
  check(v.version === 1 && Array.isArray(list) && list.length <= 50000);
  const rows = list.map((tuple) => {
    check(Array.isArray(tuple) && tuple.length === 4);
    const [start, end, id, amount] = tuple;
    return { id, amount, start, end };
  });
  const { info } = Relay.read(Relay.publish(v.info, rows, true), scope);
  const count = small ? v.count : rows.length;
  if (small) {
    check(Number.isSafeInteger(count) && rows.length <= count && count <= 50000);
    check(typeof v.source === "string" && /^[0-9a-f]{64}$/.test(v.source));
    check(Split.retain(info, rows).length === rows.length);
  }
  check(
    (small
      ? JSON.stringify({ version: 1, info, count, source: v.source, bands: tuples(rows) })
      : whole(info, rows)) === text,
  );
  return { info, rows, count, source: v.source };
}
// One immutable edition per watch. The host must stop it on withdrawal,
// new terms or a new edition. No network, timer, checkout or display here.
function initialize(text, config, now) {
  const {
    scope,
    pin,
    revision,
    approved,
    localId,
    ready,
    until,
    maxAge,
    ceiling,
    fee,
    threshold,
    basis,
    exclude,
  } = config;
  check(
    approved === true &&
      config.fixedTerms === true &&
      typeof text === "string" &&
      text.length <= 25165824 &&
      digest(text) === pin,
  );
  check(typeof localId === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,49}$/.test(localId));
  const source = read(text, scope),
    { info } = source;
  check(info.revision === revision && info.observedAt <= now && Number.isSafeInteger(now));
  const options = {
    scope,
    approved,
    ready,
    until,
    maxAge,
    ceiling,
    localId: digest(JSON.stringify([localId, pin, fee, threshold, basis, exclude])).slice(0, 48),
  };
  return { info, source, options };
}
function original(text, source, scope, full) {
  const { info } = source;
  check(typeof full === "string" && full.length <= 25165824 && digest(full) === source.source);
  const data = read(full, scope);
  check(
    !data.source &&
      source.count === data.rows.length &&
      JSON.stringify(data.info) === JSON.stringify(info),
  );
  check(subset(info, Split.retain(info, data.rows), full, data.count) === text);
  return data;
}
function open(text, config, now, { full, saved } = {}) {
  const { info, source, options } = initialize(text, config, now);
  const { scope, fee, threshold, basis } = config;
  const proposal = Split.inspect(info, source.rows, source.count, config);
  let rows = proposal.rows;
  if (proposal.needFull) {
    if (config.allowFull !== true || full === undefined) {
      Relay.watch(options).plan(now);
      return Object.freeze({ needFull: true, fullUsed: false, watch: null });
    }
    const data = original(text, source, scope, full);
    rows = Split.inspect(info, data.rows, data.count, config).rows;
  }
  // Derived personal table and checkpoint remain private to this watch.
  const table = Relay.read(Relay.publish({ ...info, fee, threshold, basis }, rows, true), scope);
  const w = Relay.watch(options, saved, table);
  if (saved === undefined) check(w.load(table, now));
  else w.plan(now);
  const { plan, issue, accepts, stop, checkpoint } = w;
  return Object.freeze({
    needFull: proposal.needFull,
    fullUsed: proposal.needFull,
    watch: Object.freeze({ plan, issue, accepts, stop, checkpoint }),
  });
}
// The full file can arrive independently after a device resumes. No timer
// or lookup is triggered by a person's eligibility, budget or wake time.
function follow(text, config, now, { saved, full } = {}) {
  const q = { ...config, scope: { ...config.scope }, exclude: config.exclude?.slice() };
  const { info, source, options } = initialize(text, q, now);
  const key = JSON.stringify([
    "clear-1",
    options.localId,
    q.revision,
    q.ready,
    q.until,
    q.ceiling,
    q.maxAge,
    q.allowFull === true,
  ]);
  const binding = (state) => digest(JSON.stringify([key, state]));
  let clock = now,
    closed = false,
    last = null,
    expanded = false;
  const time = (x) => Number.isSafeInteger(x) && x >= 0;
  if (saved !== undefined) {
    check(
      Array.isArray(saved?.state) &&
        saved.state.length === 4 &&
        saved.binding === binding(saved.state),
    );
    [clock, closed, last, expanded] = saved.state;
    check(
      time(clock) &&
        clock <= now &&
        clock >= info.observedAt &&
        typeof closed === "boolean" &&
        typeof expanded === "boolean" &&
        (last === null || (time(last) && last <= clock)),
    );
  }
  const { fee, threshold, basis, scope } = q;
  const compile = (data) => {
    const schedule = Clear.compile(info, data.rows, data.count, q);
    const rows = Split.inspect(info, data.rows, data.rows.length, q).rows;
    const table = Relay.read(Relay.publish({ ...info, fee, threshold, basis }, rows, true), scope);
    const w = Relay.watch(options);
    check(w.load(table, info.observedAt));
    return { schedule, w };
  };
  let current = compile(source),
    pending = null;
  function checkpoint() {
    const state = [clock, closed, last, expanded];
    return { state, binding: binding(state) };
  }
  function stop() {
    closed = true;
    current.w.stop();
    pending?.owner.stop();
    pending = null;
  }
  function advance(t) {
    check(time(t) && t >= clock);
    clock = t;
    if (t >= q.until || t - info.observedAt > q.maxAge) stop();
    return !closed;
  }
  function install(raw) {
    check(q.allowFull === true);
    const next = compile(original(text, source, scope, raw));
    // The complete copy is verified against this same edition. A valid
    // in-flight pair may finish only within the original certified interval.
    if (!pending) current.w.stop();
    current = next;
    expanded = true;
  }
  if (advance(now) && (expanded || full !== undefined)) install(full);
  function arrive(raw, t) {
    if (!advance(t) || expanded || !source.source || q.allowFull !== true) return false;
    install(raw);
    return true;
  }
  function inspect(t) {
    return advance(t) ? current.schedule.current(t) : null;
  }
  function plan(t) {
    if (!advance(t)) return null;
    const r = current.schedule.next(t);
    return r && r.at - info.observedAt <= q.maxAge ? r : null;
  }
  function issue(t) {
    const slot = inspect(t);
    if (slot?.state !== "ready" || last === t) return null;
    const task = current.w.issue(t);
    check(task?.id === slot.id && task.total === slot.total && task.at === t);
    last = t;
    if (pending && pending.owner !== current.w) pending.owner.stop();
    pending = { task, before: slot.end, owner: current.w };
    return task;
  }
  function accepts(task, pair, t) {
    if (
      !time(t) ||
      t < clock ||
      !advance(t) ||
      !pending ||
      task !== pending.task ||
      t >= pending.before
    )
      return false;
    const currentSlot = current.schedule.current(t);
    if (
      currentSlot?.id !== task.id ||
      currentSlot.total !== task.total ||
      !pending.owner.accepts(task, pair, t)
    )
      return false;
    stop();
    return true;
  }
  return Object.freeze({ inspect, plan, issue, accepts, arrive, stop, checkpoint });
}

function demo() {
  const scope = { store: "demo", product: "LAMP", currency: "KRW", country: "KR", reserve: 2 };
  const info = {
    ...scope,
    revision: 1,
    observedAt: 0,
    price: "110000",
    threshold: "100000",
    basis: "after",
    fee: "6000",
  };
  const rows = Array.from({ length: 256 }, (_, i) => ({
    id: i < 6 ? "ABCDEF"[i] : "X" + i,
    amount: String([18000, 17000, 16000, 10000, 9000, 8000][i] ?? 1000 + i),
    start: 0,
    end: 90,
  }));
  const pack = build(info, rows, true);
  const config = {
    scope,
    pin: pack.pin,
    revision: 1,
    approved: true,
    fixedTerms: true,
    localId: "lamp",
    ready: 0,
    until: 90,
    maxAge: 60,
    ceiling: "102000",
    fee: "12000",
    threshold: "100000",
    basis: "after",
    exclude: [],
  };
  const choices = [[], ["D"], ["D", "E"]].map((exclude) => {
    const q = { ...config, exclude };
    const { needFull, watch } = open(pack.text, q, 0);
    const agent = watch ?? open(pack.text, { ...q, allowFull: true }, 0, { full: pack.full }).watch;
    return { needFull, pick: agent.plan(0) };
  });
  return { fullBytes: pack.fullBytes, reducedBytes: pack.reducedBytes, kept: pack.kept, choices };
}
if (require.main === module) {
  check(process.argv[2] === "demo");
  console.log(JSON.stringify(demo(), null, 2));
}
module.exports = { build, open, follow, bundle, extract, demo };
