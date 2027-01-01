"use strict";
const assert = require("node:assert/strict"),
  { chromium } = require("playwright");
const path = require("node:path"),
  fs = require("node:fs"),
  { pathToFileURL } = require("node:url");
const example = require("../tools/offerwatch_catch_share.cjs"),
  events = require("../tools/catch-share-repeat.js");
const raw = require("../results/measured/catch-share-wire.json");
const root = path.resolve(__dirname, "..");
const url = pathToFileURL(path.join(root, "docs/catch-share.ko.html")).href;
(async () => {
  const b = await chromium.launch();
  try {
    const p = await b.newPage({
      offline: true,
      serviceWorkers: "block",
      locale: "ko-KR",
    });
    p.setDefaultTimeout(7000);
    const errors = [];
    p.on("request", (r) => {
      if (r.url() !== url && !r.url().startsWith("blob:")) errors.push(r.url());
    });
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    await p.goto(url);
    const id = (k) => p.locator("#" + k);
    assert.equal(await id("status0").innerText(), "새 검토 후보");
    assert.equal(await id("status1").innerText(), "이미 확인함");
    await p.getByRole("button", { name: "15분 뒤" }).click();
    assert.equal(await id("status0").innerText(), "보류");
    await id("elapsed").press("ArrowRight");
    assert.equal(await id("clock").innerText(), "12:16");
    const sample = await p.evaluate(() => {
      const z = (s) => document.getElementById(s),
        ret = [];
      for (const limit of [1558, 1579, 1599])
        for (let d = 1; d <= 120; d++) {
          z("limit").value = limit;
          z("elapsed").value = d;
          z("elapsed").dispatchEvent(new Event("input"));
          for (const k of [0, 1])
            ret.push([
              limit,
              d,
              k,
              ...["status", "total", "high", "entry"].map(
                (c) => z(c + k).textContent,
              ),
            ]);
        }
      return ret;
    });
    assert.equal(sample.length, 720);
    for (const [cap, d, k, ...result] of sample) {
      const test = example.sample(!k),
        policy = example.policy();
      policy.watch.limit = cap;
      const prior = example.device(
        policy,
        178680,
        example.offer(test, 178680),
        null,
      );
      const msg = example.offer(test, 178680 + d);
      const v = events.open(msg.base, msg.packet, policy.scope, 178680 + d);
      const { entered, total, high } = v.quote(policy.watch.id, cap);
      const action = v.decide(policy.watch, prior.proposal.state).action;
      assert.deepEqual(result, [
        { review: "새 검토 후보", repeat: "이미 확인함", quiet: "보류" }[
          action
        ],
        (total / 10).toFixed(1),
        (high / 10).toFixed(1),
        entered === null ? "—" : entered === 178575 ? "10:15" : "12:30",
      ]);
    }
    for (const group of ["direct", "shared", "reopen"]) {
      await id("group").selectOption(group);
      const rows = await id("table")
        .locator("tr")
        .evaluateAll((rs) =>
          rs.map((r) =>
            [...r.querySelectorAll("td")].map((c) =>
              Number(c.textContent.replaceAll(",", "")),
            ),
          ),
        );
      const expected = [
        "last",
        "edge",
        "q15",
        "q2",
        "q1",
        "journal",
        "board",
        "patch",
      ].map((m) => {
        const chosen = raw.runs.filter(
          (r) => r.group === group && r.method === m,
        );
        const sum = (f) => chosen.reduce((s, r) => s + f(r), 0);
        return [
          sum((r) => r.requests),
          Math.round(sum((r) => r.rx + r.tx) / 1000),
          Math.round(sum((r) => r.agent + r.prep + r.server) / 1000),
          sum((r) => r.outcome.reduce((s, a) => s + a[0] - a[1], 0)),
          sum((r) => r.outcome.reduce((s, a) => s + a[2], 0)),
        ];
      });
      assert.deepEqual(rows, expected);
      for (const width of [
        1400, 1000, 900, 738, 600, 541, 538, 420, 390, 360, 320,
      ]) {
        await p.setViewportSize({ width, height: 820 });
        assert.ok(
          await p.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth + 1,
          ),
          String(width),
        );
      }
    }
    const [dl] = await Promise.all([
      p.waitForEvent("download"),
      id("kit").click(),
    ]);
    assert.equal(dl.suggestedFilename(), "OfferWatch-Share.zip");
    const f = path.join(root, dl.suggestedFilename());
    assert.deepEqual(
      fs.readFileSync(await dl.path()),
      fs.readFileSync(
        fs.existsSync(f)
          ? f
          : path.join(root, "artifacts", dl.suggestedFilename()),
      ),
    );
    await dl.delete();
    assert.deepEqual(errors, []);
    console.log(
      "Verified 720 paired time and limit cases, 24 cost rows, 11 widths and offline kit",
    );
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
