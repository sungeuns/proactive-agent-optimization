"use strict";
// Test the published files in place, without browser, SDK or package dependencies.
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const dir = path.resolve(__dirname, "..", "docs/spec/0.2");
const load = (name) => readFileSync(path.join(dir, name), "utf8");
const { check, validate } = require(path.join(dir, "offerwatch.js"));
const browser = { TextEncoder };
vm.runInNewContext(load("offerwatch.js"), browser, {
  codeGeneration: { strings: false, wasm: false },
});
const vectors = JSON.parse(load("cases.json"));
const example = JSON.parse(load("example.json"));
assert.deepEqual(vectors[0].packet, example);
assert.equal(new Set(vectors.map(({ id }) => id)).size, vectors.length);
const encode = JSON.stringify;
const observations = vectors.map(({ id, packet, expected }) => ({
  id,
  raw: encode(packet),
  expected,
}));

function append(id, raw, label) {
  const [decision, reason] = label.split("/");
  observations.push({ id, raw, expected: { decision, reason } });
}

const ok = "candidate/eligible",
  invalid = "reject/json";
const raw = encode(example);
const envelope = "reject/packet";
const altered = (target, patch) => {
  const packet = structuredClone(example);
  Object.assign(packet[target], patch);
  return encode(packet);
};
const date = (timestamp) => altered("hint", { timestamp });

append("JSON whitespace", "\t\r\n" + raw + " ", ok);
append("escaped key", raw.replace('"now"', '"n\\u006fw"'), ok);
append("escaped value", raw.replace('"Q"', '"\\u0051"'), ok);
append("max bytes", raw.padEnd(16384), ok);
append("eight levels", "[".repeat(8) + "]".repeat(8), envelope);
append("valid scalar", '"\\ud83d\\ude00"', envelope);
append("prototype field", '{"__proto__":{"active":true}}', envelope);
append(
  "max integer",
  altered("quote", { version: Number.MAX_SAFE_INTEGER }),
  ok,
);
append("boolean time", encode({ ...example, now: true }), envelope);
append("ceiling equality", altered("watch", { ceiling: 700000 }), ok);

for (const [i, bad] of [
  "",
  raw.padEnd(16385),
  '"' + "한".repeat(5461) + '"',
  "\ufeff" + raw,
  "\u00a0" + raw,
  raw + raw,
  raw.slice(0, -1) + ",}",
  "[1,]",
  "[".repeat(9) + "]".repeat(9),
  '{"a":0,"a":1}',
  '{"\\u0061":1,"a":1}',
  '{"a":["\\ud800"]}',
  '{"\\udfff":1}',
  raw.replace('"sku":', '"sku":"other","s\\u006bu":'),
  raw.replace('"now":', '"now":1,"now":'),
  raw.replace('"total":', '"total":1,"total":'),
  raw.replace('"active":', '"active":false,"active":'),
  ...[
    "-0",
    "-1",
    "01",
    "+1",
    "2.0",
    "2e0",
    "2E-0",
    "9007199254740992",
    "NaN",
    "Infinity",
  ].map((n) => raw.replace('"version":2', '"version":' + n)),
].entries())
  append("wire-" + i, bad, invalid);

for (const timestamp of [
  "0000-01-01T00:00:00Z",
  "1900-02-29T00:00:00Z",
  "2030-04-31T00:00:00Z",
  "2030-01-01T24:00:00Z",
  "2030-01-01T00:00:60Z",
  "2030-01-01t00:00:00z",
  "2030-01-01T00:00:00.000Z",
  "2030-01-01T00:00:00+00:00",
])
  append(timestamp, date(timestamp), "reject/hint");
for (const timestamp of [
  "0001-01-01T00:00:00Z",
  "2000-02-29T12:00:00Z",
  "9999-12-31T23:59:59Z",
])
  append(timestamp, date(timestamp), "reject/time");
append("age zero", date("2030-01-01T00:00:05Z"), ok);
for (const eventId of ["", ".", "..", "x".repeat(65), "x\n", "한", null, 2]) {
  append("id " + encode(eventId), altered("hint", { eventId }), "reject/hint");
}
append("64 character ID", altered("hint", { eventId: ".".repeat(64) }), ok);
append("stock digit", altered("quote", { stock: 1 }), "reject/quote");
append("total boolean", altered("quote", { total: true }), "reject/quote");
append("ceiling null", altered("watch", { ceiling: null }), "reject/watch");
append(
  "completed and inactive",
  altered("watch", { active: false, completed: true }),
  "silent/revoked",
);
append(
  "expired and sold out",
  altered("quote", { stock: false, valid_until: example.now }),
  "silent/expired",
);

