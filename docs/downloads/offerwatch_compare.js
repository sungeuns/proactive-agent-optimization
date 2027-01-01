// Offline A/B timing audit. Build the download with python3 -B -S -m optional.markup_kit --write.
"use strict";
(() => {
  const fields =
    "run_id,pair_id,arm,intent,platform,version,region,consent_mode,scheduled_at_utc,truth_start_utc,truth_end_utc,visible_at_utc,feed_at_utc,read_at_utc,sent_at_utc,received_at_utc,revoked_at_utc,sku,expected_total_krw,observed_sku,observed_total_krw,stock,qualifies,evidence_status,read_count,notes_code".split(
      ",",
    );
  const choices = {
    history: ["A", "B", "현재 가격", "정상가 이력"],
    AB: ["A", "B", "일반 HTML", "JSON-LD"],
    BC: ["B", "C", "JSON-LD", "행사 일정 추가"],
  };
  const cap = 2 * 1024 * 1024;
  const requireValid = (ok, line, problem) => {
    if (!ok)
      throw new RangeError(
        (line ? "자료 " + line + "행 · " : "") + problem,
      );
  };
  const pairFields = [
    "platform",
    "version",
    "region",
    "intent",
    "consent_mode",
  ];
  const perReceipt = [
    "received_at_utc",
    "observed_sku",
    "observed_total_krw",
    "sent_at_utc",
    "read_at_utc",
    "notes_code",
  ];
  function csvLine(line, index) {
    const out = [];
    let pos = 0;
    for (;;) {
      requireValid(
        out.length <= fields.length,
        index,
        "열 개수가 다릅니다.",
      );
      let val = "";
      if (line[pos] === '"') {
        pos++;
        for (;;) {
          const at = line.indexOf('"', pos);
          requireValid(at !== -1, index, "닫히지 않은 따옴표입니다.");
          val += line.slice(pos, at);
          pos = at + 1;
          if (line[pos] !== '"') break;
          val += '"';
          pos++;
        }
      } else {
        const end = line.indexOf(",", pos);
        val = line.slice(pos, end < 0 ? line.length : end);
        pos += val.length;
        requireValid(
          !val.includes('"'),
          index,
          "따옴표 위치를 확인하세요.",
        );
      }
      requireValid(
        val.length <= 256 && !/[\x00-\x1F\x7F]/.test(val),
        index,
        "필드의 길이 또는 제어 문자를 확인하세요.",
      );
      out.push(val);
      if (pos === line.length) return out;
      requireValid(line[pos++] === ",", index, "구분자를 확인하세요.");
    }
  }
  function stamp(v, i) {
    const hit =
      /^([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})(?:\.([0-9]{1,6}))?(?:Z|\+00:00)$/.exec(
        v,
      );
    const date = hit && Date.parse(hit[1] + "Z");
    requireValid(
      hit &&
        Number.isFinite(date) &&
        !v.startsWith("0000") &&
        new Date(date).toISOString().slice(0, 19) === hit[1],
      i,
      "UTC 시각을 확인하세요.",
    );
    return BigInt(date) * 1000n + BigInt((hit[2] || "").padEnd(6, "0"));
  }
  function integer(v, i, min = 0, max = Number.MAX_SAFE_INTEGER) {
    requireValid(
      /^[0-9]{1,16}$/.test(v) && Number(v) >= min && Number(v) <= max,
      i,
      "정수 금액 또는 횟수, 바이트를 확인하세요.",
    );
    return Number(v);
  }
  function parseLedger(text, mode) {
    requireValid(
      Object.hasOwn(choices, mode) &&
        typeof text === "string" &&
        text.length <= cap &&
        new TextEncoder().encode(text).length <= cap,
      0,
      "비교 방식과 파일 크기를 확인하세요.",
    );
    const lines = text
      .replace(/^\uFEFF/, "")
      .replace(/\r\n/g, "\n")
      .replace(/\n$/, "")
      .split("\n");
    requireValid(
      lines.length >= 2 && lines.length <= 10001,
      0,
      "머리글과 자료 1~10,000행을 넣으세요.",
    );
    const names = csvLine(lines[0], 0);
    requireValid(
      [fields.length, fields.length + 1].includes(names.length) &&
        names.every((n, i) => n === (fields[i] || "bytes_total")),
      0,
      "예제 CSV의 열 이름과 순서를 확인하세요.",
    );
    const runs = new Map(),
      pairs = new Map();
    let context = null;
    for (let i = 1; i < lines.length; i++) {
      const values = csvLine(lines[i], i);
      const ok = (v, msg) => requireValid(v, i, msg);
      ok(values.length === names.length, "열 개수가 다릅니다.");
      const r = Object.fromEntries(names.map((key, k) => [key, values[k]]));
      const status = r.evidence_status,
        modeKey = r.consent_mode;
      for (const k of [
        "run_id",
        "pair_id",
        "platform",
        "version",
        "region",
        "intent",
        "consent_mode",
      ])
        ok(r[k] && r[k].trim() === r[k], k + " 값을 확인하세요.");
      ok(
        choices[mode].slice(0, 2).includes(r.arm),
        "선택한 두 방식의 arm을 확인하세요.",
      );
      ok(
        ["received", "silent", "unknown", "unsupported"].includes(status),
        "evidence_status를 확인하세요.",
      );
      ok(
        ["watch", "browse", "interest"].includes(r.intent) &&
          (modeKey === r.intent ||
            (modeKey === "revoked" && r.intent === "watch")),
        "동의와 관심 유형이 다릅니다.",
      );
      const group = JSON.stringify([r.platform, r.version, r.region]);
      if (context === null) context = group;
      ok(context === group, "플랫폼·버전·지역별로 파일을 분리하세요.");
      const t = {};
      for (const name of names)
        if (name.endsWith("_utc") && r[name]) t[name] = stamp(r[name], i);
      const start = t.truth_start_utc,
        end = t.truth_end_utc,
        rev = t.revoked_at_utc,
        at = t.received_at_utc;
      const reads =
        r.read_count === "" ? null : integer(r.read_count, i, 0, 1e9);
      const bytes = !r.bytes_total
        ? null
        : integer(r.bytes_total, i, 0, 1e12);
      ok(
        [r.received_at_utc, r.observed_sku, r.observed_total_krw].every(
          (v) => Boolean(v) === (status === "received"),
        ),
        "수신 증거 세 칸과 상태가 다릅니다.",
      );
      if (status === "unsupported")
        ok(!r.sent_at_utc, "미지원 방식의 발송 기록입니다.");
      else {
        ok(
          r.sku &&
            r.sku.trim() === r.sku &&
            r.observed_sku.trim() === r.observed_sku,
          "상품 코드를 확인하세요.",
        );
        ok(
          start !== undefined &&
            end !== undefined &&
            start < end &&
            (mode === "history" || (end - start) % 60000000n === 0n),
          "유효한 행사 구간을 확인하세요.",
        );
        ok(
          [r.stock, r.qualifies].every((x) =>
            ["true", "false"].includes(x),
          ) && !(r.stock === "false" && r.qualifies === "true"),
          "재고와 충족 여부를 확인하세요.",
        );
        ok(
          modeKey === "revoked"
            ? rev !== undefined && rev <= start
            : rev === undefined || (modeKey === "watch" && rev >= end),
          "철회 시각에서 구간을 나누세요.",
        );
        ok(
          !(reads === 0 && t.read_at_utc >= start && t.read_at_utc < end),
          "조회 횟수와 시각이 다릅니다.",
        );
        integer(r.expected_total_krw, i, 1);
      }
      const signature = JSON.stringify(
        names.filter((k) => !perReceipt.includes(k)).map((k) => r[k]),
      );
      let run = runs.get(r.run_id);
      if (run)
        ok(
          signature === run.signature && status === "received",
          "같은 실행의 반복 행이 충돌합니다.",
        );
      else {
        run = {
          r,
          t,
          signature,
          reads,
          bytes,
          events: new Map(),
          i,
          start,
          end,
          status,
          eligible: modeKey === "watch" && r.qualifies === "true",
        };
        runs.set(r.run_id, run);
        if (!pairs.has(r.pair_id)) pairs.set(r.pair_id, new Map());
        const pair = pairs.get(r.pair_id);
        ok(!pair.has(r.arm), "한 쌍에 같은 방식의 실행이 여러 개입니다.");
        pair.set(r.arm, run);
      }
      if (status === "received") {
        ok(!run.events.has(at), "같은 수신 시각을 중복 기록했습니다.");
        ok(!r.sent_at_utc || t.sent_at_utc <= at, "발송 전 수신입니다.");
        ok(
          rev === undefined || at >= rev === (modeKey === "revoked"),
          "수신 시각에 맞는 동의 구간에 넣으세요.",
        );
        run.events.set(at, {
          sku: r.observed_sku === r.sku,
          price:
            integer(r.observed_total_krw, i) ===
            Number(r.expected_total_krw),
        });
      }
    }
    return pairs;
  }
  const legend = {
    observed: "수신 여부 확인 구간",
    unknown: "수신 증거 미확인 구간",
    unsupported: "미지원 구간",
    eligible: "관측된 알림 대상",
    hits: "마감 전 성공",
    silent: "무수신 확인 대상",
    missed: "유효 수신 없는 대상",
    negative: "관측된 비대상",
    false_windows: "알림이 온 비대상",
    duplicate: "유효 알림 중복",
    wrong_price: "합계 오류",
    wrong_sku: "상품 오류",
    early: "행사 전",
    expired: "만료 후",
    revoked: "철회 후",
    outside: "그 외 비대상 수신",
    invalid: "무효 알림 전체",
  };
  function grade(run, s) {
    if (["unknown", "unsupported"].includes(run.status)) {
      s[run.status]++;
      return null;
    }
    s.observed++;
    if (run.eligible) s.eligible++;
    else {
      s.negative++;
      if (run.events.size) s.false_windows++;
    }
    let earliest = null,
      valid = 0;
    for (const [at, ev] of run.events) {
      const early = at < run.start,
        expired = at >= run.end;
      if (early) s.early++;
      if (expired) s.expired++;
      if (!ev.price) s.wrong_price++;
      if (!ev.sku) s.wrong_sku++;
      if (run.r.consent_mode === "revoked") s.revoked++;
      else if (!run.eligible) s.outside++;
      if (!run.eligible || early || expired || !ev.price || !ev.sku) {
        s.invalid++;
        continue;
      }
      valid++;
      if (earliest === null || at < earliest) earliest = at;
    }
    s.duplicate += Math.max(0, valid - 1);
    if (run.eligible) {
      if (valid) s.hits++;
      else s.missed++;
      if (!run.events.size) s.silent++;
    }
    const hit = valid > 0;
    return {
      before_expiry: hit,
      under_15_minutes: hit && earliest - run.start < 900000000n,
      one_valid_only: hit && run.events.size === 1,
      latency: hit ? Number(earliest - run.start) / 1000 : null,
    };
  }
  const metrics = {
    before_expiry: "마감 전 유효한 수신이 한 번이라도 있으면 성공입니다.",
    under_15_minutes:
      "마감 전이면서 시작 후 15분 미만에 정확히 받은 경우입니다.",
    one_valid_only:
      "전체 기록에서 정확한 알림을 마감 전에 한 번만 받고 다른 알림이 없어야 합니다.",
  };
  const round = (n) => Math.round(n * 1000) / 1000;
  function outcomes(pairs, key) {
    let both = 0,
      neither = 0,
      control_only = 0,
      treatment_only = 0,
      low = 0,
      high = 0;
    for (const [a, b] of pairs) {
      const x = a?.[key],
        y = b?.[key];
      low += Number(y === true) - Number(x !== false);
      high += Number(y !== false) - Number(x === true);
      if (!a || !b) continue;
      if (x && y) both++;
      else if (x) control_only++;
      else if (y) treatment_only++;
      else neither++;
    }
    const n = both + neither + control_only + treatment_only;
    return {
      both,
      neither,
      control_only,
      treatment_only,
      complete_pairs: n,
      delta_pp: n
        ? round((100 * (treatment_only - control_only)) / n)
        : null,
      missingness_bounds_pp: pairs.length
        ? [low, high].map((v) => round((100 * v) / pairs.length))
        : null,
    };
  }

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
