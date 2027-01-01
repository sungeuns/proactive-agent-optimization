// Offline seller adapter for OfferWatch-Run-1.
(() => {
  "use strict";

  const SERIES = /^[A-Za-z][A-Za-z0-9_.-]{0,47}$/;
  const SKU = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,49}$/;
  const MAX_TIMES = 8;
  const MAX_PRODUCTS = 2000;
  const MAX_BYTES = 2097152;

  function reject() {
    throw new TypeError("Invalid seller input");
  }

  function record(value) {
    return Object.prototype.toString.call(value) === "[object Object]";
  }

  function validateTables(tables) {
    if (!Array.isArray(tables) || !tables.length || tables.length > MAX_TIMES)
      reject();

    const spellings = new Map();
    let previous = 0;
    for (const table of tables) {
      if (!Array.isArray(table) || table.length !== 2) reject();
      const [second, prices] = table;
      if (
        !Number.isInteger(second) ||
        second <= previous ||
        second > 9999999999
      )
        reject();
      previous = second;
      if (!record(prices)) reject();
      const keys = Object.keys(prices);
      if (keys.length > MAX_PRODUCTS) reject();
      for (const sku of keys) {
        if (!SKU.test(sku)) reject();
        const lower = sku.toLowerCase();
        if (spellings.has(lower) && spellings.get(lower) !== sku) reject();
        spellings.set(lower, sku);
        const total = prices[sku];
        if (!Number.isInteger(total) || total < 1 || total > 999999999999)
          reject();
      }
    }
  }

  function publish(call) {
    if (
      !record(call) ||
      Object.keys(call).length !== 2 ||
      !Object.hasOwn(call, "series") ||
      !Object.hasOwn(call, "tables")
    )
      reject();
    const { series, tables } = call;
    if (typeof series !== "string" || !SERIES.test(series)) reject();
    validateTables(tables);

    const times = tables.map(([second]) => second);
    const rows = Object.keys(tables.at(-1)[1])
      .sort()
      .map((sku) => {
        const suffix = [];
        for (let i = tables.length - 1; i >= 0; i--) {
          const prices = tables[i][1];
          if (!Object.hasOwn(prices, sku)) break;
          suffix.push(prices[sku]);
        }
        return [sku, suffix.reverse()];
      });
    const body = JSON.stringify(["OfferWatch-Run-1", series, times, rows]);
    if (body.length > MAX_BYTES) reject();
    return body;
  }

  function decimal(field) {
    if (!/^[1-9][0-9]*$/.test(field)) reject();
    return Number(field);
  }

  function parseCSV(text) {
    if (typeof text !== "string") reject();
    // The optional BOM takes three UTF-8 bytes. All other accepted text is ASCII.
    const bom = text.startsWith("\uFEFF");
    if (text.length + (bom ? 2 : 0) > MAX_BYTES) reject();
    const lines = text
      .slice(bom ? 1 : 0)
      .split(/\r?\n/, MAX_TIMES * MAX_PRODUCTS + 3);
    if (lines.shift() !== "second,sku,total") reject();
    if (lines.at(-1) === "") lines.pop();

    const tables = [];
    let previousBlank = false;
    for (const line of lines) {
      const fields = line.split(",", 4);
      if (fields.length !== 3) reject();
      const [time, sku, total] = fields;
      const second = decimal(time);
      if (second !== tables.at(-1)?.[0]) {
        tables.push([second, {}]);
      } else if (previousBlank || sku === "") {
        reject();
      }
      previousBlank = sku === "" && total === "";
      if (previousBlank) continue;
      const prices = tables.at(-1)[1];
      if (!SKU.test(sku) || Object.hasOwn(prices, sku)) reject();
      prices[sku] = decimal(total);
    }
    validateTables(tables);
    return tables;
  }

  const seller = { publish, parseCSV };
  if (typeof window !== "undefined") window.CatchSeller = seller;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = seller;
    if (require.main === module) {
      const lines = require("node:readline").createInterface({
        input: process.stdin,
        crlfDelay: Infinity,
      });
      lines.on("line", (line) => {
        let result;
        try {
          if (Buffer.byteLength(line) > 16 * 1024 * 1024) reject();
          result = publish(JSON.parse(line));
        } catch {
          result = '{"status":"reject"}';
        }
        process.stdout.write(result + "\n");
      });
    }
  }
})();
