"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  os = require("node:os"),
  { spawnSync } = require("node:child_process");
const standalone = path.basename(__filename) === "check.cjs";
const location = (name) => path.join(__dirname, name);
const core = require(
  standalone
    ? "./offerwatch_renew_encore.js"
    : "../tools/offerwatch_renew_encore.js",
);
const cli = location(
  standalone ? "agent.cjs" : "../tools/offerwatch_renew_encore_cli.cjs",
);
const sample = (name) =>
  location((standalone ? "" : "../examples/renew-encore/woo/") + name + ".csv");
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "encore-"));
const local = process.argv.includes("--local") ? require(cli) : null;
function save(name, content) {
  const file = path.join(tmp, name);
  fs.writeFileSync(file, content, { mode: 0o600, flag: "wx" });
  return file;
}
function call(...args) {
  if (local) return local(args);
  const r = spawnSync(process.execPath, [cli, ...args], { encoding: "utf8" });
  if (r.error) throw r.error;
  assert.equal(r.status, 0, r.stderr);
  return r.stdout;
}
function reject(...args) {
  if (local) return assert.throws(() => local(args));
  const r = spawnSync(process.execPath, [cli, ...args], { encoding: "utf8" });
  if (r.error) throw r.error;
  assert.equal(r.status, 2);
  assert.equal(r.stdout, "");
  assert.equal(r.stderr, "hold\n");
}
function csv(v, origin = 1234) {
  return (
    [
      core.header,
      ...v.map((x, i) =>
        [
          "M",
          "A",
          "01234",
          i + 1,
          origin + 10 * i,
          x || 300,
          0,
          +!!x,
          origin + 10 * i + 20000,
        ].join(","),
      ),
    ].join("\n") + "\n"
  );
}
const pub = (v, start, mode) =>
  core.read(
    core.serialize(core.publish(core.series(csv(v, start)), v.length, mode)),
  );
const mark = (p) => core.remember(p, "sku,budget_krw\nA,100\n");
try {
  const input = sample("current"),
    limit = save("my.csv", fs.readFileSync(sample("limits")));
  const first = save("first", call("publish", input, "2", "html"));
  const book = save("book", call("remember", first, limit, "--shown"));
  reject("remember", first, limit);
  fs.chmodSync(limit, 0o644);
  reject("remember", first, limit, "--shown");
  const json = save("final", call("publish", input, "latest", "json"));
  const table = save("table", call("publish", input, "4", "html"));
  const result = call("review", json, book);
  assert.equal(result, call("review", table, book));
  const items = JSON.parse(result).items;
  assert.equal(items.length, 16);
  assert.equal(items.filter((x) => x.one).length, 8);
  assert.equal(items.filter((x) => x.two).length, 0);
  assert(!result.includes("budget"));
  reject("confirm", json, book, "CL-101", "2", "--shown");
  reject("confirm", json, book, "CL-101", "1");
  reject("confirm", json, book, "SKU-012", "1", "--shown");
  const next = save(
    "next",
    call("confirm", json, book, "CL-101", "1", "--shown"),
  );
  const updated = JSON.parse(call("review", table, next)).items;
  assert.equal(updated.filter((x) => x.one).length, 7);
  assert.equal(updated.find((x) => x.sku === "CL-101").one, null);
  reject("review", first, next);
  reject("publish", input, "3", "xml");
  reject("review", save("bad", "<table><tr><td>wrong</td></tr></table>"), next);
  const local = mark(pub([102, 100]));
  const x = [102, 100, 110, 105, 100];
  const query = (v, m) => core.review(pub(v, undefined, m), local)[0];
  assert.deepEqual(query(x).two, [3, 105]);
  assert.equal(query(x, "last").two, null);
  assert.deepEqual(query(x, "lastPair").two, [3, 105]);
  assert.equal(query([102, 100, 110, null, 105, 100]).two, null);
  assert.equal(query([102, 100, null, 100]).one, null);
  assert.equal(query([102, 100, 105, 101]).one, null);
  assert.equal(query([102, 100, 110, null]).one, null);
  assert.equal(query([102, 100, 100, 99]).one, null);
  assert.throws(() => query([102, 110, 105, 100]));
  assert.throws(() => core.review(pub(x, 1235), local));
  const again = core.confirm(pub(x), local, "A", 2);
  assert.equal(core.review(pub([...x, 100]), again)[0].one, null);
  assert.deepEqual(
    core.review(pub([...x, 111, 103, 100]), again)[0].two,
    [6, 103],
  );
  const raw = csv(x);
  for (const s of [
    raw.replace(",2,", ",3,"),
    raw.replace(",A,", ",a,"),
    raw.replace("01234", "12345"),
    raw.replace("100,0", "1e2,0"),
    raw.replace(",A,", ",+A,"),
    raw.replace(",1,1234", ",1,1334"),
  ])
    assert.throws(() => core.series(s));
  const d = core.publish(core.series(raw));
  for (const row of [
    ["D", 1, "1.2.0", "1.1.1"],
    ["D", 1, "1.1.1", "1.1"],
    ["R", 1, 4, 101, 2000000, 1, 1],
    ["W", 2, 2, 106],
    ["W", 1, 4, -1],
    ["W", 1, 5, 106],
  ]) {
    for (const h of [false, true])
      assert.throws(() =>
        core.read(core.serialize([...d.slice(0, 2), row], h)),
      );
  }
  for (const h of [false, true]) {
    assert.throws(() => core.read(core.serialize(d, h) + " "));
    assert.throws(() =>
      core.read(core.serialize(d, h).replace("01234", "0000a")),
    );
  }
  console.log(
    "Offline replays passed. Two formats, explicit confirmation, 8 to 7 pending checks, no automatic send.",
  );
} finally {
  fs.rmSync(tmp, { recursive: true, force: true });
}
