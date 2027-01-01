// Offline A/B timing audit. Build the download with python3 -B -S -m optional.markup_kit --write.
"use strict";
(() => {
  // INSERT RECEIPT GRADER

  const traceHeader =
    "run_id,ordinal,attempts,read_limit,requested_at_utc,responded_at_utc,revision,visible_key,surface";
  const categories = [
    "missing",
    "count",
    "ordinal",
    "limit",
    "time",
    "source",
    "surface",
    "publication",
    "unconfirmed",
    "chronology",
  ];
  function problem(code) {
    return Object.assign(new Error("Check " + code), { code });
  }
  function checked(code, callback) {
    try {
      return callback();
    } catch (e) {
      if (["ledger", "trace", "join", "limit"].includes(e?.code)) throw e;
      throw problem(code);
    }
  }
  function linesOf(text) {
    if (
      typeof text !== "string" ||
      text.length > cap ||
      new TextEncoder().encode(text).length > cap
    )
      throw problem("limit");
    const rows = text
      .replace(/^\uFEFF/, "")
      .replace(/\r\n/g, "\n")
      .replace(/\n$/, "")
      .split("\n");
    if (rows.length > 10001) throw problem("limit");
    return rows;
  }
  function traces(text, runs) {
    if (text === null) return;
    const lines = linesOf(text);
    if (lines.shift() !== traceHeader) throw problem("trace");
    for (let i = 0; i < lines.length; i++) {
      const row = csvLine(lines[i], i + 1);
      if (row.length !== 9) throw problem("trace");
      const [id, ordinal, attempts, limit, start, end, revision, key, surface] =
        row;
      const entry = runs.get(id);
      if (!entry) throw problem("join");
      const at = stamp(start, i),
        done = end ? stamp(end, i) : null;
      if (done !== null && done < at) throw problem("trace");
      for (const value of [revision, key, surface])
        if (value.trim() !== value) throw problem("trace");
      const index = integer(ordinal, i, 1, 1e9);
      if (entry.byOrdinal.has(index)) throw problem("trace");
      entry.byOrdinal.set(index, {
        index,
        total: integer(attempts, i, 1, 1e9),
        limit: integer(limit, i, 0, 1e9),
        at,
        done,
        revision,
        key,
        surface,
      });
    }
  }

  // Inspect every send, including rows without deliveries. The receipt parser
  // intentionally groups repeated receipts by run and retains only the first
  // row's optional timing fields.
  function annotations(lines, runs, report) {
    const names = csvLine(lines[0], 0);
    for (let i = 1; i < lines.length; i++) {
      const values = csvLine(lines[i], i);
      const row = Object.fromEntries(names.map((k, j) => [k, values[j]]));
      const entry = runs.get(row.run_id);
      const value = (k) => (row[k] ? stamp(row[k], i) : null);
      const sent = value("sent_at_utc"),
        received = value("received_at_utc"),
        read = value("read_at_utc"),
        revoked = value("revoked_at_utc");
      const denied = (t) =>
        row.intent !== "watch" ||
        (row.consent_mode === "revoked" && revoked === null) ||
        (revoked !== null && t >= revoked);
      if (sent !== null && denied(sent)) report.unauthorized_sends++;
      if (received !== null && denied(received)) report.unauthorized_receipts++;
      if (received !== null && !entry.run.eligible) report.control_receipts++;
      entry.actions.push({ read, before: sent ?? received });
    }
  }

  function checkRun(entry, issues) {
    const { run, byOrdinal, actions } = entry;
    const rows = Array.from(byOrdinal.values()).sort(
      (a, b) => a.index - b.index,
    );
    if (!rows.length || run.reads === null) issues.add("missing");
    if (!rows.length) return rows;
    const first = rows[0];
    let count = 0,
      earliest = null,
      firstSaleResponse = null;
    const finishes = new Map();
    for (const [i, r] of rows.entries()) {
      if (r.index !== i + 1 || r.total !== rows.length) issues.add("ordinal");
      if (i > 0 && rows[i - 1].at > r.at) issues.add("time");
      if (r.limit !== first.limit || r.limit < rows.length || r.limit < r.total)
        issues.add("limit");
      if (r.at >= run.end) issues.add("time");
      if (r.at >= run.start && r.at < run.end) count++;
      if (r.surface !== (run.r.arm === "A" ? "html" : "jsonld"))
        issues.add("surface");
      if (!r.revision || !r.key || r.done === null) issues.add("unconfirmed");
      if (r.done !== null) {
        if (earliest === null || r.done < earliest) earliest = r.done;
        if (
          r.at >= run.start &&
          r.at < run.end &&
          (firstSaleResponse === null || r.done < firstSaleResponse)
        )
          firstSaleResponse = r.done;
        if (!finishes.has(r.at) || r.done < finishes.get(r.at))
          finishes.set(r.at, r.done);
      }
    }
    if (count === 0 || (run.reads !== null && count !== run.reads))
      issues.add("count");
    for (const { read, before } of actions) {
      // A pre-sale page cannot support a current-price alert during this trial.
      const saleAction = before !== null && before >= run.start;
      const done =
        read === null
          ? saleAction
            ? firstSaleResponse
            : earliest
          : finishes.get(read);
      if (
        (saleAction &&
          read !== null &&
          (read < run.start || read >= run.end)) ||
        (read !== null && done === undefined) ||
        (before !== null && (done == null || done > before))
      )
        issues.add("chronology");
    }
    return rows;
  }

  function inspect(x, y, report) {
    const issues = new Set();
    const a = checkRun(x, issues),
      b = checkRun(y, issues);
    for (const key of ["visible_at_utc", "scheduled_at_utc", "feed_at_utc"]) {
      if (
        x.run.t[key] !== y.run.t[key] ||
        (key === "visible_at_utc" && x.run.t[key] === undefined)
      )
        issues.add("publication");
    }
    if (
      x.run.reads !== null &&
      y.run.reads !== null &&
      x.run.reads !== y.run.reads
    )
      issues.add("count");
    if (a.length !== b.length) issues.add("count");
    let skew = 0n;
    if (a.length && a.length === b.length) {
      for (let i = 0; i < a.length; i++) {
        const l = a[i],
          r = b[i];
        if (l.at !== r.at) issues.add("time");
        if (l.key !== r.key || l.revision !== r.revision) issues.add("source");
        if (l.limit !== r.limit) issues.add("limit");
        if (l.done !== null && r.done !== null) {
          const gap = l.done > r.done ? l.done - r.done : r.done - l.done;
          if (gap > skew) skew = gap;
        }
      }
      if (!issues.has("ordinal") && !issues.has("time")) report.equal_starts++;
    }
    for (const reason of issues) report.issues[reason]++;
    if (issues.size) return false;
    if (skew > BigInt(Number.MAX_SAFE_INTEGER)) throw problem("trace");
    report.max_finish_skew_us = Math.max(
      report.max_finish_skew_us ?? 0,
      Number(skew),
    );
    return true;
  }

  function summarize(cohort) {
    const pairs = cohort.map((x) => x.outcomes);
    return {
      pairs: cohort.length,
      before_expiry: outcomes(pairs, "before_expiry"),
      one_valid_only: outcomes(pairs, "one_valid_only"),
      expired_receipts: {
        control: cohort.reduce((n, x) => n + x.expiredA, 0),
        treatment: cohort.reduce((n, x) => n + x.expiredB, 0),
      },
    };
  }
  function audit(ledger, reads = null) {
    const lines = checked("ledger", () => linesOf(ledger));
    // The original history mode is the A/B receipt path with exact timestamps
    // and without the whole-minute condition on the truth interval.
    const pairs = checked("ledger", () => parseLedger(ledger, "history"));
    const counts = () =>
      Object.fromEntries(Object.keys(legend).map((k) => [k, 0]));
    const report = {
      schema: "offerwatch-timing-1",
      status: "descriptive",
      pairs: pairs.size,
      unsupported: 0,
      negative: 0,
      eligible: 0,
      matched: 0,
      equal_starts: 0,
      trace_supplied: reads !== null,
      unauthorized_sends: 0,
      unauthorized_receipts: 0,
      control_receipts: 0,
      control: counts(),
      treatment: counts(),
      issues: Object.fromEntries(categories.map((k) => [k, 0])),
      max_finish_skew_us: null,
    };
    const runs = new Map();
    for (const arms of pairs.values())
      for (const run of arms.values())
        runs.set(run.r.run_id, { run, byOrdinal: new Map(), actions: [] });
    checked("ledger", () => annotations(lines, runs, report));
    checked("trace", () => traces(reads, runs));
    const eligible = [],
      aligned = [];
    for (const pair of pairs.values()) {
      const arms = [pair.get("A"), pair.get("B")];
      const [a, b] = arms;
      if (!a || !b || !pairFields.every((k) => a.r[k] === b.r[k]))
        throw problem("ledger");
      const prevA = report.control.expired,
        prevB = report.treatment.expired;
      const outcomesForPair = {
        outcomes: [grade(a, report.control), grade(b, report.treatment)],
        expiredA: report.control.expired - prevA,
        expiredB: report.treatment.expired - prevB,
      };
      if (arms.some((r) => r.status === "unsupported")) {
        report.unsupported++;
        continue;
      }
      if (
        !["sku", "stock", "qualifies"].every((k) => a.r[k] === b.r[k]) ||
        Number(a.r.expected_total_krw) !== Number(b.r.expected_total_krw) ||
        a.start !== b.start ||
        a.end !== b.end ||
        a.t.revoked_at_utc !== b.t.revoked_at_utc
      )
        throw problem("ledger");
      if (!a.eligible) {
        report.negative++;
        continue;
      }
      eligible.push(outcomesForPair);
      const [x, y] = arms.map((r) => runs.get(r.r.run_id));
      if (inspect(x, y, report)) aligned.push(outcomesForPair);
    }
    report.all = summarize(eligible);
    report.eligible = eligible.length;
    report.aligned = summarize(aligned);
    report.matched = aligned.length;
    if (report.unauthorized_sends || report.unauthorized_receipts)
      report.status = "stop";
    else if (report.matched)
      report.status =
        report.matched === report.eligible ? "aligned" : "partial";
    return report;
  }

  function example() {
    const ledger = [fields.join(",")],
      reads = [traceHeader];
    for (let i = 1; i <= 9; i++) {
      const time = (ms) =>
        new Date(Date.UTC(2030, 1, i, 3, 0, 0, ms)).toISOString();
      const control = i === 9;
      for (const arm of ["A", "B"]) {
        const b = arm === "B";
        const id = "t" + i + arm;
        const sent = i === 2 && !b ? 2600 : 300;
        const finish = sent + (b ? 150 : 200);
        const receipts = control
          ? []
          : i === 7
            ? [3000]
            : i === 4 && b
              ? [900, 1600]
              : i === 1 || i === 4 || b
                ? [900]
                : [];
        for (const rx of receipts.length ? receipts : [null]) {
          const received = rx !== null;
          const consent = control ? "interest" : "watch";
          const status = received
            ? "received"
            : i === 5 && !b
              ? "unknown"
              : "silent";
          ledger.push(
            [
              id,
              "p" + i,
              arm,
              consent,
              "pilot",
              "1",
              "KR",
              consent,
              "",
              time(0),
              time(3000),
              time(0),
              "",
              control ? "" : time(sent),
              received ? time(rx - 50) : "",
              received ? time(rx) : "",
              "",
              "Q",
              100000,
              received ? "Q" : "",
              received ? 100000 : "",
              true,
              true,
              status,
              control ? 0 : 1,
              "example",
            ].join(","),
          );
        }
        if (!control && i !== 8) {
          const state = i === 3 && !b ? "old" : "sale";
          reads.push(
            [
              id,
              1,
              1,
              1,
              time(sent),
              time(finish),
              state,
              state + "-page",
              b ? "jsonld" : "html",
            ].join(","),
          );
        }
      }
    }
    return { ledger: ledger.join("\n") + "\n", reads: reads.join("\n") + "\n" };
  }

  const api = Object.freeze({ audit, example });
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
    if (require.main === module) {
      const fs = require("node:fs");
      function file(path, kind) {
        return checked(kind, () => {
          const fd = fs.openSync(path, "r");
          try {
            const info = fs.fstatSync(fd);
            if (!info.isFile() || info.size > cap) throw problem("limit");
            const buffer = Buffer.alloc(cap + 1);
            let n = 0,
              length = 0;
            while (
              length < buffer.length &&
              (n = fs.readSync(
                fd,
                buffer,
                length,
                buffer.length - length,
                null,
              ))
            )
              length += n;
            if (length > cap) throw problem("limit");
            return new TextDecoder("utf-8", { fatal: true }).decode(
              buffer.subarray(0, length),
            );
          } finally {
            fs.closeSync(fd);
          }
        });
      }
      try {
        const args = process.argv.slice(2);
        if (args.length === 1 && args[0] === "--demo") {
          const x = example();
          console.log(JSON.stringify(audit(x.ledger, x.reads)));
        } else {
          if (args.length < 1 || args.length > 2) throw problem("usage");
          const obj = audit(
            file(args[0], "ledger"),
            args.length > 1 ? file(args[1], "trace") : null,
          );
          console.log(JSON.stringify(obj));
          if (obj.status === "stop") process.exitCode = 3;
        }
      } catch (e) {
        console.error(
          JSON.stringify({
            error: ["usage", "ledger", "trace", "limit", "join"].includes(
              e.code,
            )
              ? e.code
              : "invalid_input",
          }),
        );
        process.exitCode = 2;
      }
    }
  } else window.OfferCompare = api;
})();
