"use strict";
// One private confirmation. A published ceiling is never a checkout price.
const Rung = (() => {
  const S = typeof Stamp !== "undefined" ? Stamp : require("./stamp.js");
  const modes = Object.freeze([
    "price",
    "wait",
    "move",
    "free",
    "feeSafe",
    "feePossible",
    "totalSafe",
    "totalPossible",
    "totalJSON",
    "full",
  ]);
  const edges = Object.freeze(["below", "paired", "belowJSON", "pairedJSON"]);
  const base = new Map([
    ["price", "price"],
    ["wait", "price"],
    ["move", "stamp"],
    ["full", "full"],
  ]);
  const labels = {
    Z: "IsFree",
    F: "ShippingUpper",
    T: "DeliveredUpper",
    N: "DeliveredUpperMinusOne",
    B: "DeliveredUpperPaired",
  };
  const valid = (ok) => {
    if (!ok) throw Error("단품 범위, 표현 방식과 공개 금액 구간을 확인하세요.");
  };
  const num = (n) => Number.isSafeInteger(n) && n >= 0 && !Object.is(n, -0);
  const max = 999999999999;
  function spec(mode, g) {
    valid(
      (modes.includes(mode) || (edges.includes(mode) && g >= 2)) && num(g) && g > 0 && g <= 1000000,
    );
    const kind = mode.startsWith("below")
      ? "N"
      : mode.startsWith("paired")
        ? "B"
        : mode === "free"
          ? "Z"
          : mode.startsWith("fee")
            ? "F"
            : "T";
    return Object.freeze({
      mode,
      g,
      kind,
      original: base.get(mode),
      json: mode.endsWith("JSON"),
      safe: edges.includes(mode) || ["totalSafe", "feeSafe", "totalJSON"].includes(mode),
    });
  }
  function parse(method) {
    valid(typeof method === "string" && method.length <= 40);
    const match = /^rung-1\/([a-zA-Z]+)\/([1-9][0-9]{0,6})$/.exec(method);
    valid(match);
    return spec(match[1], Number(match[2]));
  }
  function method(mode, g) {
    spec(mode, g);
    return "rung-1/" + mode + "/" + g;
  }
  const up = (n, g) => (n === 0 ? 0 : n - 1 - ((n - 1) % g) + g);
  function interval(kind, g, p, u) {
    valid(
      ["Z", "F", "T", "N", "B"].includes(kind) &&
        num(g) &&
        g >= 1 &&
        g <= 1000000 &&
        num(p) &&
        p > 0 &&
        p <= max &&
        num(u),
    );
    if (kind === "Z") {
      valid(u === 1 || (u === 0 && p < max));
      return u === 1 ? [p, p] : [p + 1, max];
    }
    if (kind === "N" || kind === "B") {
      valid(g >= 2 && u >= p && u <= max + g - 1);
      if (kind === "B" && u % g === 0) {
        valid(u <= max);
        return [u, u];
      }
      valid(u % g === g - 1);
      const lower = Math.max(p, u - g + (kind === "B" ? 2 : 1));
      valid(lower <= max);
      return [lower, Math.min(max, u)];
    }
    valid(u % g === 0 && u <= max + g - 1);
    const end = kind === "T" ? u : p + u;
    const low = Math.max(p, end - g + 1),
      high = Math.min(max, end);
    valid(low <= high);
    return [low, high];
  }
  function encode(doc, opt) {
    valid(Array.isArray(doc) && doc.length === 8 && !opt.original);
    const [v, k, market, rev, at, end, rows, g] = doc;
    valid(
      v === "rung-1" &&
        k === opt.kind &&
        g === (k === "Z" ? 1 : opt.g) &&
        Array.isArray(rows) &&
        rows.length <= 2000,
    );
    // Reuse Stamp's complete scope, ordered clock, price and item checks.
    const stub = rows.map((row) => {
      valid(Array.isArray(row) && row.length === 3);
      const [id, p, u] = row;
      if (p === null) valid(u === null);
      else interval(k, g, p, u);
      return [id, p];
    });
    S.encode(["stamp-1", "P", market, rev, at, end, stub], "price");
    const text = opt.json
      ? JSON.stringify(doc)
      : "<pre>" +
        [
          [v, k, ...market, rev, at, end, g].join(" "),
          "Item Price " + labels[k],
          ...rows.map(([id, p, u]) => id + " " + (p === null ? "- -" : p + " " + u)),
        ].join("<br>") +
        "</pre>";
    valid(text.length <= 400000);
    return text;
  }
  function mark(k, g, p, f) {
    if (p === null) return null;
    if (k === "Z") return Number(f === 0);
    if (k === "F") return up(f, g);
    const t = p + f;
    if (k === "T") return up(t, g);
    const shifted = up(t + 1, g) - 1;
    return k === "N" ? shifted : Math.min(shifted, up(t, g));
  }
  function pack(state, opt) {
    if (opt.original) return S.pack(state, opt.original);
    S.pack(state, "price");
    const [, , market, rev, at, end, rows] = state;
    const k = opt.kind,
      g = k === "Z" ? 1 : opt.g;
    const exposed = rows.map(([id, p, f]) => [id, p, mark(k, g, p, f)]);
    return encode(["rung-1", k, market, rev, at, end, exposed, g], opt);
  }
  function decode(text, opt) {
    if (opt.original) return S.decode(text, opt.original);
    valid(typeof text === "string" && text.length > 0 && text.length <= 400000);
    let doc;
    if (opt.json) {
      try {
        doc = JSON.parse(text);
      } catch {
        valid(false);
      }
    } else {
      valid(text.startsWith("<pre>") && text.endsWith("</pre>"));
      const [header, title, ...rows] = text.slice(5, -6).split("<br>");
      const [v, k, a, b, c, d, r, t, e, g] = header.split(" ");
      valid(title === "Item Price " + labels[opt.kind] && rows.length <= 2000);
      const number = (x) => (x === "-" ? null : Number(x));
      doc = [
        v,
        k,
        [a, b, c, d],
        Number(r),
        Number(t),
        Number(e),
        rows.map((s) => {
          const [id, p, u] = s.split(" ");
          return [id, number(p), number(u)];
        }),
        Number(g),
      ];
    }
    valid(encode(doc, opt) === text);
    return doc;
  }
  function decide(opt, row, rev, prior, budget) {
    const [, p, x] = row;
    const marker = opt.mode === "move" ? x : 0;
    if (marker && prior) {
      valid(marker >= prior.marker);
      if (marker <= prior.rev)
        valid(marker === prior.marker && (p === null) === (prior.unit === null));
    }
    let check = p !== null && p <= budget;
    if (check) {
      switch (opt.mode) {
        case "price":
          break;
        case "wait":
          check = Boolean(prior);
          break;
        case "move":
          check = Boolean(prior) && (prior.unit !== p || marker > prior.rev);
          break;
        case "free":
          check = x === 1;
          break;
        case "full":
          check = p + x <= budget;
          break;
        default:
          check = interval(opt.kind, opt.g, p, x)[opt.safe ? 1 : 0] <= budget;
      }
    }
    return { rev, unit: p, marker, fee: null, check };
  }
  function matches(opt, row, total) {
    const [, p, x] = row;
    if (opt.mode === "full") return total === p + x;
    if (opt.original) return true;
    const [lo, hi] = interval(opt.kind, opt.g, p, x);
    return total >= lo && total <= hi;
  }
  return Object.freeze({ modes, spec, parse, method, interval, pack, decode, decide, matches });
})();
if (typeof module !== "undefined") module.exports = Rung;
