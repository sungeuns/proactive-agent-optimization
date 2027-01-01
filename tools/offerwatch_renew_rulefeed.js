/* Local reader for the comma-separated 2.6.18 administrator export. No network. */
"use strict";
const RuleFeed = (() => {
  const header =
    "id,enabled,deleted,exclusive,title,priority,apply_to,filters,conditions,product_adjustments,cart_adjustments,buy_x_get_x_adjustments,buy_x_get_y_adjustments,bulk_adjustments,set_adjustments,other_discounts,date_from,date_to,usage_limits,rule_language,used_limits,additional,max_discount_sum,advanced_discount_message,discount_type,used_coupons,created_by,created_on,modified_by,modified_on".split(
      ",",
    );
  const maxBytes = 2097152;
  const zones = [-210, 0, 330, 345, 540];
  function check(ok, why = "unsupported") {
    if (!ok) throw new Error(why);
  }
  function integer(x, max = 2147483647) {
    check(typeof x === "number" || typeof x === "string");
    check(
      /^[1-9][0-9]{0,11}$/.test(String(x)) &&
        Number.isSafeInteger(+x) &&
        +x <= max,
    );
    return +x;
  }
  function fromBytes(bytes) {
    check(bytes instanceof Uint8Array && bytes.length <= maxBytes, "file");
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  }
  function csv(text) {
    check(
      typeof text === "string" &&
        text.length <= maxBytes &&
        new TextEncoder().encode(text).length <= maxBytes &&
        !/[\0\uFFFD]/.test(text),
      "file",
    );
    const src = text.replace(/^\uFEFF/, "");
    check(src.endsWith("\n"), "incomplete");
    let row = [],
      cell = "",
      quoted = false,
      after = false;
    const rows = [],
      seen = new Set();
    for (let i = 0; i < src.length; i++) {
      const ch = src[i];
      check(cell.length <= 65536 && row.length < 30, "shape");
      if (quoted) {
        if (ch === '"') {
          if (src[i + 1] === '"') {
            cell += '"';
            i++;
          } else {
            quoted = false;
            after = true;
          }
        } else {
          // The PHP exporter can use backslash as an additional escape. Do not
          // guess where an escaped delimiter ends on an ambiguous row.
          check(!(ch === "\\" && src[i + 1] === '"'), "escape");
          cell += ch;
        }
        continue;
      }
      if (ch === "\r") {
        check(src[i + 1] === "\n", "shape");
        continue;
      }
      if (ch === "," || ch === "\n") {
        row.push(cell);
        cell = "";
        after = false;
        if (ch === "\n") {
          check(row.length === header.length, "shape");
          if (!rows.length)
            check(
              row.every((s, j) => s === header[j]),
              "header",
            );
          else {
            check(
              rows.length <= 5000 &&
                /^[1-9][0-9]{0,9}$/.test(row[0]) &&
                !seen.has(row[0]) &&
                /^[01]$/.test(row[1]) &&
                /^[01]$/.test(row[2]),
              "shape",
            );
            seen.add(row[0]);
          }
          rows.push(row);
          row = [];
        }
      } else if (ch === '"') {
        check(!after && cell === "", "shape");
        quoted = true;
      } else {
        check(!after, "shape");
        cell += ch;
      }
    }
    check(
      !after && !quoted && cell === "" && !row.length && rows.length > 0,
      "shape",
    );
    return rows
      .slice(1)
      .map((r) => Object.fromEntries(header.map((k, i) => [k, r[i]])));
  }
  function json(raw) {
    let result;
    try {
      result = JSON.parse(raw);
    } catch {
      throw new Error("unsupported");
    }
    const stack = [];
    for (const [word] of raw.matchAll(
      /"(?:[^"\\]|\\.)*"|[{}[\]]|[0-9.eE+-]+/g,
    )) {
      if (word === "{" || word === "[") {
        check(stack.length < 12);
        stack.push(word === "{" ? new Set() : null);
      } else if (word === "}" || word === "]") stack.pop();
      else if (!word.startsWith('"'))
        check(/^(?:0|[1-9][0-9]{0,11})$/.test(word));
    }
    // JSON.parse alone discards duplicate object keys. Scan decoded keys by depth.
    for (const m of raw.matchAll(/"(?:[^"\\]|\\.)*"\s*:?|[{}\[\]]/g)) {
      const s = m[0];
      if (s === "{" || s === "[") stack.push(s === "{" ? new Set() : null);
      else if (s === "}" || s === "]") stack.pop();
      else if (s.endsWith(":")) {
        const keys = stack.at(-1),
          key = JSON.parse(s.slice(0, -1));
        check(keys && !keys.has(key));
        keys.add(key);
      }
    }
    return result;
  }
  function fields(obj, required, optional = []) {
    check(
      obj &&
        typeof obj === "object" &&
        !Array.isArray(obj) &&
        required.every((k) => Object.hasOwn(obj, k)) &&
        Object.keys(obj).every((k) => [...required, ...optional].includes(k)),
    );
  }
  function only(x) {
    if (Array.isArray(x)) {
      check(x.length === 1);
      return x[0];
    }
    fields(x, ["1"]);
    return x["1"];
  }
  function empty(raw) {
    return raw === "[]" || raw === "{}" || raw === "";
  }
  function label(obj) {
    if (Object.hasOwn(obj, "cart_label")) check(obj.cart_label === "");
  }
  function read(r, product, count, offset) {
    if (r.deleted === "1" || r.enabled === "0") return "off";
    if (r.discount_type !== "wdr_bulk_discount") return "unsupported";
    const f = only(json(r.filters));
    fields(
      f,
      ["type", "method", "value"],
      ["product_variants", "product_variants_for_sale_badge"],
    );
    check(f.type === "products" && f.method === "in_list");
    for (const k of ["product_variants", "product_variants_for_sale_badge"]) {
      if (Object.hasOwn(f, k)) check(Array.isArray(f[k]) && f[k].length === 0);
    }
    check(Array.isArray(f.value) && f.value.length === 1);
    if (integer(f.value[0]) !== product) return "other";
    if (
      r.exclusive !== "0" ||
      r.apply_to !== "" ||
      r.usage_limits !== "0" ||
      !["", "0"].includes(r.used_limits) ||
      !["", "0"].includes(r.max_discount_sum)
    )
      return "restricted";
    if (
      ![
        "conditions",
        "rule_language",
        "cart_adjustments",
        "buy_x_get_x_adjustments",
        "buy_x_get_y_adjustments",
        "other_discounts",
        "used_coupons",
      ].every((k) => empty(r[k]))
    )
      return "restricted";
    for (const name of ["product_adjustments", "set_adjustments"]) {
      if (!empty(r[name])) {
        const o = json(r[name]);
        fields(o, ["cart_label"]);
        label(o);
      }
    }
    if (!empty(r.additional)) {
      const a = json(r.additional);
      fields(a, ["condition_relationship"]);
      check(a.condition_relationship === "and");
    }
    const b = json(r.bulk_adjustments);
    fields(b, ["operator", "ranges"], ["cart_label"]);
    label(b);
    check(b.operator === "product");
    const range = only(b.ranges);
    fields(range, ["from", "to", "type", "value"], ["label"]);
    check(
      range.type === "percentage" &&
        (!Object.hasOwn(range, "label") || range.label === ""),
    );
    const n = integer(range.from, 9999);
    check(n === integer(range.to, 9999));
    if (n !== count) return "quantity";
    const percent = integer(range.value, 99);
    if (!r.date_from || !r.date_to) return "dates";
    const start = integer(r.date_from, 2147483647) - offset * 60;
    const end = integer(r.date_to, 2147483647) - offset * 60 + 1;
    check(946684800 <= start && start < end && end < 4102444800, "dates");
    return { start, end, percent };
  }
  function review(text, opts) {
    const { product, count, offset } = opts;
    check(
      Number.isSafeInteger(product) &&
        product >= 1 &&
        product <= 2147483647 &&
        Number.isSafeInteger(count) &&
        count >= 1 &&
        count <= 9999 &&
        zones.includes(offset),
      "scope",
    );
    const rows = csv(text);
    const counts = {
      approved: 0,
      off: 0,
      other: 0,
      quantity: 0,
      restricted: 0,
      dates: 0,
      unsupported: 0,
    };
    const items = new Map();
    for (const r of rows) {
      let v;
      try {
        v = read(r, product, count, offset);
      } catch (e) {
        if (!(e instanceof Error)) throw e;
        v = e.message === "dates" ? "dates" : "unsupported";
      }
      if (typeof v === "string") counts[v]++;
      else {
        counts.approved++;
        items.set(r.id, v);
      }
    }
    return { rows: rows.length, counts, items };
  }
  function iso(t) {
    return new Date(t * 1000).toISOString().replace(".000Z", "Z");
  }
  function analyze(texts, opts) {
    check(Array.isArray(texts) && [1, 2].includes(texts.length), "scope");
    const states = Array.from(texts, (t) => review(t, opts));
    const old = states.length === 2 ? states[0].items : new Map();
    const current = states.at(-1).items;
    const keys = [...new Set([...old.keys(), ...current.keys()])].sort(
      (a, b) => +a - +b,
    );
    const events = keys.map((id, i) => {
      const prior = old.get(id),
        live = current.get(id);
      const reason = !prior
        ? "added"
        : !live
          ? "left"
          : prior.start !== live.start || prior.end !== live.end
            ? "moved"
            : prior.percent !== live.percent
              ? "terms"
              : "same";
      return { alias: "R" + (i + 1), prior, live, reason };
    });
    const delta = { added: 0, left: 0, moved: 0, terms: 0, same: 0 };
    for (const v of events) delta[v.reason]++;
    return {
      stats: states.map(({ rows, counts }) => ({ rows, counts })),
      delta,
      events,
    };
  }
  function prepare(texts, opts, approval) {
    check(approval === true, "approval");
    const report = analyze(texts, opts);
    check(report.events.length > 0 && report.events.length <= 256, "capacity");
    const make = (alias, v, n) => ({
      promotionId: alias,
      versionNumber: String(n),
      ...(v
        ? {
            attributes: {
              itemIdInclusion: ["Item"],
              promotionEffectiveTimePeriod: {
                startTime: iso(v.start),
                endTime: iso(v.end),
              },
            },
          }
        : { withdraw: true }),
    });
    const prev = [],
      next = [];
    for (const e of report.events) {
      if (e.prior) prev.push(make(e.alias, e.prior, 1));
      if (e.reason !== "same")
        next.push(make(e.alias, e.live, e.prior ? 2 : 1));
    }
    const packets = texts.length === 1 ? [next] : [prev, next];
    const times = opts.times;
    check(
      Array.isArray(times) &&
        times.length === packets.length &&
        Array.from(times).every(
          (v, i) =>
            Number.isSafeInteger(v) &&
            v >= 946684800000 &&
            v < 4102444800000 &&
            (!i || v > times[i - 1]),
        ),
      "times",
    );
    const raw = packets.map((updates, i) =>
      JSON.stringify({ now: times[i], updates }),
    );
    check(
      raw.every((line) => line.length + 1 <= 65536),
      "capacity",
    );
    return raw.join("\n") + "\n";
  }
  return Object.freeze({ maxBytes, fromBytes, analyze, prepare });
})();
if (typeof module !== "undefined" && module.exports) module.exports = RuleFeed;
