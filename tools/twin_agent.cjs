"use strict";

// Local, in-memory rehearsal for one trusted shop and one registration export.
// A task means "check the exact cart now". No permission to notify or buy.
const { createHash } = require("node:crypto");
const Twin = require("./twin.js");
const WindowCap = require("./windowcap.js");
const Patience = require("./patience.js");
const Postage = require("./postage.js");
const Voucher = require("./voucher.js");
const check = (ok) => {
  if (!ok) throw new Error("매장, 요청 범위와 관측 시각을 확인하세요.");
};
const positive = (n) => Number.isSafeInteger(n) && n > 0;
const timestamp = (n) => Number.isSafeInteger(n) && n >= 0;

// The approved row numbers refer exclusively to this immutable initial export.
// Round-robin among eligible, unresolved rows, never among all shop products.
function queue(approved) {
  check(Array.isArray(approved) && positive(approved.length) && approved.length <= 50000);
  const pending = new Set();
  for (const id of approved) {
    check(positive(id) && id <= 50000 && !pending.has(id));
    pending.add(id);
  }
  function choose(lower, limit) {
    check(lower instanceof Set && positive(limit) && limit <= 50000);
    const picks = [];
    for (const id of pending) {
      if (lower.has(id)) picks.push(id);
      if (picks.length === limit) break;
    }
    for (const id of picks) {
      pending.delete(id);
      pending.add(id);
    }
    return picks;
  }
  function prioritize(lower, limit, previous) {
    const current = new Set(),
      fresh = new Set();
    for (const id of lower) (previous.has(id) ? current : fresh).add(id);
    const first = choose(fresh, limit);
    return first.length === limit ? first : first.concat(choose(current, limit - first.length));
  }
  function deadline(lower, limit, ends, now, nextIn, margin) {
    check(
      lower instanceof Set &&
        ends instanceof Map &&
        timestamp(now) &&
        positive(nextIn) &&
        timestamp(margin) &&
        positive(limit) &&
        limit <= 50000,
    );
    const due = [],
      later = [];
    for (const id of pending) {
      if (!lower.has(id)) continue;
      if (!ends.has(id)) {
        later.push(id);
        continue;
      }
      const end = ends.get(id);
      check(timestamp(end));
      const left = end - now - margin;
      if (left <= 0) continue;
      if (left <= nextIn) due.push(id);
      else later.push(id);
    }
    // Stable ties follow the session queue, including after restoration.
    due.sort((a, b) => ends.get(a) - ends.get(b));
    const selected = due.concat(later).slice(0, limit);
    for (const id of selected) {
      pending.delete(id);
      pending.add(id);
    }
    return selected;
  }
  return Object.freeze({
    deadline,
    choose,
    prioritize,
    list: () => [...pending],
    has: (id) => pending.has(id),
    remove: (id) => pending.delete(id),
    clear: () => pending.clear(),
  });
}

function bindBudget(currency, approved, budget) {
  if (budget === undefined) return null;
  const individual = Array.isArray(budget);
  const rows = individual ? budget : [budget];
  if (individual) check(rows.length === approved.length);
  const bounds = new Map(),
    ids = new Set(approved);
  for (const row of rows) {
    check(
      row &&
        typeof row === "object" &&
        !Array.isArray(row) &&
        Object.hasOwn(row, "ceiling") &&
        Object.keys(row).every(
          (key) => key === "ceiling" || key === "minFee" || (individual && key === "before"),
        ),
    );
    const rule = Patience.rule(currency, row);
    if (individual) {
      check(Object.hasOwn(row, "before") && ids.has(row.before) && !bounds.has(row.before));
      bounds.set(row.before, rule);
    } else for (const id of approved) bounds.set(id, rule);
  }
  return bounds;
}

