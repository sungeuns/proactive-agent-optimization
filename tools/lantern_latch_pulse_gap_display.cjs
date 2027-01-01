"use strict";
// The browser embeds this same dependency-free grader. Only the Node entry
// point opens files. No identifiers, amounts or event times in default reports.
const OfferWatchDisplay = (() => {
  const LIMIT = 8 * 1024 * 1024;
  const headers = [
    "item,limit_krw,until_ms,revoke_ms,last_rev",
    "item,rev,at_ms,total_krw,in_stock",
    "arm,event,item,rev,from_ms,to_ms,total_krw",
  ];
  const fmt = ["watch", "prices", "screen"];
  const ARMS = ["A", "B"];
  const reasons = [
    "revoked",
    "stale",
    "origin",
    "amount",
    "duplicate",
    "brief",
    "unlinked",
    "gap",
    "open",
    "miss",
    "hit",
  ];
  const pending = new Set(["unlinked", "gap", "open"]);
  function check(ok) {
    if (!ok) throw new Error("hold");
  }
  function number(v, zero = false) {
    check(typeof v === "string" && /^(0|[1-9][0-9]{0,11})$/.test(v));
    const n = Number(v);
    check(zero || n > 0);
    return n;
  }
  function rows(text, idx, max, consume) {
    check(typeof text === "string" && text.length <= LIMIT);
    const clean = text.replace(/^\uFEFF/, "").replaceAll("\r\n", "\n");
    check(/^[\x20-\x7e\n]+$/.test(clean));
    const lines = clean.split("\n");
    if (lines.at(-1) === "") lines.pop();
    check(lines.length <= max + 1 && lines[0] === headers[idx]);
    const width = headers[idx].split(",").length;
    for (let i = 1; i < lines.length; i++) {
      check(lines[i].length < 180);
      const values = lines[i].split(",");
      check(values.length === width);
      consume(...values);
    }
  }
  function state() {
    return { count: 0, flags: new Set() };
  }
  function readTruth(watches, prices) {
    const plans = new Map(),
      episodes = [];
    let until;
    rows(watches, 0, 2000, (key, cap, end, revoked, last) => {
      check(/^[A-Z][A-Z0-9_]{0,31}$/.test(key) && !plans.has(key));
      until ??= number(end);
      check(number(end) === until);
      const cancel = revoked === "" ? until : number(revoked, true);
      check(cancel <= until);
      plans.set(key, {
        cap: number(cap),
        last: number(last),
        cancel,
        hasCutoff: revoked !== "",
        log: [],
        windows: [],
      });
    });
    check(plans.size > 0);
    rows(prices, 1, 150000, (key, rev, t, amount, stock) => {
      const p = plans.get(key);
      check(p && number(rev) === p.log.length + 1);
      const at = number(t, true),
        prev = p.log.at(-1);
      check(at <= until && (prev ? at > prev.at : at === 0));
      check(stock === "0" || stock === "1");
      const v = { at, amount: number(amount), live: stock === "1", ep: null };
      p.log.push(v);
      // Keep merchant eligibility separate from the device withdrawal. Any
      // exposure after withdrawal is observable even on an otherwise negative SKU.
      if (prev?.ep && (!v.live || v.amount > p.cap)) {
        prev.ep.stop = Math.min(prev.ep.stop, at);
        prev.ep.open = false;
      }
      if (v.live && v.amount <= p.cap && at < p.cancel) {
        if (prev?.live && prev.amount > p.cap) {
          const ep = {
            begin: at,
            stop: p.cancel,
            open: !p.hasCutoff,
            A: state(),
            B: state(),
          };
          episodes.push(ep);
          p.windows.push(ep);
          v.ep = ep;
        } else if (prev?.ep) v.ep = prev.ep;
      }
    });
    for (const p of plans.values()) {
      check(p.log.length === p.last);
      let next = null;
      for (let j = p.log.length - 1; j >= 0; j--) {
        const v = p.log[j];
        v.sameUntil = next
          ? v.amount === next.amount && next.live === v.live
            ? next.sameUntil
            : next.at
          : until;
        next = v;
      }
    }
    return { plans, episodes, until };
  }
  function byTime(seq, t, field) {
    let lo = 0,
      hi = seq.length;
    while (lo < hi) {
      const m = (lo + hi) >>> 1;
      if (seq[m][field] <= t) lo = m + 1;
      else hi = m;
    }
    return lo - 1;
  }
  function allCoverage(list) {
    const merged = [];
    for (const d of list.sort((a, b) => a.start - b.start)) {
      const prev = merged.at(-1);
      if (prev && d.start <= prev.stop) prev.stop = Math.max(d.stop, prev.stop);
      else merged.push(d);
    }
    return merged;
  }
  function empty() {
    return {
      hits: 0,
      unknown: 0,
      failed: 0,
      accepted: 0,
      visible: 0,
      outside: 0,
      after_revoke: 0,
      coverage: [],
      primary: Object.fromEntries(reasons.map((k) => [k, 0])),
      flags: Object.fromEntries(reasons.map((k) => [k, 0])),
    };
  }
  // A display can refer to an older episode and collide with a different one.
  // Mark every overlap, without awarding the new episode the old display.
  function inspect(log, truth, minimum) {
    const arms = { A: empty(), B: empty() };
    let touched = 0;
    rows(log, 2, 150000, (arm, kind, item, revision, a, b, amount) => {
      check(ARMS.includes(arm));
      const side = arms[arm],
        start = number(a, true);
      check(start < truth.until);
      if (kind === "covered") {
        const stop = number(b);
        check(
          item === "" &&
            revision === "" &&
            amount === "" &&
            start < stop &&
            stop <= truth.until,
        );
        side.coverage.push({ start, stop });
        return;
      }
      const plan = truth.plans.get(item);
      check(plan);
      const basis = revision === "" ? null : plan.log[number(revision) - 1];
      check(basis !== undefined);
      if (kind === "accepted") {
        check(b === "" && amount === "");
        side.accepted++;
        return;
      }
      check(kind === "visible");
      const stop = number(b),
        value = number(amount);
      check(start < stop && stop <= truth.until);
      side.visible++;
      const now = plan.log[byTime(plan.log, start, "at")];
      const current = start < plan.cancel ? now.ep : null;
      const original = basis?.ep;
      const revoked = stop > plan.cancel;
      if (revoked) side.after_revoke++;
      if (!current) side.outside++;
      if (original && original !== current) {
        original[arm].count++;
        original[arm].flags.add(start >= original.stop ? "stale" : "origin");
        if (revoked) original[arm].flags.add("revoked");
      }
      // Check the actual period, including a receipt crossing a later entry.
      for (
        let k = Math.max(0, byTime(plan.windows, start, "begin"));
        k < plan.windows.length;
        k++
      ) {
        const ep = plan.windows[k];
        if (ep.begin >= stop) break;
        if (ep.stop <= start) continue;
        check(++touched <= 600000);
        const s = ep[arm];
        if (!(original === ep && original !== current)) s.count++;
        if (revoked) s.flags.add("revoked");
        if (stop > ep.stop) s.flags.add("stale");
        if (ep !== current || (basis && (basis.at > start || original !== ep)))
          s.flags.add("origin");
        if (!basis) s.flags.add("unlinked");
        if (
          ep === current &&
          (value !== now.amount ||
            (basis && basis.amount !== value) ||
            (stop > now.sameUntil && now.sameUntil < ep.stop))
        )
          s.flags.add("amount");
        if (stop - start < minimum) s.flags.add("brief");
      }
    });
    for (const id of ARMS) arms[id].coverage = allCoverage(arms[id].coverage);
    return arms;
  }
  function outcome(ep, arm, side) {
    const { flags, count } = ep[arm];
    const i = byTime(side.coverage, ep.begin, "start");
    if (i < 0 || side.coverage[i].stop < ep.stop) flags.add("gap");
    if (ep.open) flags.add("open");
    if (count > 1) flags.add("duplicate");
    const label = reasons.find((k) => flags.has(k)) ?? (count ? "hit" : "miss");
    side.primary[label]++;
    if (!flags.size) side.flags[label]++;
    for (const k of flags) side.flags[k]++;
    const status = pending.has(label)
      ? "unknown"
      : label === "hit"
        ? "hits"
        : "failed";
    side[status]++;
    return status;
  }
  function compare(watches, prices, log, minimum = 1) {
    check([1, 420, 3000].includes(minimum));
    const truth = readTruth(watches, prices);
    const arms = inspect(log, truth, minimum);
    const total = truth.episodes.length;
    const pairs = { both: 0, only_A: 0, only_B: 0, neither: 0, unresolved: 0 };
    for (const ep of truth.episodes) {
      const a = outcome(ep, "A", arms.A),
        b = outcome(ep, "B", arms.B);
      const k =
        a === "unknown" || b === "unknown"
          ? "unresolved"
          : a === "hits"
            ? b === "hits"
              ? "both"
              : "only_A"
            : b === "hits"
              ? "only_B"
              : "neither";
      pairs[k]++;
    }
    const { A, B } = arms;
    for (const side of [A, B]) {
      delete side.coverage;
      check(side.hits + side.failed + side.unknown === total);
    }
    const diff = total
      ? [B.hits - A.hits - A.unknown, B.hits + B.unknown - A.hits]
      : null;
    return {
      status: "graded",
      v: 1,
      minimum_ms: minimum,
      episodes: total,
      arms,
      pairs,
      B_minus_A_count_bounds: diff,
      B_minus_A_pp: diff?.map((n) => (n * 100) / total) ?? null,
      sent: false,
      scheduled: false,
      may_display: false,
    };
  }

  function sample() {
    return [
      [
        headers[0],
        "BOOK,95000,120000,,9",
        "MUG,14000,120000,65000,4",
        "TEA,15000,120000,,3",
      ],
      [
        headers[1],
        "BOOK,1,0,100000,1",
        "BOOK,2,5000,95000,1",
        "BOOK,3,18000,100000,1",
        "BOOK,4,22000,95000,1",
        "BOOK,5,42000,100000,1",
        "BOOK,6,50000,94000,1",
        "BOOK,7,54000,93000,1",
        "BOOK,8,75000,100000,1",
        "BOOK,9,95000,93000,1",
        "MUG,1,0,15000,1",
        "MUG,2,8500,13900,1",
        "MUG,3,15000,16000,1",
        "MUG,4,55000,13000,1",
        "TEA,1,0,12000,1",
        "TEA,2,60000,12000,0",
        "TEA,3,80000,12000,1",
      ],
      [
        headers[2],
        "A,covered,,,0,48000,",
        "A,covered,,,53000,120000,",
        "B,covered,,,0,120000,",
        "A,visible,BOOK,2,6000,10000,95000",
        "A,visible,BOOK,2,23000,24500,95000",
        "A,visible,BOOK,7,55000,59000,93000",
        "A,accepted,BOOK,9,98000,,",
        "A,visible,MUG,2,9000,13000,13900",
        "A,accepted,MUG,4,55500,,",
        "B,visible,BOOK,2,6000,11000,95000",
        "B,visible,BOOK,4,23000,24000,95000",
        "B,visible,BOOK,6,53500,54500,94000",
        "B,visible,BOOK,9,98000,100000,93000",
        "B,visible,MUG,2,9000,10000,13900",
        "B,visible,MUG,2,11000,12000,13900",
        "B,visible,MUG,4,58000,62000,13000",
      ],
    ].map((lines) => lines.join("\n") + "\n");
  }
  return Object.freeze({
    compare,
    sample,
    headers: Object.freeze(headers),
    names: Object.freeze(fmt),
    LIMIT,
  });
})();

