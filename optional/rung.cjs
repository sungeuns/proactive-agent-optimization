"use strict";
const path = require("node:path"),
  fs = require("node:fs"),
  assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const sample = require("../results/measured/rung-store.json");
const P = require("../tools/patrol.cjs");
const R = require("../tools/rung.js");
const S = require("../tools/stamp.js");
const U = require("../tools/rung_study.js");
const { watch } = require("../tools/stamp_agent.cjs");
const { policy } = require("../tools/stamp_run.cjs");
const file = (name) => path.join(__dirname, "..", name);
const digest = (name) =>
  createHash("sha256")
    .update(fs.readFileSync(file(name)))
    .digest("hex");
async function run() {
  const out = {
    plan: digest("research/rung-plan.ko.md"),
    source: digest("results/measured/rung-store.json"),
    stores: [],
    paths: 0,
    turns: 0,
  };
  const schedules = ["all", "miss", "alternate", "sparse"];
  for (const store of sample.stores) {
    const recorder = P.recorder();
    store.samples.forEach(recorder.push);
    const trace = recorder.finish(),
      summary = {};
    for (const zone of ["special", "default"]) {
      const frames = P.project(trace, zone);
      const market = ["shop", "day", "KRW", zone];
      const skus = store.samples[0][2].items.map((row) => row[0]);
      const area = (summary[zone] = {});
      for (const g of sample.quanta) {
        const byMask = (area[g] = {}),
          bundle = U.build(frames, g);
        let state = null;
        const texts = frames.map((frame, t) => {
          state = S.next(state, {
            approved: true,
            market,
            at: 10000 + t,
            until: 50000,
            rows: frame.map((q, i) => [skus[i], ...(q ?? [null, null])]),
          });
          return Object.fromEntries(R.modes.map((k) => [k, R.pack(state, R.spec(k, g))]));
        });
        for (const mask of schedules) {
          const visible = U.visible(frames.length, mask),
            group = (byMask[mask] = {});
          for (const budget of sample.budgets) {
            const { totals, records } = U.compare(bundle, visible, budget);
            const groupRow = (group[budget] = totals);
            assert.equal(groupRow.known, skus.length);
            for (const record of records)
              for (const k of R.modes) {
                const idx = record.index,
                  item = skus[idx];
                const config = {
                  ...policy(R.method(k, g), item, 10000, 50000),
                  checks: 1,
                  market,
                  budget,
                };
                let saved,
                  checked = -1,
                  shown = -1;
                out.paths++;
                for (const t of visible) {
                  const args = {
                    text: texts[t][k],
                    clock: () => 12000 + t,
                    signal: new AbortController().signal,
                    save: (v) => {
                      saved = JSON.parse(JSON.stringify(v));
                    },
                    quote: (request) => {
                      assert.equal(checked, -1);
                      assert.equal(saved.state.spent, 1);
                      assert.equal(request.item, item);
                      assert.equal(request.rev, t + 1);
                      const [sku, ...amounts] =
                        store.carts[t][zone === "special" ? "63122" : "04524"][idx];
                      assert(sku === item && amounts.every((x) => x !== null));
                      checked = t;
                      return {
                        forRequest: request,
                        observedAt: 12000 + t,
                        row: [sku, ...amounts.map(Number)],
                      };
                    },
                    report: (n) => {
                      assert.equal(shown, -1);
                      assert(
                        saved.state.done && n.item === item && n.rev === t + 1 && n.total <= budget,
                      );
                      assert.equal(n.total, frames[t][idx][0] + frames[t][idx][1]);
                      shown = t;
                    },
                  };
                  await watch(config, saved).accept(args);
                  const replay = await watch(config, saved).accept(args);
                  assert(["duplicate", "closed"].includes(replay));
                  out.turns++;
                  if (checked >= 0) break;
                }
                assert.equal(checked, record.attempts[k]);
                const cart = checked === -1 ? null : frames[checked][idx];
                assert.equal(shown, cart && cart[0] + cart[1] <= budget ? checked : -1);
              }
          }
        }
      }
    }
    out.stores.push(summary);
  }
  const name = "results/rung.json",
    raw = JSON.stringify(out) + "\n";
  if (process.argv[2] === "--record") fs.writeFileSync(file(name), raw, { flag: "wx" });
  else assert.equal(process.argv[2], "--check");
  assert.equal(raw, fs.readFileSync(file(name), "utf8"));
  console.log(out.paths, "watches", out.turns, "turns", digest(name));
}
run().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
