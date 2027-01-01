"use strict";
// Public, single-market first-opportunity experiment. The caller authenticates
// complete snapshots and chooses one registration edition for a whole cohort.
const Frontier = (() => {
  const limit = 3072,
    maximum = 500;
  const check = (value) => {
    if (!value) throw Error("매장·발행판·전체 상품·회차·원화 금액과 승인 여부를 확인하세요.");
  };
  const tick = (n) => Number.isSafeInteger(n) && n >= 0 && !Object.is(n, -0);
  const key = (s) => typeof s === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,49}$/.test(s);
  const amount = (s) => typeof s === "string" && /^[1-9][0-9]{0,11}$/.test(s);
  const depthOk = (n) => n === 1 || n === 2;
  function context(scope) {
    check(scope && Object.keys(scope).length === 4);
    const { store, country, currency, edition } = scope;
    check(key(store) && key(edition) && country === "KR" && currency === "KRW");
    return { store, country, currency, edition };
  }
  function verifyRows(rows, allowMissing) {
    check(Array.isArray(rows) && rows.length > 0 && rows.length <= maximum);
    const index = new Map(),
      ids = new Set();
    for (const row of rows) {
      check(Array.isArray(row) && row.length === 3);
      const [id, p, t] = row;
      check(key(id) && !ids.has(id.toLowerCase()));
      ids.add(id.toLowerCase());
      if (!allowMissing || p !== null || t !== null)
        check(amount(p) && amount(t) && Number(p) <= Number(t));
      index.set(id, row);
    }
    return index;
  }
  function validate(history) {
    check(Array.isArray(history) && history.length >= 2 && history.length <= 64);
    const frames = [];
    for (const [i, r] of history.entries()) {
      check(
        r && tick(r.step) && tick(r.observedAt) && tick(r.validUntil) && r.validUntil > r.observedAt,
      );
      const frame = verifyRows(r.rows, i > 0);
      if (i) {
        const prev = history[i - 1];
        check(prev.step + 1 === r.step && prev.validUntil <= r.observedAt);
        check(frame.size === frames[0].size && [...frame.keys()].every((id) => frames[0].has(id)));
      }
      frames.push(frame);
    }
    return frames;
  }
  function encode(spec, rows, meter = false) {
    const { registeredStep, step, observedAt, validUntil, depth } = spec;
    check(
      tick(registeredStep) &&
        tick(step) &&
        step > registeredStep &&
        (meter ? registeredStep === 0 : step - registeredStep < 64) &&
        tick(observedAt) &&
        tick(validUntil) &&
        validUntil > observedAt &&
        depthOk(depth),
    );
    return JSON.stringify([
      meter ? "meter-1" : "front-1",
      Object.values(context(spec.scope)),
      registeredStep,
      step,
      observedAt,
      validUntil,
      depth,
      rows,
    ]);
  }
  function issue({ scope, history, depth, approved }) {
    check(approved === true && depthOk(depth));
    const frames = validate(history);
    const { step, observedAt, validUntil } = history.at(-1);
    const spec = {
      scope: context(scope),
      registeredStep: history[0].step,
      step,
      observedAt,
      validUntil,
      depth,
    };
    const rows = [];
    for (const [id, price, total] of frames.at(-1).values()) {
      if (price === null || Number(price) >= Number(frames[0].get(id)[1])) continue;
      // Every earlier dominating observation would have passed *any* pair
      // of upper bounds that pass now. Count distinct observations, including ties.
      let better = 0;
      for (let k = 1; k < frames.length - 1 && better < depth; k++) {
        const [, p, t] = frames[k].get(id);
        if (p !== null && Number(p) <= Number(price) && Number(t) <= Number(total)) better++;
      }
      if (better < depth) rows.push([id, price, total]);
    }
    let text = rows.length ? encode(spec, rows) : null;
    const refresh = text !== null && text.length > limit;
    if (refresh) text = encode(spec, null);
    return { ...spec, rows, text, refresh };
  }
  function decode(text, expected, meter) {
    check(
      expected?.approved === true &&
        typeof text === "string" &&
        text.length > 0 &&
        text.length <= (meter ? 16384 : limit),
    );
    const data = JSON.parse(text);
    check(Array.isArray(data) && data.length === 8);
    const rows = data[7];
    if (meter) check(Array.isArray(rows) && rows.length <= 100);
    if (rows !== null) verifyRows(rows, false);
    check(encode(expected, rows, meter) === text);
    const { scope, registeredStep, step, observedAt, validUntil, depth } = expected;
    return {
      scope: context(scope),
      registeredStep,
      step,
      observedAt,
      validUntil,
      depth,
      rows,
      refresh: rows === null,
    };
  }
  // Deliberately small, unquoted interchange for public single-unit KRW quotes.
  // Each snapshot includes every SKU. A stockout has empty amount fields.
  const header = "step,observed_at,valid_until,sku,price,shipping,stock";
  function parse(text) {
    check(
      typeof text === "string" &&
        text.length <= 4 * 1024 * 1024 &&
        new TextEncoder().encode(text).length <= 4 * 1024 * 1024,
    );
    const lines = text
      .replace(/^\uFEFF/, "")
      .replaceAll("\r\n", "\n")
      .replace(/\n$/, "")
      .split("\n");
    check(lines.length <= 1 + maximum * 64 && lines.shift() === header);
    const history = [];
    for (const line of lines) {
      const cells = line.split(",");
      check(cells.length === 7);
      const [step, observedAt, validUntil] = cells.slice(0, 3).map((s) => {
        check(/^(0|[1-9]\d{0,14})$/.test(s));
        return Number(s);
      });
      const [id, price, fee, stock] = cells.slice(3);
      if (history.at(-1)?.step !== step) history.push({ step, observedAt, validUntil, rows: [] });
      const snap = history.at(-1);
      check(snap.observedAt === observedAt && snap.validUntil === validUntil);
      if (stock === "out") {
        check(!price && !fee);
        snap.rows.push([id, null, null]);
      } else {
        check(stock === "in" && amount(price) && (fee === "0" || amount(fee)));
        snap.rows.push([id, price, String(Number(price) + Number(fee))]);
      }
    }
    validate(history);
    return history;
  }
  return Object.freeze({
    limit,
    maximum,
    issue,
    read: (text, expected) => decode(text, expected, false),
    readMeter: (text, expected) => decode(text, expected, true),
    parse,
    header,
    context,
    validateRows: (rows) => verifyRows(rows, true),
  });
})();
if (typeof module !== "undefined") module.exports = Frontier;