if (typeof module !== "undefined" && module.exports) {
  module.exports = OfferWatchDisplay;
  if (require.main === module) {
    const fs = require("node:fs");
    function bounded(file) {
      const fd = fs.openSync(file, "r");
      try {
        const stat = fs.fstatSync(fd);
        if (!stat.isFile() || !stat.size || stat.size > OfferWatchDisplay.LIMIT)
          throw new Error("hold");
        const buf = Buffer.alloc(stat.size);
        let offset = 0;
        while (offset < buf.length) {
          const n = fs.readSync(fd, buf, offset, buf.length - offset, null);
          if (!n) throw new Error("hold");
          offset += n;
        }
        if (fs.readSync(fd, Buffer.alloc(1), 0, 1, null))
          throw new Error("hold");
        return buf.toString("utf8");
      } finally {
        fs.closeSync(fd);
      }
    }
    try {
      const [op, ...args] = process.argv.slice(2);
      if (op === "--help" && !args.length) {
        process.stdout.write(
          "node OfferWatch-Display.cjs demo [1|420|3000]\nnode OfferWatch-Display.cjs compare watch.csv prices.csv screen.csv [1|420|3000]\nnode OfferWatch-Display.cjs sample watch|prices|screen\n",
        );
      } else if (
        op === "sample" &&
        args.length === 1 &&
        OfferWatchDisplay.names.includes(args[0])
      ) {
        process.stdout.write(
          OfferWatchDisplay.sample()[OfferWatchDisplay.names.indexOf(args[0])],
        );
      } else {
        const n = op === "demo" ? 0 : op === "compare" ? 3 : -1;
        if (n < 0 || args.length < n || args.length > n + 1)
          throw new Error("hold");
        const ms = args[n] ?? "1";
        if (!["1", "420", "3000"].includes(ms)) throw new Error("hold");
        const files = n
          ? args.slice(0, 3).map(bounded)
          : OfferWatchDisplay.sample();
        const report = OfferWatchDisplay.compare(...files, Number(ms));
        process.stdout.write(
          JSON.stringify({ source: n ? "local" : "sample", ...report }) + "\n",
        );
      }
    } catch {
      process.stdout.write(
        '{"status":"hold","sent":false,"scheduled":false,"may_display":false}\n',
      );
      process.exitCode = 2;
    }
  }
}
