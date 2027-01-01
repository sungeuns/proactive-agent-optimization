"use strict";
// Explicit --replay uses local originals and an offline browser. No HTTP or alerts.
const { spawnSync } = require("node:child_process");
const { createHash } = require("node:crypto");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { pathToFileURL } = require("node:url");
const path = require("node:path");
const root = path.resolve(__dirname, "..");
const file = path.join(root, "results/measured/catch-cross-browser.json");
const reference = require("../results/measured/catch-cross.json").fuels
  .Unleaded;
const pin = "b9443df530ed9b22c4c33777a26b6db3edf32449d0f23427169278b8bbeead99";
const digest = (s) => createHash("sha256").update(s).digest("hex");
function sources() {
  const snapshot = {};
  for (const f of [
    "tools/catch-cross.js",
    "optional/catch_cross.py",
    "results/measured/catch-cross.json",
    "optional/catch_cross_qld.py",
    "optional/catch_cross_browser.cjs",
  ]) {
    const raw = fs.readFileSync(path.join(root, f), "utf-8");
    snapshot[f] = digest(f.endsWith(".cjs") ? raw.replace(pin, "") : raw);
  }
  return snapshot;
}
function input() {
  const program = `
from collections import Counter
from optional import catch_cross as c
import json
c.read()
sites=c.group()[1]["Unleaded"]
print(json.dumps([[sid,c.timeline(rows,Counter())] for sid,rows in sorted(sites.items())],separators=(',',':')))
`;
  const cmd = spawnSync("python3", ["-B", "-c", program], {
    cwd: root,
    maxBuffer: 20000000,
    encoding: "utf-8",
  });
  assert.equal(cmd.status, 0, cmd.stderr);
  return JSON.parse(cmd.stdout);
}
function visit(sites) {
  const engine = OfferWatchCross;
  const t = document.createElement("template"),
    encoder = new TextEncoder();
  const counts = {
    n: 0,
    html: 0,
    json: 0,
    review: [0, 0, 0],
    baseline: [0, 0, 0],
  };
  const cuts = [20, 0, 50];
  for (const [id, seq] of sites) {
    const scope = "QLD:ULP:" + id;
    let left = -1;
    for (let wake = 31 * 1440 - 600; wake < 334 * 1440 - 600; wake += 360) {
      const start = wake - 1440;
      while (left + 1 < seq.length && seq[left + 1][0] <= start) left++;
      if (left < 0 || seq[left][1] === null || start - seq[left][0] > 44640)
        continue;
      const open = seq[left][1],
        rows = [[start, open]];
      let clean = true;
      for (let i = left + 1; i < seq.length && seq[i][0] <= wake + 60; i++) {
        const [stamp, v] = seq[i];
        if (v === null) {
          clean = false;
          break;
        }
        if (stamp <= wake) rows.push(seq[i]);
      }
      if (!clean) continue;
      const packet = engine.publish(scope, rows, wake);
      const html = engine.html(packet),
        api = JSON.stringify(packet);
      t.innerHTML = html;
      const a = engine.fromElement(t.content.firstElementChild),
        b = JSON.parse(api);
      if (JSON.stringify(a) !== api) throw Error("Encoding mismatch");
      counts.n++;
      counts.html += encoder.encode(html).length;
      counts.json += api.length;
      for (const [j, cut] of cuts.entries()) {
        const cap = open - cut;
        const vote = (p) =>
          engine.read(p, scope, start, cap, wake) === "review";
        const yes = vote(a);
        if (yes !== vote(b)) throw Error("Decision mismatch");
        let prev = open,
          at = null;
        for (const [time, amount] of rows) {
          if (amount > cap) at = null;
          else if (prev > cap) at = time;
          prev = amount;
        }
        if (yes !== (at !== null && at > wake - 180))
          throw Error("Clock mismatch");
        if (yes) counts.review[j]++;
        if (open > cap && a.total <= cap) counts.baseline[j]++;
      }
    }
  }
  return counts;
}
async function replay() {
  const sites = input();
  const { chromium } = require("playwright");
  const b = await chromium.launch();
  try {
    const page = await b.newPage({ offline: true, serviceWorkers: "block" });
    const url = pathToFileURL(path.join(root, "docs/catch-cross.ko.html")).href;
    const errors = [];
    page.on("request", (req) => {
      if (req.url() !== url) errors.push(req.url());
    });
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(url);
    const result = {
      n: 0,
      html: 0,
      json: 0,
      review: [0, 0, 0],
      baseline: [0, 0, 0],
    };
    for (let i = 0; i < sites.length; i += 100) {
      const chunk = await page.evaluate(visit, sites.slice(i, i + 100));
      for (const key of ["n", "html", "json"]) result[key] += chunk[key];
      for (const key of ["review", "baseline"])
        for (let k = 0; k < 3; k++) result[key][k] += chunk[key][k];
    }
    assert.deepEqual(errors, []);
    return result;
  } finally {
    await b.close();
  }
}
function check(result) {
  assert.equal(result.n, reference.stats.included);
  assert.ok(result.json > result.n && result.html > result.n);
  for (const [i, cut] of [20, 0, 50].entries()) {
    const cell = reference.grid[cut][0];
    assert.equal(result.review[i], cell.eligible);
    assert.equal(
      result.baseline[i],
      cell.outcomes.seen[0] + cell.outcomes.seen[1],
    );
  }
}
(async () => {
  const args = process.argv.slice(2);
  if (args.length === 1 && args[0] === "--measure") {
    const outcome = await replay();
    check(outcome);
    const bytes = JSON.stringify({ sources: sources(), outcome }) + "\n";
    fs.writeFileSync(file, bytes, { flag: "wx" });
    console.log(digest(bytes), outcome);
    return;
  }
  assert.ok(!args.length || (args.length === 1 && args[0] === "--replay"));
  const bytes = fs.readFileSync(file);
  assert.equal(digest(bytes), pin);
  const doc = JSON.parse(bytes);
  assert.deepEqual(doc.sources, sources());
  check(doc.outcome);
  if (args.length) assert.deepEqual(await replay(), doc.outcome);
  console.log("Offline paired merchant HTML and JSON verified", doc.outcome.n);
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
