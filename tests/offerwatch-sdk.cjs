"use strict";
const assert = require("node:assert/strict");
const { copyFileSync, mkdtempSync, rmSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");
const profile = join(__dirname, "../docs/spec/0.2");
const cases = require(join(profile, "cases.json"));
const reject = (reason) => ({ decision: "reject", reason });

function test(sdk) {
  const { check, evaluate, validate, makeHint, makeQuote, example } = sdk;
  const encode = JSON.stringify;
  assert.equal(cases.length, 30);
  for (const { id, packet, expected } of cases) {
    assert.deepEqual(check(Buffer.from(encode(packet))), expected, id);
    const raw = { ...packet, hint: encode(packet.hint) };
    if (Object.hasOwn(packet, "quote")) raw.quote = encode(packet.quote);
    assert.deepEqual(evaluate(raw), expected, id);
  }

  const { hint, quote, watch, now } = example();
  const { currency, ...terms } = quote;
  const event = {
    ...hint.data,
    eventId: hint.eventId,
    timestamp: hint.timestamp,
  };
  const pair = Object.freeze({
    hint: makeHint(event),
    quote: makeQuote(terms),
    watch: Object.freeze(watch),
    now,
  });
  assert.deepEqual(JSON.parse(pair.hint), hint);
  assert.deepEqual(JSON.parse(pair.quote), quote);
  assert.equal(currency, "KRW");
  assert.equal(evaluate(pair).decision, "candidate");
  assert.equal(
    evaluate({
      ...pair,
      quote: makeQuote({ ...terms, total: terms.total + 1 }),
    }).reason,
    "over-budget",
  );
  assert.equal(
    evaluate({
      ...pair,
      hint: Buffer.from(pair.hint.padEnd(16384)),
      quote: pair.quote.padEnd(16384),
    }).decision,
    "candidate",
  );
  const b = Buffer.from(pair.hint);
  assert.equal(validate(new Uint8Array(b), "hint").decision, "valid");
  const bad = [
    b.toString().padEnd(16385),
    Buffer.alloc(16385),
    Buffer.from([0xff]),
    Buffer.from("\ufeff" + pair.hint),
    pair.hint.replace('"sku"', '"s\\u006bu":1,"sku"'),
    pair.hint.replace('"version":2', '"version":2.0'),
    pair.hint + ', "now":0',
    hint,
    null,
  ];
  for (const value of bad) {
    assert.deepEqual(validate(value, "hint"), reject("json"));
    assert.deepEqual(
      evaluate({ ...pair, hint: value, now: 0 }),
      reject("json"),
    );
  }
  assert.deepEqual(
    evaluate({ ...pair, hint: "{}", quote: "{", now: 0 }),
    reject("json"),
  );
  assert.deepEqual(
    evaluate({ ...pair, hint: "{}", quote: "{}", now: 0 }),
    reject("packet"),
  );
  assert.deepEqual(
    evaluate({ ...pair, hint: "{}", quote: "{}", watch: null }),
    reject("hint"),
  );
  assert.deepEqual(
    evaluate({ ...pair, quote: "{}", watch: null }),
    reject("quote"),
  );
  assert.deepEqual(
    evaluate({ ...pair, now: new Number(now) }),
    reject("packet"),
  );
  assert.throws(() => validate(pair.hint, "unknown"), RangeError);
  assert.deepEqual(check(Buffer.from([0xff])), reject("json"));

  // No getters, toJSON calls or accidental publication of private fields.
  let calls = 0;
  const hook = () => {
    calls++;
    return true;
  };
  for (const [build, data] of [
    [makeHint, event],
    [makeQuote, terms],
  ]) {
    for (const invalid of [
      { ...data, watch },
      { ...data, extra: undefined },
      { ...data, [Symbol()]: 1 },
      { ...data, sku: ".." },
      { ...data, version: 1.5 },
      { ...data, toJSON: hook },
      { ...data, sku: { toJSON: hook } },
      Object.defineProperty({ ...data }, "sku", { get: hook }),
      Object.assign(Object.create({ toJSON: hook }), data),
    ])
      assert.throws(() => build(invalid), TypeError);
  }
  assert.throws(
    () => makeHint({ ...event, timestamp: "2030-02-29T00:00:00Z" }),
    TypeError,
  );
  assert.throws(() => makeQuote({ ...terms, stock: 1 }), TypeError);
  assert.throws(() => makeQuote({ ...terms, total: "700000" }), TypeError);
  for (const invalid of [
    { ...watch, active: { toJSON: hook } },
    { ...watch, duplicate: 0 },
    { ...watch, extra: undefined },
    Object.defineProperty({ ...watch }, "active", { get: hook }),
    new Proxy(watch, { get: hook }),
  ])
    assert.deepEqual(evaluate({ ...pair, watch: invalid }), reject("watch"));
  assert.deepEqual(
    evaluate(Object.defineProperty({ ...pair }, "now", { get: hook })),
    reject("packet"),
  );
  assert.equal(calls, 0);
  hint.data.sku = "changed";
  assert.deepEqual(example(), cases[0].packet);
}

async function main() {
  const dir = mkdtempSync(join(tmpdir(), "offerwatch-sdk-"));
  try {
    for (const file of ["index.cjs", "index.mjs"])
      copyFileSync(join(__dirname, "../sdk/node", file), join(dir, file));
    copyFileSync(join(profile, "offerwatch.js"), join(dir, "core.cjs"));
    copyFileSync(join(profile, "example.json"), join(dir, "example.json"));
    const sdk = require(join(dir, "index.cjs"));
    const esm = await import(pathToFileURL(join(dir, "index.mjs")));
    assert.deepEqual({ ...esm }, sdk);
    test(sdk);
    console.log(
      "Node SDK passed CJS/ESM, 30 packet and split-body decisions, typed construction, privacy and raw data checks.",
    );
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