function start(
  {
    store,
    currency,
    baseline,
    registeredAt,
    expiresAt,
    maxAge,
    approved,
    budget,
    country,
    coupon = false,
    priority = "rotation",
    nextIn,
    margin = 0,
  },
  saved,
) {
  check(typeof store === "string" && store.length <= 256 && store.trim() === store && store);
  check(
    timestamp(registeredAt) && timestamp(expiresAt) && registeredAt < expiresAt && positive(maxAge),
  );
  check(["rotation", "fresh", "unseen", "deadline", "guarded"].includes(priority));
  const guarded = priority === "guarded";
  const timed = priority === "deadline" || guarded;
  let disputed = false;
  const issued = new Map();
  if (timed) check(positive(nextIn) && nextIn <= 2592000 && timestamp(margin) && margin <= 2592000);
  let tasks = queue(approved);
  const bounds = bindBudget(currency, approved, budget);
  check(typeof coupon === "boolean");
  if (coupon) {
    check(country && bounds && !guarded);
    check([...bounds.values()].every((cap) => /^0(?:\.00)?$/.test(cap.minFee)));
  }
  if (country !== undefined)
    check(bounds && typeof country === "string" && /^[A-Z]{2}$/.test(country));
  const quotes = new Map();
  const initial = Twin.compare(baseline, baseline, currency);
  const valid = new Set(initial.rows.filter((r) => r.kind === "same").map((r) => r.before));
  check(approved.every((id) => valid.has(id)));
  let last = registeredAt,
    clock = registeredAt,
    ended = false;
  // Detect accidental mixing. Only restore the latest trusted host checkpoint.
  // This digest is not authentication or protection against rolling back a file.
  const binding = createHash("sha256")
    .update(
      JSON.stringify([
        "twin-1",
        store,
        currency,
        registeredAt,
        expiresAt,
        maxAge,
        priority,
        approved,
        ...(timed ? [nextIn, margin] : []),
        ...(country === undefined ? [] : ["country-1", country]),
        ...(coupon ? ["pair-1"] : []),
        ...(bounds
          ? ["caps-1", approved.map((id) => [bounds.get(id).ceiling, bounds.get(id).minFee])]
          : []),
      ]),
    )
    .update(baseline)
    .digest("hex");
  let previous = new Set();
  if (saved !== undefined) {
    check(
      saved &&
        saved.binding === binding &&
        timestamp(saved.clock) &&
        timestamp(saved.last) &&
        registeredAt <= saved.last &&
        saved.last <= saved.clock &&
        saved.last < expiresAt &&
        typeof saved.ended === "boolean" &&
        (saved.ended || saved.clock < expiresAt),
    );
    check(
      Array.isArray(saved.pending) &&
        Array.isArray(saved.previous) &&
        saved.pending.length <= approved.length &&
        saved.previous.length <= saved.pending.length &&
        saved.pending.every((id) => tasks.has(id)) &&
        (!saved.ended || saved.pending.length === 0),
    );
    if (guarded) {
      check(typeof saved.disputed === "boolean");
      disputed = saved.disputed;
    }
    if (saved.pending.length) tasks = queue(saved.pending);
    else tasks.clear();
    previous = new Set(saved.previous);
    check(previous.size === saved.previous.length && saved.previous.every((id) => tasks.has(id)));
    clock = saved.clock;
    last = saved.last;
    if (saved.ended) stop();
  }
  function checkpoint() {
    return {
      binding,
      clock,
      last,
      pending: tasks.list(),
      previous: [...previous],
      ended,
      ...(guarded ? { disputed } : {}),
    };
  }
  // Only the trusted host can provide a checkout response for this exact
  // returned task. Observe before removing it or checkpointing the session.
  function observeEnd(task, actual) {
    check(guarded && !ended && issued.has(task) && tasks.has(task.before) && positive(actual));
    const published = issued.get(task);
    issued.delete(task);
    if (published !== undefined && published !== actual) {
      disputed = true;
      quotes.delete(task);
    } else if (quotes.has(task)) {
      quotes.set(task, Math.min(task.checkBefore, actual - margin));
    }
    return disputed;
  }
  function remove(id) {
    previous.delete(id);
    bounds?.delete(id);
    return tasks.remove(id);
  }
  // The host binds the cart response to the original option and account.
  // A true result never removes a request or grants permission to display it.
  function accepts(task, quote, now) {
    if (!timestamp(now) || now < clock || ended) return false;
    clock = now;
    if (now >= expiresAt) stop();
    if (!quotes.has(task) || !tasks.has(task.before) || now >= quotes.get(task)) return false;
    return (
      !!quote &&
      quote.store === store &&
      (country === undefined || quote.country === country) &&
      quote.before === task.before &&
      timestamp(quote.observedAt) &&
      quote.observedAt >= task.issuedAt &&
      quote.observedAt <= now &&
      (coupon ? paired(task, quote) : bounds.get(task.before).verify(task.to, quote))
    );
  }
  // The host must supply both fresh totals for this option, address and
  // promotion in the same read. A single reduced sticker price cannot pass.
  function paired(task, q) {
    try {
      const { parse } = Patience.money(currency);
      const p = parse(task.to),
        d = parse(task.amount);
      const plain = parse(q.plainTotal),
        total = parse(q.total);
      return (
        q.currency === currency &&
        q.available === true &&
        q.quantity === 1 &&
        q.applied === true &&
        parse(q.price) === p &&
        parse(q.discount) === d &&
        plain === p + parse(q.plainExtra) &&
        total === p - d + parse(q.extra) &&
        plain === parse(task.plain) &&
        total === parse(task.expected) &&
        total < plain &&
        total <= parse(bounds.get(task.before).ceiling)
      );
    } catch {
      return false;
    }
  }
  function stop() {
    issued.clear();
    bounds?.clear();
    quotes.clear();
    previous.clear();
    tasks.clear();
    baseline = null;
    ended = true;
  }
  // A fee valid for one read cannot freeze out a later free-shipping event.
  // The trusted host joins shop options to registration rows locally.
  function currentFees(fees, observedAt) {
    const valid = new Map();
    if (fees === undefined) return valid;
    check(
      bounds &&
        fees &&
        fees.store === store &&
        fees.currency === currency &&
        fees.confirmed === true &&
        fees.observedAt === observedAt &&
        Array.isArray(fees.rows) &&
        fees.rows.length <= 50000,
    );
    for (const row of fees.rows) {
      check(
        row &&
          bounds.has(row.before) &&
          !valid.has(row.before) &&
          typeof row.price === "string" &&
          typeof row.minFee === "string",
      );
      valid.set(row.before, row);
    }
    return valid;
  }
  function plan({
    store: source,
    currency: unit,
    observedAt,
    now,
    current,
    limit,
    schedule,
    fees,
    postage,
    voucher,
  }) {
    check(source === store && unit === currency && timestamp(now) && now >= clock);
    clock = now;
    if (ended || now >= expiresAt) {
      stop();
      return [];
    }
    check(timestamp(observedAt) && observedAt <= now && observedAt > registeredAt);
    if (observedAt < last || now - observedAt > maxAge) return [];
    // Second-resolution ties could be withdrawals. Require a strictly newer
    // complete snapshot to issue another pair, even after a malformed edit.
    if (coupon) quotes.clear();
    if (observedAt === last) return [];
    check(coupon || voucher === undefined);
    if (coupon) {
      last = observedAt;
      check(schedule === undefined && fees === undefined && postage === undefined);
      if (voucher !== undefined) {
        check(
          voucher &&
            voucher.store === store &&
            voucher.country === country &&
            voucher.currency === currency &&
            voucher.observedAt === observedAt &&
            voucher.confirmed === true &&
            ["before", "after"].includes(voucher.basis) &&
            timestamp(voucher.start) &&
            positive(voucher.end) &&
            voucher.start < voucher.end &&
            Object.keys(voucher).every((k) =>
              [
                "store",
                "country",
                "currency",
                "confirmed",
                "observedAt",
                "start",
                "end",
                "amount",
                "threshold",
                "fee",
                "basis",
              ].includes(k),
            ),
        );
        const { parse } = Patience.money(currency);
        check(
          parse(voucher.amount) > 0n && parse(voucher.fee) >= 0n && parse(voucher.threshold) > 0n,
        );
      }
    }
    if (schedule !== undefined) {
      check(
        timed &&
          schedule &&
          schedule.store === store &&
          schedule.currency === currency &&
          schedule.observedAt === observedAt &&
          schedule.confirmed === true,
      );
    }
    let compared;
    if (postage !== undefined) {
      check(
        country &&
          fees === undefined &&
          schedule === undefined &&
          postage &&
          postage.store === store &&
          postage.currency === currency &&
          postage.country === country &&
          postage.confirmed === true &&
          postage.observedAt === observedAt,
      );
      if (!disputed)
        compared = Postage.join(baseline, current, currency, {
          country,
          at: observedAt,
          kind: postage.kind,
          feed: postage.text,
          confirmed: true,
        });
    }
    if (!compared && schedule !== undefined && !disputed)
      compared = WindowCap.join(
        baseline,
        current,
        currency,
        schedule.text,
        schedule.kind,
        observedAt,
      );
    const {
      rows,
      priorities = [],
      costs: linked = [],
    } = compared ?? Twin.compare(baseline, current, currency, null, null, coupon);
    const ends = new Map(priorities.map((r) => [r.before, r.end]));
    const costs = currentFees(fees, observedAt);
    for (const row of linked) if (tasks.has(row.before)) costs.set(row.before, row);
    const matches = new Map();
    for (const r of rows) {
      if (coupon) {
        if (
          !voucher ||
          !r.regular ||
          !tasks.has(r.before) ||
          voucher.start > observedAt ||
          now >= voucher.end - (timed ? margin : 0)
        )
          continue;
        const { parse } = Patience.money(currency);
        if (parse(voucher.amount) > parse(r.to)) continue;
        const terms = Voucher.quote({
          ...voucher,
          price: r.to,
          ceiling: bounds.get(r.before).ceiling,
        });
        if (!terms[voucher.basis + "Hit"]) continue;
        matches.set(r.before, {
          ...r,
          kind: "coupon",
          amount: voucher.amount,
          plain: terms.plain,
          expected: terms[voucher.basis],
        });
        ends.set(r.before, voucher.end);
        continue;
      }
      if ((r.kind !== "sale" && r.kind !== "drop") || !tasks.has(r.before)) continue;
      if (bounds) {
        const floor = costs.get(r.before);
        const cap = bounds.get(r.before);
        if (floor && floor.price === r.to) {
          if (!cap.permitsAt(r.to, floor.minFee)) continue;
        } else if (!cap.permits(r.to)) continue;
      }
      matches.set(r.before, r);
    }
    const eligible = new Set(matches.keys());
    const selected = timed
      ? tasks.deadline(eligible, limit, ends, now, nextIn, margin)
      : priority === "fresh" || priority === "unseen"
        ? tasks.prioritize(eligible, limit, previous)
        : tasks.choose(eligible, limit);
    if (priority === "unseen") {
      // Remember all observed candidates, including those that did not fit.
      for (const id of eligible) previous.add(id);
    } else previous = eligible;
    last = observedAt;
    issued.clear();
    quotes.clear();
    const result = selected.map((id) => ({
      ...matches.get(id),
      observedAt,
      ...(bounds ? { issuedAt: now } : {}),
      checkBefore: Math.min(
        expiresAt,
        observedAt + maxAge + 1,
        ends.has(id) ? ends.get(id) - (timed ? margin : 0) : expiresAt,
      ),
    }));
    if (guarded) for (const task of result) issued.set(Object.freeze(task), ends.get(task.before));
    if (bounds) for (const task of result) quotes.set(Object.freeze(task), task.checkBefore);
    return result;
  }
  return Object.freeze({ plan, remove, stop, checkpoint, observeEnd, accepts });
}

