"use strict";
const Postage = (() => {
  const AGE = 30000,
    END = 4102444800000;
  function need(ok) {
    if (!ok) throw new Error("hold for verification");
  }
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  const keys = (obj, names) =>
    need(
      obj &&
        typeof obj === "object" &&
        !Array.isArray(obj) &&
        same(Object.keys(obj).sort(), names.split(" ").sort()),
    );
  function num(x, min = 0, max = 1e10) {
    need(Number.isSafeInteger(x) && min <= x && x < max);
  }
  function scope(key) {
    need(
      Array.isArray(key) &&
        key.length === 3 &&
        key.every(
          (x) =>
            typeof x === "string" &&
            /^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$/.test(x),
        ) &&
        /^[0-9]{5}$/.test(key[2]),
    );
  }
  function clean(text) {
    need(
      typeof text === "string" &&
        text.length <= 2 ** 22 &&
        !/[^\x00-\x7F]/.test(text),
    );
    return text.replace(/\r\n/g, "\n").replace(/\n$/, "");
  }
  function read(text) {
    const raw = clean(text);
    const doc = JSON.parse(raw);
    need(JSON.stringify(doc) === raw);
    return doc;
  }
  function current(row) {
    need(Array.isArray(row) && row.length === 6 && typeof row[4] === "boolean");
    const [rev, t, unit, fee, , end] = row;
    num(rev, 1, 2 ** 53);
    num(t, 1, END);
    num(unit, 1);
    num(fee);
    num(end, t + 1, END);
  }
  function publish(text) {
    const [header, ...lines] = clean(text).split("\n");
    need(
      header ===
        "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms" &&
        lines.length >= 1 &&
        lines.length <= 20000,
    );
    let key = null,
      prev;
    const rows = lines.map((line) => {
      const fields = line.split(",");
      need(fields.length === 9 && ["0", "1"].includes(fields[7]));
      key ??= fields.slice(0, 3);
      scope(key);
      need(same(fields.slice(0, 3), key));
      const row = fields.slice(3).map((x) => {
        need(/^(0|[1-9][0-9]{0,15})$/.test(x));
        return Number(x);
      });
      row[4] = Boolean(row[4]);
      current(row);
      if (prev) need(prev[0] + 1 === row[0] && prev[1] < row[1]);
      prev = row;
      return row;
    });
    const past = [];
    let top = prev[2] + prev[3];
    for (let i = rows.length - 2; i >= 0; i--) {
      const [r, t, u, f, available] = rows[i];
      if (available && u + f > top) {
        past.push([r, t, u, f]);
        top = u + f;
      }
    }
    return compact({
      profile: "kr-one-1",
      scope: key,
      floor: rows[0][0],
      now: prev,
      past: past.reverse(),
    });
  }
  function compact(doc) {
    const rows = doc.past;
    if (rows.length < 3) return doc;
    const past = rows.slice(0, 1);
    for (let i = 1; i < rows.length; i++) {
      const delta = rows[i].map((x, j) => x - rows[i - 1][j]);
      if (past.length > 1 && same(past.at(-1).slice(1), delta))
        past.at(-1)[0]++;
      else past.push([1, ...delta]);
    }
    const alt = { ...doc, profile: "kr-step-1", past };
    return JSON.stringify(alt).length < JSON.stringify(doc).length ? alt : doc;
  }
  function expand(doc) {
    if (doc.profile === "kr-step-1") {
      const seq = doc.past;
      need(Array.isArray(seq) && seq.length >= 2 && seq.length <= 19999);
      const past = seq.slice(0, 1);
      need(Array.isArray(past[0]) && past[0].length === 4);
      for (const x of past[0]) num(x, 0, 2 ** 53);
      for (const run of seq.slice(1)) {
        need(Array.isArray(run) && run.length === 5);
        const [n, ...delta] = run;
        num(n, 1, 20000 - past.length);
        need(delta.every(Number.isSafeInteger));
        for (let i = 0; i < n; i++)
          past.push(past.at(-1).map((x, j) => x + delta[j]));
      }
      doc = { ...doc, profile: "kr-one-1", past };
    }
    keys(doc, "profile scope floor now past");
    need(doc.profile === "kr-one-1");
    scope(doc.scope);
    current(doc.now);
    const [rev, t, u, f, ok, end] = doc.now;
    num(doc.floor, 1, rev + 1);
    need(rev - doc.floor < 20000);
    need(Array.isArray(doc.past) && doc.past.length < 20000);
    let v = rev,
      a = t,
      top = 0;
    for (let i = doc.past.length - 1; i >= 0; i--) {
      const row = doc.past[i];
      need(Array.isArray(row) && row.length === 4);
      const [r, time, p, s] = row;
      num(r, doc.floor, v);
      num(time, 1, a);
      need(a - time >= v - r);
      num(p, 1);
      num(s);
      need(p + s > top);
      v = r;
      a = time;
      top = p + s;
    }
    need(a >= v - doc.floor + 1);
    return doc;
  }
  function check(doc, w) {
    doc = expand(doc);
    const [rev, t, u, f, ok, end] = doc.now;
    keys(w, "scope anchor budget at consent receipt");
    scope(w.scope);
    need(same(w.scope, doc.scope) && typeof w.consent === "boolean");
    const { anchor, budget, at, receipt: q } = w;
    num(anchor, 1, 2 ** 53);
    num(budget, 1, 1e11);
    num(at, 1, END);
    const skip = { status: "skip" };
    if (
      !w.consent ||
      !ok ||
      u + f > budget ||
      at < t ||
      at >= end ||
      anchor >= rev
    )
      return skip;
    need(doc.floor <= anchor);
    if (!doc.past.some(([r, , p, s]) => r >= anchor && p + s > budget))
      return skip;
    need(at + 1000 < Math.min(end, t + AGE + 1));
    if (q === null) return { status: "ask", revision: rev };
    keys(q, "scope revision checked unit fee available until");
    scope(q.scope);
    need(same(q.scope, w.scope));
    num(q.revision, rev, Math.min(rev + 2, 2 ** 53));
    num(q.checked, t + Number(q.revision > rev), at + 1);
    need(at - q.checked <= AGE);
    num(q.unit, 1);
    num(q.fee);
    need(typeof q.available === "boolean");
    num(q.until, at + 1001, END);
    need(
      q.revision !== rev ||
        same([q.unit, q.fee, q.available, q.until], doc.now.slice(2)),
    );
    const total = q.unit + q.fee;
    if (!q.available || total > budget) return skip;
    return {
      status: "would_alert",
      total,
      through: Math.min(end, q.until, t + AGE + 1),
      revision: q.revision,
    };
  }
  return { check, publish, read, expand };
})();
if (typeof module !== "undefined") module.exports = Postage;
