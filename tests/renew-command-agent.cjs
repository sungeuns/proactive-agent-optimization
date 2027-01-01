"use strict";
const fs = require("node:fs"),
  os = require("node:os"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const tool = require.resolve("../tools/offerwatch_renew_command.cjs"),
  { tick } = require(tool);
const fixture = (n) =>
  fs.readFileSync(path.join(__dirname, "../examples/renew-inbox", n), "utf8");
const dir = fs.mkdtempSync(path.join(os.tmpdir(), "ow local "));
const write = (k, s) => fs.writeFileSync(path.join(dir, k), s, { mode: 0o600 });
const read = () => JSON.parse(fs.readFileSync(path.join(dir, "review.json")));
const at = 1767571205000;
const run = (clock = () => at) => {
  const view = tick(dir, clock);
  assert.deepEqual(read(), view);
  assert.equal(fs.statSync(path.join(dir, "review.json")).mode & 0o777, 0o600);
  return view;
};
const held = (clock) =>
  assert.deepEqual(run(clock), { at, mode: "hold", check: [] });
try {
  const shop = fixture("public.json"),
    watch = fixture("watch.csv");
  write("watch.csv", watch);
  write("public.json", shop);
  held();
  write("enabled", "on\n");
  assert.deepEqual(run().check, [
    "WX-105",
    "WX-104",
    "WX-103",
    "WX-102",
    "WX-101",
  ]);
  const [page] = JSON.parse(shop);
  let i = 0;
  held(() => (i++ === 0 ? at : page[2]));
  assert.equal(run(() => page[2]).mode, "hold");
  assert.equal(run(() => page[1] - 1).mode, "hold");
  write("public.json", shop.replace("95000", "95001"));
  held();
  write("public.json", shop);
  write("watch.csv", watch.replace("WX-101", "WX-102"));
  held();
  write("watch.csv", watch);
  fs.chmodSync(path.join(dir, "watch.csv"), 0o644);
  held();
  fs.chmodSync(path.join(dir, "watch.csv"), 0o600);
  fs.unlinkSync(path.join(dir, "enabled"));
  fs.symlinkSync("watch.csv", path.join(dir, "enabled"));
  held();
  fs.unlinkSync(path.join(dir, "enabled"));
  write("enabled", "on\n");
  assert.equal(run().check.length, 5);
  write("enabled", "off\n");
  const cli = spawnSync(process.execPath, [tool, dir], { encoding: "utf8" });
  assert.equal(cli.stdout, "NO_REPLY\n");
  assert.equal(cli.stderr, "");
  assert.equal(cli.status, 0);
  assert.equal(read().mode, "hold");
  assert.deepEqual(read().check, []);
  const { runs } = JSON.parse(
    fs.readFileSync(
      path.join(__dirname, "../results/measured/catch-renew-command.json"),
      "utf8",
    ),
  );
  let replayed = 0;
  for (const store of runs) {
    const seen = new Map();
    let index = 0;
    for (const e of store.events) {
      if (e.case === "restarted") index = 1;
      if (e.case === "withdraw") index = 2;
      if (e.case === "expired") index = 0;
      const data = structuredClone(store.issues[index].slice(5, 8));
      if (e.case === "corrupt") data[1][3][0][2]++;
      write("enabled", e.case === "disabled" ? "off\n" : "on\n");
      write("public.json", JSON.stringify(data));
      const entries = data[0][4].map(([sku]) =>
        [sku, store.since, 100000, seen.get(sku) || 0].join(","),
      );
      write(
        "watch.csv",
        ["sku,since_ms,cap_krw,last_alert_ms", ...entries, ""].join("\n"),
      );
      assert.deepEqual(
        run(() => e.view.at),
        e.view,
      );
      if (e.panel) for (const sku of e.view.check) seen.set(sku, e.panel[0]);
      replayed++;
    }
  }
  assert.equal(replayed, 35);
  console.log("Replayed 32 scheduled reads and 3 direct starts");
  fs.chmodSync(dir, 0o755);
  assert.throws(() => tick(dir));
  const nope = spawnSync(process.execPath, [tool, dir], { encoding: "utf8" });
  assert.equal(nope.status, 2);
  assert.equal(nope.stdout + nope.stderr, "");
  console.log(
    "Local command · fixed clock, late read, corruption, consent, private permissions, symlink and silent CLI passed",
  );
} finally {
  fs.rmSync(dir, { force: true, recursive: true });
}