function compare(rows) {
  for (const { id, raw, expected } of rows) {
    assert.deepEqual(check(raw), expected, id);
    // The browser global returns plain values from a separate realm.
    assert.deepEqual({ ...browser.OfferWatch.check(raw) }, expected, id);
  }
}
compare(observations);
assert.throws(
  () =>
    compare([
      {
        ...observations[0],
        expected: { decision: "silent", reason: "revoked" },
      },
    ]),
  assert.AssertionError,
);
for (const s of ['"\ud800"', '"\udfff"', null, example])
  assert.deepEqual(check(s), { decision: "reject", reason: "json" });

function run(cmd, args, input, exit = 0) {
  const result = spawnSync(cmd, args, { input, cwd: dir, timeout: 10000 });
  assert.ifError(result.error);
  assert.equal(result.status, exit, result.stderr.toString());
  return result.stdout;
}
const python = process.env.PYTHON || "python3";
const py = ["-I", "-B", "-S"];
const pyCli = [...py, "offerwatch.py"];
const jsCli = ["offerwatch.js"];
for (const kind of ["hint", "quote"]) {
  const published = load(kind + ".json");
  assert.deepEqual(JSON.parse(published), example[kind]);
  const valid = { decision: "valid", reason: kind };
  const wrong = { decision: "reject", reason: kind };
  const malformed = { decision: "reject", reason: "json" };
  const duplicate = published.replace('"sku":', '"sku":"other","s\\u006bu":');
  const bad =
    kind === "hint"
      ? { ...example.hint, timestamp: "2030-02-29T12:00:00Z" }
      : { ...example.quote, currency: "USD" };
  // A syntactically valid message can be old, out of stock and out of scope.
  const old =
    kind === "hint"
      ? {
          ...example.hint,
          timestamp: "1970-01-01T00:00:00Z",
          data: { ...example.hint.data, sku: "other" },
        }
      : { ...example.quote, valid_until: 1, merchant: "other", stock: false };
  for (const [text, expected] of [
    [published, valid],
    [encode(old), valid],
    [encode(bad), wrong],
    [raw, wrong],
    [duplicate, malformed],
    [Buffer.from([0xff]), malformed],
  ]) {
    if (typeof text === "string") {
      assert.deepEqual(validate(text, kind), expected);
      assert.deepEqual(
        { ...browser.OfferWatch.validate(text, kind) },
        expected,
      );
    }
    for (const [cmd, args] of [
      [python, pyCli],
      [process.execPath, jsCli],
    ]) {
      const status = expected.decision === "reject" ? 1 : 0;
      assert.deepEqual(
        JSON.parse(run(cmd, [...args, "--" + kind], text, status)),
        expected,
      );
    }
  }
  for (const { id, packet, expected } of vectors) {
    if (!Object.hasOwn(packet, kind)) continue;
    const actual = validate(encode(packet[kind]), kind);
    assert.deepEqual(actual, expected.reason === kind ? wrong : valid, id);
  }
}
assert.throws(() => validate(raw, "watch"), RangeError);
const fromPython = run(python, [...pyCli, "--example"]);
const fromJS = run(process.execPath, [...jsCli, "--example"]);
assert.deepEqual(JSON.parse(fromPython), example);
assert.deepEqual(JSON.parse(fromJS), example);
assert.deepEqual(
  JSON.parse(run(process.execPath, jsCli, fromPython)),
  vectors[0].expected,
);
assert.deepEqual(JSON.parse(run(python, pyCli, fromJS)), vectors[0].expected);
for (const [cmd, args] of [
  [python, pyCli],
  [process.execPath, jsCli],
]) {
  for (const id of ["revoked", "behind", "wrong-scope"]) {
    const { raw, expected } = observations.find((row) => row.id === id);
    const status = expected.decision === "reject" ? 1 : 0;
    assert.deepEqual(JSON.parse(run(cmd, args, raw, status)), expected);
  }
  const junk = Buffer.from([34, 0xed, 0xa0, 0x80, 34]);
  for (const data of [junk, "\ufeff" + raw, raw.padEnd(16385)]) {
    assert.deepEqual(JSON.parse(run(cmd, args, data, 1)), {
      decision: "reject",
      reason: "json",
    });
  }
}
const answers = JSON.parse(
  run(
    python,
    [
      ...py,
      "-c",
      [
        "import json,sys,runpy",
        "check = runpy.run_path('offerwatch.py')['check']",
        "print(json.dumps([check(s.encode('utf-8')) for s in json.load(sys.stdin.buffer)]))",
      ].join("\n"),
    ],
    encode(observations.map((o) => o.raw)),
  ),
);
assert.deepEqual(
  answers,
  observations.map((o) => o.expected),
);
console.log(
  "OfferWatch 0.2 passed",
  vectors.length,
  "published cases and",
  observations.length - vectors.length,
  "extra observations in Node, browser global and Python. Hint, quote, cross-CLI inputs and failure controls passed.",
);
