"use strict";
// Local prototype. Seller files contain no customer list or registration
// prices. The host obtains the current step and digest from a trusted source.
const { createHash } = require("node:crypto");
const { gzipSync } = require("node:zlib");
const Window = require("./pricewindow.js");
const { money } = require("./patience.js");
const check = (ok) => {
  if (!ok) throw Error("같은 판매 범위와 가격표 순서, 유효 시각과 등록 금액을 확인하세요.");
};
const tick = (n) => Number.isSafeInteger(n) && n >= 0;
const key = (s) => typeof s === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,49}$/.test(s);
const exact = (x, keys) =>
  x &&
  typeof x === "object" &&
  !Array.isArray(x) &&
  Object.keys(x).length === keys.length &&
  keys.every((k) => Object.hasOwn(x, k));
const hash = (text) => createHash("sha256").update(text).digest("hex");
function context(scope) {
  const { store, country, currency, edition } = scope;
  check(
    exact(scope, ["store", "country", "currency", "edition"]) &&
      key(store) &&
      key(edition) &&
      typeof country === "string" &&
      /^[A-Z]{2}$/.test(country),
  );
  money(currency);
  return Object.freeze({ store, country, currency, edition });
}
function timing({ step, observedAt, validUntil }) {
  check(tick(step) && tick(observedAt) && tick(validUntil) && observedAt < validUntil);
  return { step, observedAt, validUntil };
}
function encode(scope, stamp, from, kind, prices) {
  return JSON.stringify({ v: 1, scope, ...stamp, from, kind, prices });
}
function build(scope, snapshots, approved, encoding = "gzip") {
  check(
    approved === true &&
      Array.isArray(snapshots) &&
      snapshots.length >= 2 &&
      snapshots.length <= 32 &&
      ["identity", "gzip"].includes(encoding),
  );
  const market = context(scope);
  const series = [];
  let prior = null;
  for (const snap of snapshots) {
    check(exact(snap, ["step", "observedAt", "validUntil", "prices"]));
    const stamp = timing(snap);
    check(
      prior === null ||
        (stamp.step === prior.step + 1 &&
          stamp.observedAt > prior.observedAt &&
          prior.validUntil <= stamp.observedAt),
    );
    series.push(snap.prices);
    prior = stamp;
  }
  const kept = Window.select(series, market.currency);
  const full = encode(market, prior, prior.step, "full", series.at(-1));
  const below = encode(market, prior, snapshots[0].step, "below", kept);
  const bytes = (s) =>
    encoding === "gzip" ? gzipSync(s, { level: 6 }).length : Buffer.byteLength(s);
  const fullBytes = bytes(full),
    belowBytes = bytes(below),
    text = belowBytes < fullBytes ? below : full;
  return Object.freeze({
    text,
    pin: hash(text),
    kind: text === full ? "full" : "below",
    full,
    below,
    fullBytes,
    belowBytes,
  });
}
function anchored(scope, stamp, from, anchor, prices) {
  return JSON.stringify({ v: 2, scope, ...stamp, from, kind: "since", anchor, prices });
}
// Public file for all watches sharing a last quiet observation. Prefer a
// common file when the narrower one costs at least as much to send.
function since(scope, snapshots, approved, anchor, encoding = "gzip") {
  const base = build(scope, snapshots, approved, encoding);
  const from = snapshots[0].step,
    stamp = timing(snapshots.at(-1));
  check(tick(anchor) && from <= anchor && anchor < stamp.step);
  const rows = Window.since(
    snapshots.map((s) => s.prices),
    scope.currency,
    anchor - from,
  );
  const selected = anchored(context(scope), stamp, from, anchor, rows);
  const sinceBytes =
    encoding === "gzip" ? gzipSync(selected, { level: 6 }).length : Buffer.byteLength(selected);
  const smaller = sinceBytes < Math.min(base.fullBytes, base.belowBytes);
  const text = smaller ? selected : base.text;
  return Object.freeze({
    ...base,
    anchor,
    selected,
    sinceBytes,
    text,
    kind: smaller ? "since" : base.kind,
    pin: hash(text),
  });
}
// One static object contains two independently compressed JSON lines. The
// front covers the previous step. A full GET also works on origins ignoring
// Range. Resolve the manifest through a trusted, current channel first.
function bundle(scope, snapshots, approved) {
  check(Array.isArray(snapshots) && snapshots.length >= 2);
  const plan = since(scope, snapshots, approved, snapshots.at(-2).step);
  const { prices, ...fields } = JSON.parse(plan.selected);
  const present = new Set(prices.map((row) => row[0]));
  const common = JSON.parse(plan.below).prices;
  const rest = common.filter((row) => !present.has(row[0]));
  check(rest.length + prices.length === common.length);
  const part = gzipSync(plan.selected + "\n", { level: 6 });
  const body = Buffer.concat([part, gzipSync(JSON.stringify(rest) + "\n", { level: 6 })]);
  const manifest = Object.freeze({
    v: 1,
    scope: context(fields.scope),
    step: fields.step,
    from: fields.from,
    head: part.length,
    bytes: body.length,
    pin: hash(body),
    partPin: hash(part),
  });
  return { body, manifest, commonBytes: plan.belowBytes, fullBytes: plan.fullBytes };
}
function requestHeaders(m, partial) {
  check(exact(m, ["v", "scope", "step", "from", "head", "bytes", "pin", "partPin"]) && m.v === 1);
  context(m.scope);
  check(tick(m.step) && tick(m.from) && m.from < m.step && m.step - m.from <= 31);
  check(
    tick(m.head) && m.head > 0 && tick(m.bytes) && m.head < m.bytes && m.bytes <= 8 * 1024 * 1024,
  );
  check([m.partPin, m.pin].every((x) => typeof x === "string" && /^[0-9a-f]{64}$/.test(x)));
  check(typeof partial === "boolean");
  return { "Accept-Encoding": "identity", ...(partial ? { Range: "bytes=0-" + (m.head - 1) } : {}) };
}
// Compare with the cheaper common file. Return a strict break-even point for
// bytes of body only. Include only successful prefix responses in this share.
function minPrefixShare(manifest, commonBytes, fullBytes) {
  const best = Math.min(commonBytes, fullBytes);
  if (manifest.bytes < best) return 0;
  if (manifest.head >= best) return null;
  return Math.floor((10000 * (manifest.bytes - best)) / (manifest.bytes - manifest.head)) + 1;
}
const activeWatches = new WeakMap();
function request(manifest, watches, now) {
  requestHeaders(manifest, false);
  check(Array.isArray(watches) && watches.length > 0 && tick(now));
  let partial = true;
  for (const watch of watches) {
    const ready = activeWatches.get(watch);
    check(ready);
    if (!ready(manifest, now)) partial = false;
  }
  return Object.freeze({ partial, headers: Object.freeze(requestHeaders(manifest, partial)) });
}
function receive(manifest, { status, headers, body }, partialRequested) {
  const m = manifest;
  requestHeaders(m, partialRequested);
  const prefix = status === 206;
  check(status === 200 || (prefix && partialRequested));
  check(Buffer.isBuffer(body) && body.length === (prefix ? m.head : m.bytes));
  check(headers["content-length"] === String(body.length));
  check([undefined, "identity"].includes(headers["content-encoding"]));
  check(
    headers["content-range"] === (prefix ? "bytes 0-" + (m.head - 1) + "/" + m.bytes : undefined),
  );
  check(hash(body) === (prefix ? m.partPin : m.pin) && hash(body.subarray(0, m.head)) === m.partPin);
  function line(member) {
    const b = require("node:zlib").gunzipSync(member, { maxOutputLength: 8 * 1024 * 1024 });
    const text = new TextDecoder("utf-8", { fatal: true }).decode(b);
    check(text.endsWith("\n") && !text.slice(0, -1).includes("\n"));
    return text.slice(0, -1);
  }
  const first = line(body.subarray(0, m.head));
  const verifiedTable = read(first, { scope: m.scope, step: m.step, pin: hash(first) });
  check(
    verifiedTable.kind === "since" &&
      verifiedTable.anchor === m.step - 1 &&
      verifiedTable.from === m.from,
  );
  if (prefix) return verifiedTable;
  const suffix = line(body.subarray(m.head));
  const rest = JSON.parse(suffix);
  check(Array.isArray(rest) && JSON.stringify(rest) === suffix);
  const all = JSON.parse(first).prices.concat(rest);
  const text = encode(verifiedTable.scope, timing(verifiedTable), m.from, "below", all);
  return read(text, { scope: m.scope, step: m.step, pin: hash(text) });
}
function fromShopify(settings, files) {
  return build(settings.scope, seriesFromShopify(settings, files), true, settings.encoding);
}
function seriesFromShopify(settings, files) {
  check(
    exact(settings, ["scope", "stamps", "approved", "encoding"]) &&
      settings.approved === true &&
      Array.isArray(settings.stamps) &&
      settings.stamps.length === files.length,
  );
  const rows = Window.shopify(files, settings.scope.currency, true);
  return settings.stamps.map((stamp, i) => {
    check(exact(stamp, ["step", "observedAt", "validUntil"]));
    return { ...stamp, prices: rows[i] };
  });
}
// Merchant-side counterfactual only. Each item misses its own first cheaper
// observation. No assumptions about a user's actual budget or availability.
function stress(settings, files) {
  const snaps = seriesFromShopify(settings, files);
  build(settings.scope, snaps, true, settings.encoding);
  const stats = () => ({ rows: 0, bytes: 0, firstAfterGap: [0, 0, 0] });
  const result = { full: stats(), last: stats(), lastTwo: stats(), window: stats() };
  const { parse } = money(settings.scope.currency);
  const history = new Map();
  let drops = 0;
  for (const [day, snap] of snaps.entries()) {
    const sets = { full: [], last: [], lastTwo: [], window: [] };
    for (const row of snap.prices) {
      const [id, text] = row;
      const current = parse(text);
      if (!history.has(id))
        history.set(id, {
          registered: day === 0 ? current : null,
          first: null,
          last: 0n,
          prior: 0n,
          high: 0n,
          seen: 0,
        });
      const h = history.get(id);
      const include = {
        full: true,
        last: current < h.last,
        lastTwo: current < h.last || current < h.prior,
        window: current < h.high,
      };
      for (const mode of Object.keys(sets)) if (include[mode]) sets[mode].push(row);
      if (h.registered !== null && current < h.registered) {
        if (h.first === null) {
          h.first = day;
          drops++;
        }
        // A gap of g skips the first lower day and the next g-1 updates.
        for (; h.seen < Math.min(3, day - h.first); h.seen++) {
          for (const mode of Object.keys(sets))
            if (include[mode]) result[mode].firstAfterGap[h.seen]++;
        }
      }
      h.prior = h.last;
      h.last = current;
      if (current > h.high) h.high = current;
    }
    if (day)
      for (const [mode, rows] of Object.entries(sets)) {
        const payload = JSON.stringify(rows);
        result[mode].rows += rows.length;
        result[mode].bytes +=
          settings.encoding === "gzip"
            ? gzipSync(payload, { level: 6 }).length
            : Buffer.byteLength(payload);
      }
  }
  return {
    registered: snaps[0].prices.length,
    drops,
    skipped: [1, 2, 3],
    encoding: settings.encoding,
    result,
  };
}
// Parse once for all approved local watches. No holder can mutate the map.
const verified = new WeakMap();
function read(text, expected) {
  check(typeof text === "string" && text.length <= 8 * 1024 * 1024);
  const pin = hash(text);
  check(pin === expected.pin);
  const data = JSON.parse(text);
  const scope = context(data.scope),
    stamp = timing(data);
  const { step, observedAt, validUntil } = stamp;
  const { kind, from, prices } = data;
  check(step === expected.step && JSON.stringify(context(expected.scope)) === JSON.stringify(scope));
  check(tick(from));
  if (kind === "since") {
    const { anchor } = data;
    check(tick(anchor) && from <= anchor && anchor < step && step - from <= 31);
    check(anchored(scope, stamp, from, anchor, prices) === text);
  } else {
    check(kind === "full" ? from === step : kind === "below" && from < step && step - from <= 31);
    check(encode(scope, stamp, from, kind, prices) === text);
  }
  const index = Window.prices(prices, scope.currency);
  const table = Object.freeze({
    scope,
    step,
    observedAt,
    validUntil,
    kind,
    from,
    ...(kind === "since" ? { anchor: data.anchor } : {}),
  });
  verified.set(table, { index, pin });
  return table;
}
function watch(config, saved) {
  const scope = context(config.scope);
  const { item, localId, registeredStep, registeredAt, price, ceiling, until, reserve, maxAge } =
    config;
  check(
    config.approved === true &&
      config.priceOnly === true &&
      key(item) &&
      key(localId) &&
      tick(registeredStep) &&
      tick(registeredAt) &&
      tick(until) &&
      until > registeredAt &&
      tick(reserve) &&
      tick(maxAge) &&
      maxAge > 0,
  );
  const { parse, print } = money(scope.currency);
  const cap = parse(ceiling);
  check(cap > 0n && cap < parse(price));
  const track = config.sinceApproved === true;
  const binding = (state) =>
    hash(
      JSON.stringify([
        track ? "price-window-since-2" : "price-window-1",
        scope,
        item,
        localId,
        registeredStep,
        registeredAt,
        price,
        ceiling,
        until,
        reserve,
        maxAge,
        state,
      ]),
    );
  let anchor = registeredStep,
    latest = registeredStep,
    observed = registeredAt,
    clock = registeredAt,
    closed = false,
    waiting = false,
    waitingUntil = null,
    pendingPin = null,
    pending = null;
  if (saved !== undefined) {
    check(
      exact(saved, ["state", "binding"]) &&
        Array.isArray(saved.state) &&
        saved.state.length === (saved.state[4] === true ? 6 : 5) + Number(track) &&
        binding(saved.state) === saved.binding,
    );
    const prior = saved.state.slice();
    if (track) anchor = prior.pop();
    [latest, observed, clock, closed, waiting, waitingUntil = null] = prior;
    check(
      tick(anchor) && anchor >= registeredStep && anchor <= latest && (!waiting || anchor < latest),
    );
    check(
      tick(latest) &&
        latest >= registeredStep &&
        tick(observed) &&
        observed >= registeredAt &&
        tick(clock) &&
        clock >= observed &&
        typeof closed === "boolean" &&
        typeof waiting === "boolean" &&
        (waiting
          ? !closed && latest > registeredStep && tick(waitingUntil) && waitingUntil > observed
          : waitingUntil === null),
    );
  }
  function checkpoint() {
    // Legacy checkpoints without a pending full lookup remain usable.
    const state = [latest, observed, clock, closed, waiting];
    if (waiting) state.push(waitingUntil);
    if (track) state.push(anchor);
    return { state, binding: binding(state) };
  }
  function stop() {
    closed = true;
    pending = null;
    waiting = false;
    waitingUntil = null;
  }
  function advance(now) {
    check(tick(now) && now >= clock);
    clock = now;
    if (now >= until) stop();
    return !closed;
  }
  function observe(table, now) {
    if (!advance(now)) return { state: "closed" };
    check(verified.has(table) && JSON.stringify(table.scope) === JSON.stringify(scope));
    const { step, observedAt, validUntil, from, kind } = table;
    const { index, pin } = verified.get(table);
    if (step === latest && pending && pendingPin !== pin) pending = null;
    const recovery = kind === "full" || (kind === "below" && registeredStep >= from);
    if (step < latest || (step === latest && !(waiting && recovery))) return { state: "old" };
    pending = null;
    check(
      step > latest ? observedAt > observed : observedAt === observed && validUntil === waitingUntil,
    );
    check(observedAt <= now);
    latest = step;
    observed = observedAt;
    waiting = false;
    waitingUntil = null;
    const before = Math.min(until, validUntil, observedAt + maxAge);
    if (before - now <= reserve) return { state: "expired" };
    if (
      (kind !== "full" && registeredStep < from) ||
      (kind === "since" && (!track || table.anchor !== anchor))
    ) {
      waiting = true;
      waitingUntil = validUntil;
      return { state: "full-required" };
    }
    const amount = index.get(item);
    if (amount === undefined || amount > cap) {
      // Only this branch proves that a valid price, if present, exceeds the ceiling.
      // Losing a cart or finding high fees never advances the comparison point.
      if (track) anchor = step;
      return { state: "quiet" };
    }
    pendingPin = pin;
    pending = Object.freeze({ ...scope, item, step, price: print(amount), at: now, before });
    return { state: "check", task: pending };
  }
  // Use an independently verified, fresh private quote for one exact option.
  // This confirms eligibility once. The host must still cancel the screen on
  // withdrawal or at the deadline and persist its latest checkpoint.
  function accepts(task, quote, now) {
    if (
      !tick(now) ||
      now < clock ||
      !advance(now) ||
      !pending ||
      task !== pending ||
      now >= task.before
    )
      return false;
    try {
      if (
        !quote ||
        quote.forTask !== task ||
        quote.step !== latest ||
        quote.item !== item ||
        !Object.keys(scope).every((k) => quote[k] === scope[k]) ||
        quote.quantity !== 1 ||
        quote.available !== true ||
        !tick(quote.observedAt) ||
        quote.observedAt < task.at ||
        quote.observedAt > now ||
        quote.price !== task.price ||
        parse(quote.price) + parse(quote.extra) !== parse(quote.total) ||
        parse(quote.total) > cap
      )
        return false;
      stop();
      return true;
    } catch {
      return false;
    }
  }
  const watcher = Object.freeze({
    observe,
    accepts,
    stop,
    checkpoint,
    anchor: () => (track && !closed ? anchor : null),
  });
  activeWatches.set(watcher, (m, now) => {
    check(!closed && now >= clock && now < until && m.step > latest && registeredStep >= m.from);
    check(JSON.stringify(scope) === JSON.stringify(context(m.scope)));
    return track && anchor === m.step - 1;
  });
  return watcher;
}
function command(args) {
  const fs = require("node:fs"),
    path = require("node:path");
  function local(file, limit) {
    const st = fs.lstatSync(file);
    check(st.isFile() && st.size <= limit);
    return new TextDecoder("utf-8", { fatal: true }).decode(fs.readFileSync(file));
  }
  const base = path.resolve(__dirname, "../examples/twin/");
  const quick = args.length === 1 && args[0] === "demo";
  const flags = quick
    ? [
        "audit",
        path.join(base, "pricewindow.json"),
        ...["first", "second", "third"].map((x) => path.join(base, "pricewindow-" + x + ".csv")),
      ]
    : args;
  const [mode, profile, ...files] = flags;
  const byAnchor = mode === "since-audit" || mode === "since-export-approved";
  const byRange = mode === "range-audit" || mode === "range-export-approved";
  let anchor;
  if (byAnchor) {
    const raw = files.shift();
    anchor = Number(raw);
    check(tick(anchor) && String(anchor) === raw);
  }
  check(
    (byAnchor || byRange || ["audit", "stress", "export-approved"].includes(mode)) &&
      files.length >= 2 &&
      files.length <= 32,
  );
  const settings = JSON.parse(local(profile, 16384));
  let remaining = 64 * 1024 * 1024;
  const contents = files.map((file) => {
    const text = local(file, Math.min(remaining, 16 * 1024 * 1024));
    remaining -= Buffer.byteLength(text);
    return text;
  });
  if (mode === "stress") return JSON.stringify(stress(settings, contents), null, 2) + "\n";
  if (byRange) {
    check(settings.encoding === "gzip");
    const { body, manifest, commonBytes, fullBytes } = bundle(
      settings.scope,
      seriesFromShopify(settings, contents),
      true,
    );
    if (mode === "range-export-approved") return body;
    return (
      JSON.stringify(
        {
          manifest,
          commonBytes,
          fullBytes,
          minPrefixPer10000: minPrefixShare(manifest, commonBytes, fullBytes),
        },
        null,
        2,
      ) + "\n"
    );
  }
  const result = byAnchor
    ? since(settings.scope, seriesFromShopify(settings, contents), true, anchor, settings.encoding)
    : fromShopify(settings, contents);
  if (mode === "export-approved" || mode === "since-export-approved") return result.text;
  const { fullBytes, belowBytes, kind, pin } = result;
  return (
    JSON.stringify(
      {
        fullBytes,
        belowBytes,
        kind,
        pin,
        current: JSON.parse(result.full).prices.length,
        below: JSON.parse(result.below).prices.length,
        ...(byAnchor
          ? {
              anchor,
              sinceBytes: result.sinceBytes,
              since: JSON.parse(result.selected).prices.length,
            }
          : {}),
      },
      null,
      2,
    ) + "\n"
  );
}
if (require.main === module) {
  try {
    const output = command(process.argv.slice(2));
    check(!Buffer.isBuffer(output) || !process.stdout.isTTY);
    process.stdout.write(output);
  } catch {
    console.error(
      "공개 가능한 한 매장의 설정과 시간순 CSV를 확인하세요. node tools/pricewindow_agent.cjs demo",
    );
    process.exitCode = 1;
  }
}
module.exports = {
  build,
  since,
  bundle,
  requestHeaders,
  request,
  receive,
  fromShopify,
  stress,
  read,
  watch,
  command,
};