module.exports = Object.freeze({ start, queue });

if (require.main === module) {
  const fs = require("node:fs"),
    path = require("node:path");
  const decoder = new TextDecoder("utf-8", { fatal: true });
  function read(file) {
    const stat = fs.statSync(file);
    check(stat.isFile() && stat.size <= 16 * 1024 * 1024);
    return decoder.decode(fs.readFileSync(file));
  }
  try {
    const [action, currency, before, after] = process.argv.slice(2);
    const sample = (name) => read(path.join(__dirname, "../examples/twin/", name + ".csv"));
    if (action === "voucher" && process.argv.length === 3) {
      const scope = { store: "demo", currency: "KRW", country: "KR" };
      const current = sample("before").replace("119000", "101000");
      const config = {
        ...scope,
        baseline: current,
        registeredAt: 0,
        expiresAt: 100,
        maxAge: 10,
        approved: [1],
        coupon: true,
        budget: { ceiling: "100000" },
      };
      const snapshot = (now, amount) => ({
        ...scope,
        now,
        observedAt: now,
        current,
        limit: 1,
        ...(amount
          ? {
              voucher: {
                ...scope,
                confirmed: true,
                observedAt: now,
                start: 2,
                end: 30,
                fee: "3000",
                threshold: "100000",
                basis: "after",
                amount,
              },
            }
          : {}),
      });
      const first = start(config);
      const original = first.plan(snapshot(2, "2000"));
      const agent = start(config, JSON.parse(JSON.stringify(first.checkpoint())));
      const [task] = agent.plan(snapshot(4, "1000"));
      const pair = {
        ...scope,
        before: 1,
        observedAt: 5,
        available: true,
        quantity: 1,
        price: "101000",
        applied: true,
        discount: "1000",
        plainExtra: "0",
        plainTotal: "101000",
        extra: "0",
        total: "100000",
      };
      const accepted = agent.accepts(task, pair, 5);
      agent.plan(snapshot(6));
      console.log(
        JSON.stringify(
          {
            original: original.length,
            smaller: task.expected,
            accepted,
            withdrawn: agent.accepts(task, pair, 6),
          },
          null,
          2,
        ),
      );
      agent.stop();
    } else if (action === "postage" && process.argv.length === 3) {
      const scope = { store: "demo", currency: "KRW", country: "KR" };
      const at = 1798329600;
      const config = {
        ...scope,
        baseline: sample("before"),
        registeredAt: at - 3600,
        expiresAt: at + 7200,
        maxAge: 30,
        priority: "guarded",
        nextIn: 600,
        approved: [1, 2, 3],
        budget: { ceiling: "101500" },
      };
      const text = read(path.join(__dirname, "../examples/twin/postage.tsv"));
      const snapshot = (t) => ({
        ...scope,
        current: sample("after"),
        now: t,
        observedAt: t,
        limit: 1,
        postage: { ...scope, kind: "tsv", observedAt: t, confirmed: true, text },
      });
      const watch = start(config);
      const first = snapshot(at);
      first.postage.text = text.replaceAll("KR:99500 KRW", "KR:120000 KRW");
      const initial = watch.plan(first);
      const restored = start(config, JSON.parse(JSON.stringify(watch.checkpoint())));
      const [task] = restored.plan(snapshot(at + 5));
      const quote = {
        ...scope,
        before: 1,
        observedAt: at + 6,
        quantity: 1,
        price: "99500",
        extra: "0",
        total: "99500",
        available: true,
      };
      restored.observeEnd(task, at + 7200);
      const accepted = restored.accepts(task, quote, at + 7);
      restored.remove(task.before);
      console.log(
        JSON.stringify(
          {
            initial: initial.length,
            after: task.before,
            accepted,
            duplicate: restored.accepts(task, quote, at + 7),
          },
          null,
          2,
        ),
      );
      watch.stop();
      restored.stop();
    } else if (action === "personal" && process.argv.length === 3) {
      const scope = { store: "demo", currency: "KRW" };
      const session = start({
        ...scope,
        baseline: sample("before"),
        registeredAt: 0,
        expiresAt: 180,
        maxAge: 30,
        approved: [1, 2, 3],
        priority: "unseen",
        budget: { ceiling: "101500", minFee: "2500" },
      });
      const [task] = session.plan({
        ...scope,
        current: sample("after"),
        observedAt: 60,
        now: 62,
        limit: 1,
      });
      const quote = {
        ...scope,
        before: task.before,
        observedAt: 63,
        currency: "KRW",
        quantity: 1,
        available: true,
        price: "99000",
        extra: "2500",
        total: "101500",
      };
      console.log(
        JSON.stringify(
          {
            before: task.before,
            atLimit: session.accepts(task, quote, 63),
            oneMore: session.accepts(task, { ...quote, extra: "2501", total: "101501" }, 63),
          },
          null,
          2,
        ),
      );
      session.stop();
    } else if (action === "deadlines" && process.argv.length === 3) {
      const now = 1798329600,
        scope = { store: "demo", currency: "KRW" };
      const config = {
        ...scope,
        baseline: sample("before"),
        registeredAt: now - 7200,
        expiresAt: now + 10800,
        maxAge: 1200,
        approved: [1, 2, 3],
      };
      const snapshot = { ...scope, current: sample("after"), observedAt: now, now, limit: 1 };
      const schedule = {
        ...scope,
        observedAt: now,
        kind: "csv",
        text: sample("merchant"),
        confirmed: true,
      };
      const first = start(config).plan(snapshot);
      const guarded = { ...config, priority: "guarded", nextIn: 900, margin: 30 };
      const session = start(guarded);
      const ordered = session.plan({ ...snapshot, schedule });
      // Rehearse a conflicting checkout deadline for the same approved row.
      const disputed = session.observeEnd(ordered[0], now + 5400);
      session.remove(ordered[0].before);
      const restored = start(guarded, JSON.parse(JSON.stringify(session.checkpoint())));
      console.log(
        JSON.stringify(
          {
            rotation: first,
            deadline: ordered,
            conflictAfterRestart: disputed && restored.checkpoint().disputed,
          },
          null,
          2,
        ),
      );
    } else if (action === "demo" && process.argv.length === 3) {
      const scope = { store: "demo", currency: "KRW" };
      const session = start({
        ...scope,
        baseline: sample("before"),
        registeredAt: 0,
        expiresAt: 180,
        maxAge: 30,
        approved: [1, 2, 3],
      });
      const next = { ...scope, current: sample("after"), now: 62, observedAt: 60, limit: 1 };
      const first = session.plan(next);
      const repeat = session.plan(next);
      session.remove(first[0].before);
      const second = session.plan({ ...next, now: 120, observedAt: 120 });
      session.stop();
      console.log(JSON.stringify({ first, repeat, second }, null, 2));
    } else if (action === "summary" && process.argv.length === 6) {
      console.log(JSON.stringify(Twin.compare(read(before), read(after), currency).summary, null, 2));
    } else throw new Error();
  } catch {
    console.error(
      "node tools/twin_agent.cjs demo\nnode tools/twin_agent.cjs personal\nnode tools/twin_agent.cjs postage\nnode tools/twin_agent.cjs voucher\nnode tools/twin_agent.cjs deadlines\nnode tools/twin_agent.cjs summary KRW before.csv after.csv\n파일 형식과 통화를 확인하세요.",
    );
    process.exitCode = 1;
  }
}
