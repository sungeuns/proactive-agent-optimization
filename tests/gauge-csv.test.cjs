"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const fs = require("node:fs"),
  { spawnSync } = require("node:child_process");
const { analyze, fromCSV, toCSV } = require("../tools/gauge.cjs");
const text = fs.readFileSync(require.resolve("../examples/gauge/quotes.json"), "utf8");
const first = toCSV(text).split("\r\n")[0];
test("Round-trip both WooCommerce and teaching fixture CSV in reverse order and with BOM", () => {
  for (const json of [
    text,
    fs.readFileSync(require.resolve("../examples/gauge/woocommerce.json"), "utf8"),
  ]) {
    const [, ...data] = toCSV(json).trimEnd().split("\r\n");
    const csv =
      "\ufeff" +
      [first, ...data.reverse()]
        .map((line) =>
          line
            .split(",")
            .map((s) => '"' + s + '"')
            .join(","),
        )
        .join("\n");
    assert.deepEqual(JSON.parse(fromCSV(csv)), JSON.parse(json));
    assert.deepEqual(analyze(fromCSV(csv), 10000), analyze(json, 10000));
  }
});
test("Reject gaps, duplicates, formulas, exponent notation, personal fields, invalid IDs and amounts", () => {
  for (const line of [
    "2,1,1,8,1,4",
    "1,1,2,8,1,4",
    "3,1,1,7,8,2",
    "1,1,1,1e1,1,1",
    "1,1,1,=5,2,0",
    "1,1,1,0,1,001",
    "1,1,1,1,2,99,email",
    "1,1,1,1,1,100",
    "1,1,1,1,1,",
    "1,1,1,1,1,\r",
    "1,1,0,1,2,1",
    "1,1,1,1,-2,1",
    "1,1,1,1,1,=1",
  ]) {
    assert.throws(() => fromCSV(first + "\n" + line + "\n2,1,1,1,2,0"));
  }
  assert.throws(() => fromCSV("extra," + toCSV(text)));
  assert.throws(() => fromCSV(first + "\n1,1,1,1,1,0\n2,1,1,2,2,0\n\n"));
});
test("Sample CSV is ready for a seller spreadsheet and the same CLI", (t) => {
  const file = require.resolve("../examples/gauge/quotes.csv");
  const csv = fs.readFileSync(file, "utf8");
  assert.equal(csv.replace(/\r\n/g, "\n"), toCSV(text).replace(/\r\n/g, "\n"));
  const dir = fs.mkdtempSync(require("node:path").join(require("node:os").tmpdir(), "gauge-csv-"));
  const out = require("node:path").join(dir, "result.json");
  const fd = fs.openSync(out, "wx", 0o600);
  t.after(() => {
    fs.closeSync(fd);
    fs.unlinkSync(out);
    fs.rmdirSync(dir);
  });
  const res = spawnSync(
    process.execPath,
    [require.resolve("../tools/gauge.cjs"), "--allow-local", file, "10000"],
    { env: {}, stdio: ["ignore", fd, "inherit"] },
  );
  assert.ifError(res.error);
  assert.equal(res.status, 0);
  assert.deepEqual(JSON.parse(fs.readFileSync(out, "utf8")), analyze(text, 10000));
});
