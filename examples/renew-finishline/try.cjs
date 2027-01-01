"use strict";
// Actual on-disk enrollment and separate CartChecks processes, simulated carts.
const fs = require("node:fs"),
  os = require("node:os"),
  path = require("node:path");
const { execFileSync } = require("node:child_process");
const assert = require("node:assert/strict");
const here = fs.existsSync(path.join(__dirname, "OfferWatch-CartChecks.pyz"))
  ? __dirname
  : path.join(__dirname, "../..");
const kit = here === __dirname;
const app = path.join(
  here,
  kit ? "" : "artifacts",
  "OfferWatch-CartChecks.pyz",
);
const agent = require(
  kit
    ? "./offerwatch_renew_finishline.js"
    : "../../tools/offerwatch_renew_finishline.js",
);
async function run() {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), "finishline-"));
  try {
    const db = path.join(home, "agent.db"),
      file = path.join(home, "watch.csv"),
      caps = path.join(home, "limits.csv");
    const call = (op, ...args) =>
      JSON.parse(
        execFileSync("python3", ["-I", "-B", "-S", app, op, db, ...args], {
          encoding: "utf8",
          timeout: 5000,
        }),
      );
    const start = Date.now() - 4000;
    const names = ["A", "B", "C", "D"];
    const header =
      "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms\n";
    const frame = (rev, price) =>
      names
        .map(
          (k) =>
            [
              "Pilot",
              k,
              "04524",
              rev,
              start + rev * 1000,
              price,
              4000,
              +(k !== "C" || rev !== 2),
              start + 22000,
            ].join(",") + "\n",
        )
        .join("");
    const put = (raw) => {
      fs.writeFileSync(file + ".new", header + raw, { mode: 0o600 });
      fs.renameSync(file + ".new", file);
    };
    fs.writeFileSync(
      caps,
      "sku,budget_krw\n" + names.map((k) => k + ",100000\n").join(""),
      { mode: 0o600 },
    );
    put(frame(1, 95000));
    assert.equal(call("enroll", file, caps, "--consent").count, 4);
    const current = frame(3, 96000);
    put(current);
    assert.deepEqual(call("inspect", file).items, []);
    put(frame(2, 97000) + current);
    const checks = call("inspect", file);
    assert.deepEqual(
      checks.items.map((x) => x.sku),
      ["A", "B", "D"],
    );
    call("revoke", "D");
    const latest = call("inspect", file);
    assert.deepEqual(
      latest.items.map((x) => x.sku),
      ["A", "B"],
    );
    const shown = [],
      queried = [];
    const decisions = await agent.run(
      { shop: "Pilot", zone: "04524", checks },
      {
        now: Date.now,
        allowed: (row) =>
          latest.items.some(
            (item) =>
              item.sku === row.sku &&
              item.revision === row.revision &&
              item.total === row.total,
          ) && !shown.includes(row.sku),
        async cart(request) {
          queried.push(request.sku);
          return {
            ...request,
            status: 201,
            currency: "KRW",
            total: 100000 + Number(request.sku === "B"),
          };
        },
        show: (row) => {
          shown.push(row.sku);
          return true;
        },
      },
    );
    assert.deepEqual(queried, ["A", "B"]);
    assert.deepEqual(shown, ["A"]);
    console.log(
      JSON.stringify({
        simulation: true,
        initial: [],
        afterHistory: checks.items.map((x) => x.sku),
        queried,
        decisions,
        notifications: 0,
        orders: 0,
      }),
    );
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
