"use strict";
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const dir = "/tmp/workspace";

async function run() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.cwd(), dir);
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  const { n: read, t: write } =
    await import("/lab/openclaw/dist/tools-Bm8a3Kze.mjs");
  const reader = read(dir),
    writer = write(dir);
  const rows = [];
  for (const count of [32, 512, 2048, 4096]) {
    for (const reversed of [false, true]) {
      const path = dir + "/group" + count + "-" + Number(reversed) + ".jsonl";
      if (!process.argv[2]) {
        const records = Array.from({ length: count }, (_, i) =>
          JSON.stringify({
            job: String(i + 1).padStart(4, "0"),
            sku: "Q7",
            sale: "A1",
            rev: 2,
            used: i % 2 === 0,
            expires: 60,
            cap: 100000,
          }),
        );
        await writer.execute("save", {
          path,
          content: (reversed ? records.reverse() : records).join("\n"),
        });
        continue;
      }
      async function page(extra) {
        const reply = await reader.execute("page", { path, ...extra });
        const body = reply.content.map((c) => c.text).join("\n");
        const keys = body
          .split("\n")
          .filter((l) => l.startsWith("{") && l.endsWith("}"))
          .map((l) => Number(JSON.parse(l).job));
        const first = keys[0],
          last = keys.at(-1);
        assert.ok(keys.length);
        assert.ok(keys.every((v, i) => v === first + i * (reversed ? -1 : 1)));
        return {
          first,
          last,
          lines: keys.length,
          bytes: Buffer.byteLength(body),
        };
      }
      const whole = await page({});
      const directed = [];
      for (const offset of [1, count / 2, count])
        directed.push(await page({ offset, limit: 1 }));
      rows.push({ count, reversed, whole, directed });
    }
  }
  if (process.argv[2]) return { pid: process.pid, rows };
  const result = JSON.parse(
    execFileSync("/lab/node", ["/lab/worker.cjs", "restore"], {
      timeout: 30000,
      encoding: "utf8",
    }),
  );
  assert.notEqual(result.pid, process.pid);
  return {
    node: process.versions.node,
    writer: process.pid,
    reader: result.pid,
    rows: result.rows,
  };
}
run()
  .then((v) => process.stdout.write(JSON.stringify(v)))
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
