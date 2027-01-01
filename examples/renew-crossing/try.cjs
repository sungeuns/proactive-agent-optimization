"use strict";
// Single-device offline exercise. Temporary private state, no sockets or orders.
const fs = require("node:fs"),
  os = require("node:os"),
  path = require("node:path");
const { execFileSync } = require("node:child_process");
const assert = require("node:assert/strict");
const local = (n) => path.join(__dirname, n);
const flat = fs.existsSync(local("offerwatch_renew_crossing.js"));
const app = local(
  (flat ? "" : "../../artifacts/") + "OfferWatch-CartChecks.pyz",
);
const tool = (n) =>
  require(
    local((flat ? "" : "../../tools/") + "offerwatch_renew_" + n + ".js"),
  );
const { publish } = tool("crossing_publish"),
  { attach } = tool("crossing_check"),
  { run } = tool("finishline");
async function exercise(dir) {
  const db = path.join(dir, "watch.db"),
    csv = path.join(dir, "public.csv"),
    limits = path.join(dir, "limits.csv");
  const call = (op, ...args) =>
    JSON.parse(
      execFileSync("python3", ["-I", "-B", "-S", app, op, db, ...args], {
        timeout: 5000,
      }),
    );
  const t = Date.now() - 300;
  const read = (n) =>
    fs
      .readFileSync(local(n + ".csv"), "utf8")
      .replace(/\d{13}/g, (ms) => String(Number(ms) - 1800000000000 + t));
  const prices = read("prices"),
    receipts = read("receipts");
  const skus = ["OW-A", "OW-B", "OW-C"];
  const scope = {
    shop: "Lab",
    zone: "04524",
    revision: 3,
    issued: t,
    until: t + 25000,
    now: Date.now(),
  };
  const body = publish(prices, receipts, scope);
  const opening =
    prices.split("\n")[0] +
    "\n" +
    skus
      .map(
        (k) =>
          ["Lab", k, "04524", 1, t - 2000, 96000, 4000, 1, t + 24000].join(
            ",",
          ) + "\n",
      )
      .join("");
  fs.writeFileSync(
    limits,
    "sku,budget_krw\n" + skus.map((k) => k + ",100000\n").join(""),
    { mode: 0o600 },
  );
  fs.writeFileSync(csv, opening);
  call("enroll", csv, limits, "--consent");
  let previous = null;
  async function readOnce(current) {
    const gate = attach(
      body,
      { ...scope, html: false },
      {
        now: Date.now,
        publicTerms: true,
        previous,
        previousBody: body,
        allowed: () => true,
        recheck: async () => current === body,
      },
    );
    previous = gate.stamp;
    fs.writeFileSync(csv, opening + gate.csv.slice(gate.csv.indexOf("\n") + 1));
    const checks = call("inspect", csv);
    for (const r of checks.items) r.until = Math.min(gate.end, r.until);
    const shown = [];
    await run(
      { ...scope, checks },
      {
        now: Date.now,
        cart: gate.cart,
        allowed: gate.allowed,
        show: (r) => {
          shown.push(r.sku);
          return true;
        },
      },
    );
    gate.close();
    return { checks: checks.items.map((r) => r.sku), shown };
  }
  const first = await readOnce(body),
    edited = await readOnce(body.replace(",201,100000,", ",201,100001,"));
  call("revoke", "OW-A");
  const revoked = await readOnce(body);
  assert.deepEqual(first, { checks: skus, shown: ["OW-A"] });
  assert.deepEqual(edited.shown, []);
  assert.deepEqual(revoked, { checks: skus.slice(1), shown: [] });
  return {
    simulation: true,
    first,
    edited,
    revoked,
    orders: 0,
    notifications: 0,
  };
}
(async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "crossing-"));
  try {
    console.log(JSON.stringify(await exercise(dir)));
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
})().catch((e) => {
  console.error(e.message);
  process.exitCode = 1;
});
