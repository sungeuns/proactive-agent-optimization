"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const S = require("../tools/stamp.js");
const { build, compare } = require("../tools/stamp_replay.js");
const { recorder, project } = require("../tools/patrol.cjs");
const { watch } = require("../tools/stamp_agent.cjs");
const { policy } = require("../tools/stamp_run.cjs");
const root = path.resolve(__dirname, "..");
const digest = (name) =>
  createHash("sha256")
    .update(fs.readFileSync(path.join(root, name)))
    .digest("hex");
const sample = require("../results/measured/stamp-store.json");
async function run(limits = false) {
  const output = path.join(root, limits ? "results/stamp-limits.json" : "results/stamp.json");
  const data = {
    plan: digest("research/stamp-plan.ko.md"),
    source: digest("results/measured/stamp-store.json"),
    stores: [],
  };
  if (limits) data.exploratory = true;
  let turns = 0;
  for (const shop of sample.stores) {
    const log = recorder();
    shop.samples.forEach(log.push);
    const trace = log.finish(),
      store = {};
    for (const zone of ["special", "default"]) {
      const code = zone === "special" ? "63122" : "04524";
      const frames = project(trace, zone),
        bundle = build(frames),
        area = {};
      const keys = shop.samples[0][2].items.map((r) => r[0]);
      const market = ["shop", "day", "KRW", zone];
      let state = null;
      const snapshots = frames.map((frame, i) => {
        state = S.next(state, {
          approved: true,
          market,
          at: 10000 + i,
          until: 50000,
          rows: frame.map((q, k) => [keys[k], ...(q ?? [null, null])]),
        });
        return Object.fromEntries(S.methods.map((m) => [m, S.pack(state, m)]));
      });
      for (const [name, visible] of Object.entries(sample.masks)) {
        const caps = limits
          ? Array.from({ length: frames.length }, (_, i) => i + 1)
          : [frames.length];
        if (limits) area[name] = {};
        for (const cap of caps) {
          const comparison = compare(bundle, visible, sample.budget, cap);
          for (const r of comparison.records)
            for (const method of S.methods) {
              const item = keys[r.index];
              const config = { ...policy(method, item, 10000, 50000), market, checks: cap };
              const observed = { detected: -1, stepsChecked: [] };
              let saved;
              for (const t of visible) {
                const w = watch(config, saved);
                const args = {
                  text: snapshots[t][method],
                  signal: new AbortController().signal,
                  clock: () => 12000 + t,
                  save(s) {
                    saved = JSON.parse(JSON.stringify(s));
                  },
                  quote(request) {
                    assert.equal(request.rev, t + 1);
                    assert.equal(request.item, item);
                    const [sku, ...values] = shop.carts[t][code][r.index];
                    assert.equal(sku, item);
                    assert(values.every((v) => v !== null));
                    observed.stepsChecked.push(t);
                    return {
                      forRequest: request,
                      observedAt: 12000 + t,
                      row: [item, ...values.map(Number)],
                    };
                  },
                  report(n) {
                    assert.equal(n.item, item);
                    assert.equal(n.rev, t + 1);
                    assert.equal(n.total, Number(shop.carts[t][code][r.index][2]));
                    assert.equal(observed.detected, -1);
                    observed.detected = t;
                  },
                };
                await w.accept(args);
                assert(["duplicate", "closed"].includes(await watch(config, saved).accept(args)));
                turns++;
                if (observed.detected >= 0 || (limits && observed.stepsChecked.length === cap))
                  break;
              }
              assert.deepEqual(observed, r.decisions[method]);
            }
          if (limits)
            area[name][cap] = Object.fromEntries(
              S.methods.map((m) => {
                const { timely, found, checks } = comparison.totals.policies[m];
                return [m, { timely, found, checks }];
              }),
            );
          else area[name] = comparison.totals;
        }
      }
      store[zone] = area;
    }
    data.stores.push(store);
  }
  data.turns = turns;
  const text = JSON.stringify(data, null, limits ? 0 : 2) + "\n";
  if (process.argv[2] === "--record") fs.writeFileSync(output, text, { flag: "wx" });
  else assert.equal(process.argv[2], "--check");
  assert.equal(text, fs.readFileSync(output, "utf8"));
  console.log(
    "Stamp",
    turns,
    "restored turns and duplicate deliveries",
    digest(path.relative(root, output)),
  );
}
module.exports = { run };
if (require.main === module)
  run().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
