"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { join } = require("node:path");
const { tmpdir } = require("node:os");
const fs = require("node:fs");
const { gzipSync, gunzipSync } = require("node:zlib");
const { spawnSync } = require("node:child_process");
const A = require("../tools/aisle.js");
const agent = require("../tools/aisle_agent.cjs");
const cli = join(__dirname, "../tools/aisle_folder.cjs");
const { inspect } = require(cli);
const scope = { store: "demo", country: "KR", currency: "KRW", edition: "one" };
const now = Math.floor(Date.now() / 1000);
const spec = { v: 1, scope, step: now - 60, observedAt: now - 60, validUntil: now + 600, parts: 4 };
const rows = [
  ["LAMP", "98000"],
  ["BAG", "6500"],
  ["PENCIL", "2000"],
];
const file = (sku) => A.name(4, A.group(sku, 4));
function sample(t, prices = rows, metadata = spec) {
  const root = fs.mkdtempSync(join(fs.realpathSync(tmpdir()), "aisle-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const write = (name, body) => fs.writeFileSync(join(root, name), body);
  const pack = agent.pack(A.create({ ...metadata, approved: true, prices }));
  const raw = JSON.stringify(metadata, null, 2) + "\n";
  write("catalog.json", raw);
  for (const [name, body] of pack) write(name, body);
  return { root, write, pack, raw };
}
const run = (...args) => spawnSync(process.execPath, [cli, ...args], { encoding: "utf8" });

test("CLI full report omits rows and selected results disclose only exact matches", (t) => {
  const { root } = sample(t);
  const full = run("check", root);
  assert.equal(full.status, 0, full.stderr);
  assert.deepEqual(JSON.parse(full.stdout), {
    scope,
    step: spec.step,
    observedAt: spec.observedAt,
    validUntil: spec.validUntil,
    parts: 4,
    checked: 4,
    products: 3,
  });
  const subset = run("check", root, "LAMP", "LAMP");
  assert.equal(subset.status, 0, subset.stderr);
  assert.match(subset.stderr, /셸 기록.*알림 후보/);
  assert.deepEqual(JSON.parse(subset.stdout).candidates, [rows[0]]);
  assert.equal(JSON.parse(subset.stdout).checked, 1);
  assert.equal(JSON.parse(subset.stdout).requested, 1);
  assert.deepEqual(inspect(root, ["lamp"]).candidates, []);
  assert.deepEqual(inspect(root, ["PENCIL", "LAMP"]).candidates, [rows[2], rows[0]]);
  assert.equal(run("other", root).status, 1);
  assert.equal(inspect(sample(t, []).root).products, 0);
  assert.equal(inspect(sample(t, rows, { ...spec, parts: 256 }).root, ["LAMP"]).checked, 1);
});

test("only requested groups need valid bodies, full checks need every file", (t) => {
  const { root, write } = sample(t);
  assert.notEqual(file("PENCIL"), file("LAMP"));
  write(file("PENCIL"), "truncated");
  for (const missing of [false, true]) {
    if (missing) fs.unlinkSync(join(root, file("PENCIL")));
    assert.equal(inspect(root, ["LAMP"]).checked, 1);
    assert.throws(() => inspect(root));
    const fail = run("check", root, "LAMP", "PENCIL");
    assert.equal(fail.status, 1);
    assert.equal(fail.stdout, "");
    assert.doesNotMatch(fail.stderr, /PENCIL|LAMP|98000/);
  }
  assert.throws(() => inspect(root, ["../escape"]));
});

test("catalog shape, freshness, duplicate keys and byte bounds", (t) => {
  const { root, write, raw } = sample(t);
  for (const data of [
    raw.replace('"v": 1', '"v": 1,"v": 1'),
    " ".repeat(4100) + raw,
    raw.slice(0, -2),
    ...[
      { v: 2 },
      { parts: 8 },
      { step: spec.step - 1 },
      { extra: "x" },
      { scope: { ...scope, other: "y" } },
      { scope: { ...scope, store: "../bad" } },
    ].map((change) => JSON.stringify({ ...spec, ...change })),
  ]) {
    write("catalog.json", data);
    assert.throws(() => inspect(root));
  }
  for (const meta of [{ validUntil: now }, { step: now + 300, observedAt: now + 300 }]) {
    const expired = sample(t, rows, { ...spec, ...meta });
    assert.throws(() => inspect(expired.root, ["LAMP"]));
  }
});

test("reject bad framing, wrong scope, mixed dates, wrong group and invalid price", (t) => {
  const { root, pack, write } = sample(t);
  const name = file("LAMP"),
    good = pack.get(name);
  const changed = (...args) =>
    gzipSync(
      gunzipSync(good)
        .toString()
        .replace(...args),
    );
  const crc = Buffer.from(good);
  crc[crc.length - 8] ^= 1;
  for (const body of [
    good.subarray(0, -1),
    crc,
    Buffer.alloc(0),
    Buffer.concat([good, Buffer.alloc(1)]),
    Buffer.concat([good, gzipSync("")]),
    pack.get(file("PENCIL")),
    changed("demo", "other"),
    changed(String(spec.step), String(spec.step - 1)),
    changed("98000", "98000.0"),
    changed("LAMP", "PENCIL"),
    changed("LAMP", "../file"),
    gzipSync(Buffer.alloc(16 * 1024 * 1024 + 1)),
  ]) {
    write(name, body);
    assert.throws(() => inspect(root, ["LAMP"]));
  }
});

test("case collisions across groups, unrecognized files and symlinks fail closed", (t) => {
  const { root, write, pack } = sample(t);
  const alt = ["lamp", "Lamp", "lAmp", "laMp", "lamP"].find((code) => file(code) !== file("LAMP"));
  assert.ok(alt);
  write(
    file(alt),
    agent.pack(A.create({ ...spec, prices: [[alt, "1"]], approved: true })).get(file(alt)),
  );
  assert.throws(() => inspect(root));
  assert.throws(() => inspect(root, [alt, "LAMP"]));
  write(file(alt), pack.get(file(alt)));
  write("extra", "ignored?");
  assert.throws(() => inspect(root));
  fs.unlinkSync(join(root, "extra"));
  const link = join(root, "link");
  fs.symlinkSync(root, link, "dir");
  assert.throws(() => inspect(link));
  fs.unlinkSync(link);
  for (const name of [file("LAMP"), "catalog.json"]) {
    const path = join(root, name);
    const saved = fs.readFileSync(path);
    fs.unlinkSync(path);
    fs.symlinkSync(join(root, file("PENCIL")), path);
    assert.throws(() => inspect(root, ["LAMP"]));
    fs.unlinkSync(path);
    write(name, saved);
  }
  assert.equal(inspect(root).products, 3);
});
