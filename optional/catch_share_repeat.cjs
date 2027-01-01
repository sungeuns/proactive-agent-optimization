"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  path = require("node:path"),
  { createHash } = require("node:crypto"),
  { gzipSync } = require("node:zlib"),
  { execFileSync } = require("node:child_process");
const board = require("../tools/catch-share.js"),
  events = require("../tools/catch-share-repeat.js");
const ref = require("../results/measured/catch-cross.json").fuels.Unleaded;
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "results/measured/catch-share-repeat.json"),
  scope = "QLD:ULP:tenths";
const pin = "bb2c857a8f0150dbf5f2d77509132d9ee2a62a9905fc240845c8e09b590aa01f",
  offsets = [0, 15, 16, 59, 60],
  cuts = [0, 20];
const sha = (raw) => createHash("sha256").update(raw).digest("hex");
const count = (msg) => gzipSync(JSON.stringify(msg), { level: 6 }).length;
const clone = (obj) => JSON.parse(JSON.stringify(obj));
const check = (x) => {
  if (!x) throw Error("Inconsistent time or price");
};
function bindings() {
  const map = {};
  for (const f of [
    "research/catch-share-repeat-plan.ko.md",
    "optional/catch_cross.py",
    "optional/catch_cross_qld.py",
    "results/measured/catch-cross.json",
    "tools/catch-share-index.js",
    "tools/catch-share.js",
    "tools/catch-share-repeat.js",
    "optional/catch_share_repeat.cjs",
  ]) {
    const src = fs.readFileSync(path.join(root, f), "utf8");
    map[f] = sha(f.endsWith(".cjs") ? src.replace(pin, "") : src);
  }
  check(
    map["research/catch-share-repeat-plan.ko.md"] ===
      "d02c1afc457bc32c4bcaa9ab9cb03766543f264b4a5e98b161d75ccbbf3126f4",
  );
  return map;
}
function raw() {
  const cmd = `from collections import Counter
from optional import catch_cross as c
import json
c.read()
data=c.group()[1]['Unleaded']
print(json.dumps([[str(id),c.timeline(seq,Counter())] for id,seq in sorted(data.items(),key=lambda x:str(x[0]))],separators=(',',':')))`;
  return JSON.parse(
    execFileSync("python3", ["-B", "-c", cmd], {
      cwd: root,
      maxBuffer: 16000000,
    }),
  );
}
function group(sites, wake) {
  const start = wake - 1440;
  const items = [],
    edits = [],
    truth = [];
  for (const [id, seq] of sites) {
    let left = 0,
      right = seq.length;
    while (left < right) {
      const k = (left + right) >> 1;
      if (seq[k][0] <= start) left = k + 1;
      else right = k;
    }
    if (!left || seq[left - 1][1] === null || seq[left - 1][0] < start - 44640)
      continue;
    const path = [[start, seq[left - 1][1]]];
    let ok = true;
    for (let j = left; j < seq.length && seq[j][0] <= wake + 60; j++) {
      const [t, v] = seq[j];
      if (v === null) {
        ok = false;
        break;
      }
      if (path.at(-1)[1] !== v) path.push([t, v]);
    }
    if (!ok) continue;
    const i = items.length;
    items.push([id, path[0][1]]);
    truth.push(path);
    for (let j = 1; j < path.length; j++)
      edits.push([path[j][0], i, path[j][1]]);
  }
  edits.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  return { base: board.enroll(scope, start, items), edits, truth };
}
function direct(path, now, limit) {
  let at = null,
    current = path[0][1],
    high = -1;
  for (let i = 1; i < path.length && path[i][0] <= now; i++) {
    const [stamp, price] = path[i];
    if (stamp > now - 180) high = Math.max(high, current);
    if (price > limit) at = null;
    else if (current > limit) at = stamp;
    current = price;
  }
  return {
    entered: at !== null && at > now - 180 ? at : null,
    total: current,
    high: Math.max(high, current),
  };
}
function compute() {
  const sites = raw();
  const bytes = { base: 0, patch: 0, journal: 0, entries: 0 };
  const outcomes = cuts.map((cut) =>
    offsets.map((offset) => ({
      cut,
      offset,
      eligible: 0,
      fresh: 0,
      same: 0,
      changedRepeat: 0,
      hiddenNew: 0,
      review: 0,
      retries: 0,
    })),
  );
  let n = 0;
  for (let wake = 31 * 1440 - 600; wake < 334 * 1440 - 600; wake += 360) {
    const { base, edits, truth } = group(sites, wake);
    n += truth.length;
    bytes.base += count(base);
    const prior = cuts.map(() => []),
      states = cuts.map(() => []);
    for (const [index, delta] of offsets.entries()) {
      const now = wake + delta,
        log = edits.filter((r) => r[0] <= now);
      const packet = events.publish(base, now, log);
      bytes.entries += count(packet);
      for (const k of ["patch", "journal"])
        bytes[k] += count(board.publish(base, now, log, k));
      const view = events.open(base, clone(packet), scope, now);
      for (const [j, cut] of cuts.entries()) {
        const a = outcomes[j][index];
        for (const [i, [id, first]] of base[3].entries()) {
          const limit = first - cut;
          const watch = { id, limit, active: true, since: base[2] };
          const truthNow = direct(truth[i], now, limit);
          const { entered, total, high } = truthNow;
          const q = view.quote(id, limit);
          check(q.entered === entered && q.total === total && q.high === high);
          const prev = prior[j][i],
            active = entered !== null,
            fresh = active && prev?.entered !== entered;
          const unchanged =
            prev?.entered != null && prev.total === total && prev.high === high;
          const vote = view.decide(watch, states[j][i] || null);
          check(
            vote.action === (fresh ? "review" : active ? "repeat" : "quiet"),
          );
          if (fresh) {
            check(
              vote.entered === entered &&
                vote.total === total &&
                vote.until === entered + 180,
            );
            a.fresh++;
            a.hiddenNew += Number(unchanged);
          } else if (active) {
            a.same++;
            a.changedRepeat += Number(!unchanged);
          }
          states[j][i] = clone(vote.state);
          const retry = view.decide(watch, states[j][i]);
          check(retry.action === (active ? "repeat" : "quiet"));
          a.retries++;
          a.eligible += Number(active);
          a.review += Number(vote.action === "review");
          prior[j][i] = truthNow;
        }
      }
    }
  }
  return { sources: bindings(), n, bytes, outcomes };
}
function verify(result) {
  assert.deepEqual(result.sources, bindings());
  check(result.n === ref.stats.included);
  check(
    Object.values(result.bytes).every((n) => Number.isSafeInteger(n) && n > 0),
  );
  for (const [j, cut] of cuts.entries())
    for (const [i, offset] of offsets.entries()) {
      const row = result.outcomes[j][i];
      check(
        row.cut === cut &&
          row.offset === offset &&
          row.eligible === row.fresh + row.same &&
          row.fresh === row.review &&
          row.hiddenNew <= row.fresh &&
          row.changedRepeat <= row.same &&
          row.retries === result.n,
      );
      if (ref.grid[cut][offset])
        check(ref.grid[cut][offset].eligible === row.eligible);
    }
}
if (process.argv.length === 3 && process.argv[2] === "--measure") {
  check(!fs.existsSync(file));
  const result = compute();
  verify(result);
  const bytes = JSON.stringify(result) + "\n";
  fs.writeFileSync(file, bytes, { flag: "wx" });
  console.log(
    "PIN",
    sha(bytes),
    result.n,
    result.bytes,
    result.outcomes.flat(),
  );
} else {
  check(
    process.argv.length === 2 ||
      (process.argv.length === 3 && process.argv[2] === "--replay"),
  );
  const raw = fs.readFileSync(file);
  check(sha(raw) === pin);
  const saved = JSON.parse(raw);
  verify(saved);
  if (process.argv[2]) assert.deepEqual(compute(), saved);
  console.log("Verified event decisions", saved.n, saved.bytes);
}
