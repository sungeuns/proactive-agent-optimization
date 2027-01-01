"use strict";

// Single product, market, fixed shipping terms and a public set of mutually
// exclusive fixed coupons. All times are integer seconds, ends are exclusive.
const RelayTime = (() => {
  const budget = typeof module === "undefined" ? Patience : require("./patience.js");
  const check = (ok) => {
    if (!ok) throw new Error("동일 상품의 공개 쿠폰, 금액, 시간과 확인 여유를 확인하세요.");
  };
  const time = (n) => Number.isSafeInteger(n) && n >= 0;
  const clean = (v, keys) =>
    v &&
    typeof v === "object" &&
    !Array.isArray(v) &&
    Object.keys(v).length === keys.length &&
    keys.every((k) => Object.hasOwn(v, k));
  const identifier = (s) => typeof s === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,49}$/.test(s);
  const settings = ["currency", "price", "fee", "threshold", "basis", "reserve"];
  function terms(options) {
    const { currency, price, fee, threshold, basis, reserve } = options;
    const { parse, print } = budget.money(currency);
    const p = parse(price),
      f = parse(fee),
      t = parse(threshold);
    check(p > 0n && t > 0n && ["before", "after"].includes(basis) && time(reserve));
    const plain = p + (p < t ? f : 0n);
    // Totals need to survive a round trip through the same currency parser.
    check(parse(print(plain)) === plain);
    const total = (amount) => {
      const d = parse(amount);
      check(d > 0n && d <= p);
      return p - d + ((basis === "before" ? p : p - d) < t ? f : 0n);
    };
    return { parse, print, plain, total, reserve };
  }
  const ahead = (a, b) =>
    a.cost !== b.cost
      ? a.cost < b.cost
      : a.expires !== b.expires
        ? a.expires > b.expires
        : a.id < b.id;
  function candidates(rows, backup) {
    const events = new Map();
    for (const r of rows) {
      if (!events.has(r.start)) events.set(r.start, []);
      events.get(r.start).push(r);
      if (!events.has(r.end)) events.set(r.end, []);
    }
    const times = [...events.keys()].sort((a, b) => a - b);
    const live = [],
      windows = [],
      alternatives = [];
    function push(row) {
      let i = live.length;
      while (i > 0) {
        const parent = (i - 1) >> 1;
        if (!ahead(row, live[parent])) break;
        live[i] = live[parent];
        i = parent;
      }
      live[i] = row;
    }
    function pop() {
      const root = live[0],
        tail = live.pop();
      if (live.length) {
        let i = 0;
        while (i * 2 + 1 < live.length) {
          let child = i * 2 + 1;
          if (child + 1 < live.length && ahead(live[child + 1], live[child])) child++;
          if (!ahead(live[child], tail)) break;
          live[i] = live[child];
          i = child;
        }
        live[i] = tail;
      }
      return root;
    }
    // Expired entries below the cheapest are removed when they reach the root.
    function append(list, start, end) {
      while (live.length && live[0].end <= start) pop();
      if (!live.length) return;
      const { id, amount, total, expires } = live[0];
      const last = list.at(-1);
      if (last && last.id === id && last.end === start) last.end = end;
      else list.push({ id, amount, total, start, end, expires });
    }
    for (let j = 0; j < times.length - 1; j++) {
      const start = times[j],
        end = times[j + 1];
      for (const row of events.get(start)) push(row);
      append(windows, start, end);
      if (backup && live.length) {
        const best = pop();
        append(alternatives, start, end);
        push(best);
      }
    }
    return { windows, alternatives };
  }
  function index(options, windows) {
    const { parse, print, plain, reserve } = terms(options);
    const n = windows.length;
    const size = 2 ** Math.ceil(Math.log2(Math.max(1, n)));
    const tree = Array(size * 2).fill(plain);
    for (let i = 0; i < n; i++) {
      Object.freeze(windows[i]);
      tree[size + i] = parse(windows[i].total);
    }
    Object.freeze(windows);
    for (let i = size - 1; i > 0; i--)
      tree[i] = tree[i * 2] < tree[i * 2 + 1] ? tree[i * 2] : tree[i * 2 + 1];
    function next({ ready, until, ceiling, exclude }) {
      const cap = parse(ceiling);
      check(time(ready) && time(until) && cap > 0n);
      const stop = until - reserve;
      if (!n || ready >= stop) return null;
      function first(node, a, b) {
        if (
          a >= n ||
          windows[a].start >= stop ||
          windows[Math.min(b, n) - 1].end <= ready ||
          tree[node] > cap
        )
          return null;
        if (b - a === 1) {
          const { id, amount, total, start, expires } = windows[a];
          if (exclude !== undefined && id.toLowerCase() === exclude.toLowerCase()) return null;
          return Object.freeze({ at: Math.max(ready, start), id, amount, total, expires });
        }
        const m = (a + b) >> 1;
        return first(node * 2, a, m) ?? first(node * 2 + 1, m, b);
      }
      return first(1, 0, size);
    }
    return Object.freeze({ plain: print(plain), windows, next });
  }
  function schedule(options, { windows, alternatives }, backup) {
    const primary = index(options, windows),
      secondary = backup ? index(options, alternatives) : null;
    function next(query) {
      check(query && (query.exclude === undefined || (backup && identifier(query.exclude))));
      const first = primary.next(query);
      if (query.exclude === undefined) return first;
      const other = secondary.next(query);
      return other && (!first || other.at < first.at) ? other : first;
    }
    return Object.freeze({
      ...primary,
      next,
      ...(backup ? { alternatives: secondary.windows } : {}),
    });
  }
  function compile(options, backup = false) {
    check(typeof backup === "boolean");
    check(clean(options, [...settings, "offers"]));
    const { offers } = options;
    check(Array.isArray(offers) && offers.length <= 50000);
    const { parse, print, plain, total, reserve } = terms(options);
    const seen = new Set(),
      rows = [];
    for (const offer of offers) {
      check(clean(offer, ["id", "amount", "start", "end"]));
      const { id, amount, start, end } = offer;
      check(identifier(id) && !seen.has(id.toLowerCase()) && time(start) && time(end) && start < end);
      seen.add(id.toLowerCase());
      const cost = total(amount);
      if (cost >= plain || end - reserve <= start) continue;
      rows.push({
        id,
        amount: print(parse(amount)),
        cost,
        total: print(cost),
        start,
        end: end - reserve,
        expires: end,
      });
    }
    return schedule(options, candidates(rows, backup), backup);
  }

  // This file contains only public scope and derived intervals. It has no
  // shopper budgets, local watch identifiers, addresses or redemption codes.
  const header = ["store", "product", "country", "revision", "observedAt", ...settings];
  function scope(info) {
    check(
      clean(info, header) &&
        identifier(info.store) &&
        identifier(info.product) &&
        typeof info.country === "string" &&
        /^[A-Z]{2}$/.test(info.country) &&
        time(info.revision) &&
        info.revision > 0 &&
        time(info.observedAt),
    );
  }
  function publish(info, offers, confirmed, backup = false) {
    check(confirmed === true);
    scope(info);
    const table = compile(
      { ...Object.fromEntries(settings.map((k) => [k, info[k]])), offers },
      backup,
    );
    const pack = (rows) => rows.map((r) => [r.start, r.end, r.id, r.amount, r.expires]);
    const text = JSON.stringify({
      version: 1,
      info: Object.fromEntries(header.map((k) => [k, info[k]])),
      slots: pack(table.windows),
      ...(backup ? { second: pack(table.alternatives) } : {}),
    });
    check(text.length <= 25165824);
    return text;
  }
  const parsed = new WeakMap();
  function read(text, expected) {
    check(typeof text === "string" && text.length <= 25165824);
    // Require canonical JSON. Duplicate keys or extra private fields fail closed.
    const v = JSON.parse(text);
    const backup = v != null && Object.hasOwn(v, "second");
    check(
      JSON.stringify(v) === text &&
        clean(v, ["version", "info", "slots", ...(backup ? ["second"] : [])]) &&
        v.version === 1,
    );
    scope(v.info);
    check(
      clean(expected, ["store", "product", "country", "currency", "reserve"]) &&
        Object.keys(expected).every((k) => expected[k] === v.info[k]),
    );
    const { parse, print, plain, total, reserve } = terms(v.info);
    const known = new Map();
    function unpack(slots) {
      check(Array.isArray(slots) && slots.length <= 99999);
      const windows = [];
      for (const tuple of slots) {
        check(Array.isArray(tuple) && tuple.length === 5);
        const [start, end, id, amount, expires] = tuple;
        const previous = windows.at(-1);
        check(
          time(start) &&
            time(end) &&
            time(expires) &&
            start < end &&
            end <= expires - reserve &&
            identifier(id),
        );
        check(!previous || previous.end <= start);
        const cost = total(amount);
        check(cost < plain && print(parse(amount)) === amount);
        const key = id.toLowerCase(),
          signature = JSON.stringify([id, amount, expires]);
        check(!known.has(key) || known.get(key) === signature);
        known.set(key, signature);
        windows.push({ start, end, id, amount, total: print(cost), expires });
      }
      return windows;
    }
    const windows = unpack(v.slots),
      alternatives = backup ? unpack(v.second) : [];
    // A coupon that already appeared cannot disappear early or be
    // outranked by a more expensive active coupon. Reconstruct both ranks
    // from the earliest visible start. Entirely omitted offers still require
    // a trusted complete source and explicit approval from the publisher.
    const visible = new Map();
    for (const list of [windows, alternatives])
      for (const row of list) {
        const old = visible.get(row.id);
        if (!old || old.start > row.start)
          visible.set(row.id, { ...row, cost: parse(row.total), end: row.expires - reserve });
      }
    check(visible.size <= 50000);
    const checked = candidates([...visible.values()], backup);
    function same(a, b) {
      return (
        a.length === b.length &&
        a.every((r, i) => r.start === b[i].start && r.end === b[i].end && r.id === b[i].id)
      );
    }
    check(same(checked.windows, windows) && same(checked.alternatives, alternatives));
    const table = Object.freeze({
      ...schedule(v.info, { windows, alternatives }, backup),
      info: Object.freeze(v.info),
    });
    parsed.set(table, text);
    return table;
  }

  // One approved local request. Only the already-public immutable schedule
  // may be reused. Never send the private query or a cart to another agent.
  function watch(
    { scope: source, approved, ready, until, ceiling, maxAge, exclude, localId },
    saved,
    cached,
  ) {
    const keys = ["store", "product", "country", "currency", "reserve"];
    check(
      approved === true &&
        clean(source, keys) &&
        time(ready) &&
        time(until) &&
        until > ready &&
        time(maxAge) &&
        (exclude === undefined || identifier(exclude)),
    );
    const target = { ...source };
    const { parse } = budget.money(target.currency);
    check(parse(ceiling) > 0n);
    let latest = null,
      revision = 0,
      clock = 0,
      issued = null,
      lastIssued = null,
      ended = false,
      observed = 0;
    function stop() {
      ended = true;
      issued = null;
      latest = null;
    }
    function advance(now) {
      check(time(now) && now >= clock);
      clock = now;
      if (now >= until) stop();
      return !ended;
    }
    function load(table, now) {
      if (!advance(now)) return false;
      check(parsed.has(table) && keys.every((k) => target[k] === table.info[k]));
      const info = table.info;
      if (info.revision < revision) return false;
      if (info.revision === revision) {
        if (latest && parsed.get(table) !== parsed.get(latest)) issued = latest = null;
        return false;
      }
      issued = latest = null;
      lastIssued = null;
      revision = info.revision;
      check(
        info.observedAt >= observed && info.observedAt <= now && (!exclude || table.alternatives),
      );
      observed = info.observedAt;
      latest = table;
      return true;
    }
    function plan(now) {
      if (!advance(now) || !latest || now - observed > maxAge) return null;
      const pick = latest.next({ ready: Math.max(now, ready), until, ceiling, exclude });
      return pick && pick.at - observed <= maxAge ? pick : null;
    }
    function issue(now) {
      const pick = plan(now);
      if (!pick || pick.at !== now) return null;
      if (lastIssued === now) return null;
      lastIssued = now;
      issued = Object.freeze({ ...pick, revision });
      return issued;
    }
    // No display permission. Both guest checks must belong to this task,
    // same selected option, quantity and destination in the host's session.
    function accepts(task, pair, now) {
      if (
        !time(now) ||
        now < clock ||
        !advance(now) ||
        !issued ||
        task !== issued ||
        now >= task.expires ||
        now - observed > maxAge
      )
        return false;
      try {
        if (
          !pair ||
          pair.forTask !== task ||
          !["store", "product", "currency", "country"].every((k) => pair[k] === target[k]) ||
          pair.revision !== revision ||
          pair.id !== task.id ||
          pair.applied !== true ||
          pair.available !== true ||
          pair.quantity !== 1 ||
          !time(pair.observedAt) ||
          pair.observedAt < task.at ||
          pair.observedAt > now
        )
          return false;
        const price = parse(pair.price),
          discount = parse(pair.discount);
        const valid =
          price === parse(latest.info.price) &&
          discount === parse(task.amount) &&
          price + parse(pair.plainExtra) === parse(pair.plainTotal) &&
          pair.plainTotal === latest.plain &&
          price - discount + parse(pair.extra) === parse(pair.total) &&
          pair.total === task.total;
        if (valid) stop();
        return valid;
      } catch {
        return false;
      }
    }
    // The trusted host saves the latest checkpoint atomically, separately
    // from the cached public table. Hashes only catch accidental mixups.
    function digest(value) {
      check(typeof module !== "undefined" && identifier(localId));
      return require("node:crypto").createHash("sha256").update(value).digest("hex");
    }
    function binding(state) {
      return digest(
        JSON.stringify([
          "relay-1",
          localId,
          ...keys.map((k) => target[k]),
          ready,
          until,
          ceiling,
          maxAge,
          exclude,
          state,
        ]),
      );
    }
    function checkpoint() {
      const state = [
        clock,
        observed,
        revision,
        ended,
        lastIssued,
        latest ? digest(parsed.get(latest)) : null,
      ];
      return { state, binding: binding(state) };
    }
    if (saved !== undefined) {
      check(
        clean(saved, ["state", "binding"]) &&
          Array.isArray(saved.state) &&
          saved.state.length === 6 &&
          binding(saved.state) === saved.binding,
      );
      const [tick, from, rev, closed, last, sourceDigest] = saved.state;
      check(
        time(tick) &&
          time(from) &&
          from <= tick &&
          time(rev) &&
          typeof closed === "boolean" &&
          (closed || tick < until) &&
          (last === null || (time(last) && last <= tick)),
      );
      clock = tick;
      observed = from;
      revision = rev;
      lastIssued = last;
      if (closed) stop();
      else if (sourceDigest !== null) {
        check(parsed.has(cached) && digest(parsed.get(cached)) === sourceDigest);
        latest = cached;
      }
    }
    return Object.freeze({ load, plan, issue, accepts, stop, checkpoint });
  }
  return Object.freeze({ compile, publish, read, watch });
})();
if (typeof module !== "undefined") module.exports = RelayTime;
