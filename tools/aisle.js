"use strict";
// Local catalog experiment. No network or file I/O. A fixed-size line is
// independently parseable, and exact SKU matching still happens locally.
const Aisle = (() => {
  const shop = typeof module === "undefined" ? Twin : require("./twin.js");
  const money = (typeof module === "undefined" ? Patience : require("./patience.js")).money;
  const limit = 16 * 1024 * 1024;
  const check = (ok) => {
    if (!ok) throw Error("승인, 매장, 시각과 파일의 정확한 상품·바이트 범위를 확인하세요.");
  };
  const key = (x) => typeof x === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,49}$/.test(x);
  const natural = (x) => Number.isSafeInteger(x) && x >= 0;
  const valid = (k) => [1, 4, 16, 64, 256].includes(k);
  function group(sku, parts) {
    check(key(sku) && valid(parts));
    let h = 2166136261;
    for (let i = 0; i < sku.length; i++) h = Math.imul(h ^ sku.charCodeAt(i), 16777619);
    return parts === 1 ? 0 : h >>> (32 - Math.log2(parts));
  }
  function fields({ scope, step, observedAt, validUntil, parts }) {
    check(
      scope && typeof scope === "object" && !Array.isArray(scope) && Object.keys(scope).length === 4,
    );
    const { store, country, currency, edition } = scope;
    check(key(store) && key(edition) && typeof country === "string" && /^[A-Z]{2}$/.test(country));
    money(currency);
    check(
      natural(step) &&
        natural(observedAt) &&
        natural(validUntil) &&
        validUntil > observedAt &&
        valid(parts),
    );
    return [1, store, country, currency, edition, step, observedAt, validUntil, parts];
  }
  function options(rows, currency) {
    check(Array.isArray(rows) && rows.length <= 50000);
    const seen = new Set(),
      { parse, print } = money(currency);
    for (const row of rows) {
      check(Array.isArray(row) && row.length === 2 && key(row[0]));
      const code = row[0].toLowerCase(),
        amount = parse(row[1]);
      check(!seen.has(code) && amount > 0n && print(amount) === row[1]);
      seen.add(code);
    }
  }
  function create(spec) {
    const prefix = fields(spec),
      { parts, prices, scope, approved } = spec;
    check(approved === true);
    options(prices, scope.currency);
    const sets = Array.from({ length: parts }, () => []);
    for (const pair of prices) sets[group(pair[0], parts)].push(pair);
    const lines = sets.map((rows, i) =>
      JSON.stringify([...prefix, i, rows.sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))]),
    );
    const width = 64 * Math.ceil((Math.max(...lines.map((s) => s.length)) + 1) / 64);
    check(width * parts <= limit);
    return lines.map((s) => s.padEnd(width - 1, " ") + "\n").join("");
  }
  function widthOf(parts, bytes) {
    check(
      valid(parts) && natural(bytes) && bytes > 0 && bytes <= limit && bytes % (64 * parts) === 0,
    );
    return bytes / parts;
  }
  function plan({ parts, bytes, items, groupApproved }) {
    const width = widthOf(parts, bytes);
    check(Array.isArray(items) && items.length > 0 && items.length <= 50000);
    const indexes = new Set();
    for (const id of items) indexes.add(group(id, parts));
    if (groupApproved !== true || indexes.size === parts) return [{ index: null, range: null }];
    return Array.from(indexes)
      .sort((a, b) => a - b)
      .map((index) => ({ index, range: "bytes=" + index * width + "-" + ((index + 1) * width - 1) }));
  }
  function parsePiece(line, prefix, i) {
    check(line.endsWith("\n"));
    const parsed = JSON.parse(line);
    check(Array.isArray(parsed) && parsed.length === 11);
    const rows = parsed[10],
      canonical = JSON.stringify([...prefix, i, rows]);
    check(line === canonical.padEnd(line.length - 1, " ") + "\n");
    options(rows, prefix[3]);
    for (let j = 0; j < rows.length; j++)
      check(group(rows[j][0], prefix[8]) === i && (!j || rows[j - 1][0] < rows[j][0]));
    return rows;
  }
  // Content authenticity and the current edition are supplied by the host.
  // Never interpret a network failure or a missing piece as an empty offer list.
  function receive(expected, { status, headers, text }) {
    const prefix = fields(expected),
      { parts, index, bytes } = expected;
    const width = widthOf(parts, bytes);
    check(index === null || (natural(index) && index < parts));
    const all = status === 200;
    check(all || (status === 206 && index !== null));
    const size = all ? bytes : width;
    check(typeof text === "string" && text.length === size && /^[\x20-\x7e\n]+$/.test(text));
    check(
      headers["content-length"] === String(size) &&
        [undefined, "identity"].includes(headers["content-encoding"]),
    );
    check(
      headers["content-range"] ===
        (all ? undefined : "bytes " + index * width + "-" + ((index + 1) * width - 1) + "/" + bytes),
    );
    const prices = [];
    for (let i = 0; i < (all ? parts : 1); i++) {
      const rows = parsePiece(text.slice(i * width, (i + 1) * width), prefix, all ? i : index);
      check(prices.length + rows.length <= 50000);
      for (const row of rows) prices.push(row);
    }
    if (all) options(prices, prefix[3]);
    return { prices, all };
  }
  function describe(text) {
    check(typeof text === "string" && text.length <= limit);
    const end = text.indexOf("\n");
    check(end > 0);
    const [version, store, country, currency, edition, step, observedAt, validUntil, parts] =
      JSON.parse(text.slice(0, end));
    const spec = {
      scope: { store, country, currency, edition },
      step,
      observedAt,
      validUntil,
      parts,
    };
    check(version === 1 && end + 1 === widthOf(parts, text.length));
    fields(spec);
    return spec;
  }
  function read(text) {
    const spec = describe(text);
    const { prices } = receive(
      { ...spec, index: null, bytes: text.length },
      { text, status: 200, headers: { "content-length": String(text.length) } },
    );
    return { ...spec, prices };
  }
  function prepare(csv, spec) {
    check(spec.approved === true);
    const { products, total, reasons } = shop.merchant(csv, spec.scope.currency, true);
    check(
      products.length > 0 ||
        (spec.allowEmpty === true && total > 0 && total === reasons.inventory + reasons.unlisted),
    );
    const text = create({ ...spec, prices: products });
    return { text, total, reasons, count: products.length, prices: products };
  }
  function name(parts, index) {
    check(valid(parts) && natural(index) && index < parts);
    return "part-" + String(index).padStart(parts === 256 ? 3 : 2, "0") + ".json.gz";
  }
  function blocks(text) {
    const spec = read(text);
    return text
      .slice(0, -1)
      .split("\n")
      .map((line, i) => ({
        name: name(spec.parts, i),
        text: line.trimEnd(),
        count: JSON.parse(line)[10].length,
      }));
  }
  function piece(spec, index, text) {
    check(
      natural(index) &&
        index < spec.parts &&
        typeof text === "string" &&
        text.length <= limit &&
        text.trim() === text,
    );
    return parsePiece(text + "\n", fields(spec), index);
  }
  return Object.freeze({ group, create, read, prepare, receive, plan, name, blocks, piece });
})();
if (typeof module !== "undefined") module.exports = Aisle;
