// SPDX-License-Identifier: Apache-2.0
"use strict";

const { isProxy, isUint8Array } = require("node:util/types");
const core = require("./core.cjs");
const fixture = require("./example.json");
const reject = (reason) => ({ decision: "reject", reason });
const positive = (n) => Number.isSafeInteger(n) && n > 0;
const string = (s) =>
  typeof s === "string" && s.length <= 64 && !/[\uD800-\uDFFF]/u.test(s);
const flag = (v) => typeof v === "boolean";
const scope = { merchant: string, sku: string };
const offer = { ...scope, version: positive };
const grant = {
  ...scope,
  ceiling: positive,
  expires: positive,
  seen: positive,
  announced: positive,
  active: flag,
  completed: flag,
  duplicate: flag,
};

// Copy only native data fields, before JSON can drop extra keys or coerce values.
function descriptors(obj) {
  if (obj === null || typeof obj !== "object" || isProxy(obj)) return null;
  const proto = Object.getPrototypeOf(obj);
  if (proto !== Object.prototype && proto !== null) return null;
  return Object.getOwnPropertyDescriptors(obj);
}

function snapshot(obj, schema) {
  const fields = descriptors(obj);
  if (!fields || Reflect.ownKeys(fields).length !== Object.keys(schema).length)
    return null;
  const result = Object.create(null);
  for (const [name, accepts] of Object.entries(schema)) {
    if (!Object.hasOwn(fields, name) || !accepts(fields[name].value))
      return null;
    result[name] = fields[name].value;
  }
  return result;
}

const byteLength = Object.getOwnPropertyDescriptor(
  Object.getPrototypeOf(Uint8Array.prototype),
  "byteLength",
).get;

function text(raw) {
  if (typeof raw === "string") return raw;
  if (!isUint8Array(raw) || byteLength.call(raw) > 16384) return null;
  try {
    // Preserve a BOM so the core rejects the same input as the CLI.
    return new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(
      new Uint8Array(raw),
    );
  } catch {
    return null;
  }
}

function check(raw) {
  return core.check(text(raw));
}

function validate(raw, kind) {
  return core.validate(text(raw), kind);
}

function encode(body, kind) {
  const wire = JSON.stringify(body);
  if (core.validate(wire, kind).decision !== "valid")
    throw new TypeError("Invalid " + kind);
  return wire;
}

function makeHint(input) {
  const fields = snapshot(input, {
    ...offer,
    eventId: string,
    timestamp: string,
  });
  if (!fields) throw new TypeError("Invalid hint");
  const { eventId, timestamp, merchant, sku, version } = fields;
  return encode(
    {
      eventId,
      name: "offer.changed",
      timestamp,
      data: { merchant, sku, version },
    },
    "hint",
  );
}

function makeQuote(input) {
  const fields = snapshot(input, {
    ...offer,
    total: positive,
    stock: flag,
    valid_until: positive,
  });
  if (!fields) throw new TypeError("Invalid quote");
  return encode({ ...fields, currency: "KRW" }, "quote");
}

// Authentication and the final permission check belong to the calling host.
function evaluate(input) {
  const fields = descriptors(input);
  if (!fields) return reject("packet");
  const keys = ["hint", "quote", "watch", "now"];
  const present = (key) =>
    Object.hasOwn(fields, key) && Object.hasOwn(fields[key], "value");
  // Inspect both wire bodies first, even if the local clock is invalid.
  const hint = present("hint") ? text(fields.hint.value) : null;
  const quote = present("quote") ? text(fields.quote.value) : null;
  const h = core.validate(hint, "hint");
  const q = core.validate(quote, "quote");
  if (
    (present("hint") && h.reason === "json") ||
    (present("quote") && q.reason === "json")
  )
    return reject("json");
  if (
    Reflect.ownKeys(fields).length !== keys.length ||
    !keys.every(present) ||
    !positive(fields.now.value)
  )
    return reject("packet");
  if (h.decision === "reject") return h;
  if (q.decision === "reject") return q;
  const watch = snapshot(fields.watch.value, grant);
  if (!watch) return reject("watch");
  // Compact the checked bodies independently. Each has its own wire limit.
  return core.check(
    JSON.stringify({
      hint: JSON.parse(hint),
      quote: JSON.parse(quote),
      watch,
      now: fields.now.value,
    }),
  );
}

function example() {
  return structuredClone(fixture);
}

module.exports = { makeHint, makeQuote, check, validate, evaluate, example };
