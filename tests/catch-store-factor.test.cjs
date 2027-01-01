"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");
const { readFileSync } = require("node:fs");
const { spawnSync } = require("node:child_process");
const vm = require("node:vm");
const root = join(__dirname, "..");
const pagePath = join(root, "docs", "catch-store.ko.html");
const scripts = [
  readFileSync(join(root, "tools", "catch-store.js"), "utf8"),
  readFileSync(pagePath, "utf8").match(/<script>([\s\S]*?)<\/script>/)[1],
];
const engines = scripts.map((src) => {
  const context = Object.create(null);
  vm.runInNewContext(src, context);
  return context;
});
function feed(p) {
  return [
    "hour,sku,total",
    ...p.map((v, t) => [t, v ? "BOOK" : "", v || ""].join(",")),
  ].join("\n");
}
function compare(engine, raw, a, b) {
  const watch = engine.storeScore(raw, 100, a, true);
  const stats = structuredClone(engine.storeFactor(watch, b));
  assert.equal(stats.a.twice, watch.summary.twice.valid);
  return stats;
}
test("extra receipts can reveal a gap and change the decision", () => {
  for (const api of engines) {
    const one = compare(api, feed([0, 120, 0, 120, 100]), [2, 3], [3]);
    assert.equal(one.a.four, 1);
    assert.equal(one.ab.four, 0);
    assert.equal(one.ab.twice, 1);
    assert.deepEqual(one.example.reversal, {
      sku: "BOOK",
      entry: 4,
      main: 4,
      t: 4,
      h: 2,
    });
    const two = compare(api, feed([0, 120, 0, 100]), [2], [2]);
    assert.equal(two.a.current, 0);
    assert.equal(two.a.unsupported, 1);
    assert.equal(two.ab.three, 0);
    const old = compare(
      api,
      feed([0, 120, 120, 120, 120, 100]),
      [2, 3, 4],
      [3],
    );
    assert.equal(old.a.current, 0);
    assert.equal(old.a.stale, 1);
    assert.equal(old.a.twice, 1);
    assert.equal(old.ab.current, 1);
    const flat = compare(api, feed([0, 100, 120, 100, 100]), [2, 3], [2, 3]);
    assert.equal(flat.a.current, 0);
    assert.equal(flat.a.three, 0);
    assert.equal(flat.a.four, 1);
    assert.equal(flat.a.disjoint, 1);
    assert.throws(
      () => compare(api, feed([0, 120, 0, 100]), [], [3, 3]),
      /연결/,
    );
  }
});
test("actual Python receipt history, current HTML, JSON and event reissue over mixed outages", () => {
  const input = [];
  let seed = 376;
  const pick = (n) => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return seed % n;
  };
  for (let i = 0; i < 106; i++) {
    let ledger = ["hour,sku,total"],
      a = [],
      b = [];
    const hours = i === 0 ? 168 : 5 + pick(15);
    for (let t = 0; t < hours; t++) {
      let found = false;
      for (const key of ["CUP", "SKU_2", "p.en"]) {
        const value = [0, 0, 1, 98, 100, 101, 120, 999999999999][pick(8)];
        if (value) {
          ledger.push([t, key, value].join(","));
          found = true;
        }
      }
      if (!found) ledger.push(t + ",,");
      if (t > 1) {
        if (pick(7) > 1) a.push(t);
        if (pick(7) > 2) b.push(t);
      }
    }
    input.push([ledger.join("\n"), a, b]);
  }
  const py = `
import sys,json
from tools import lantern_latch_pulse_gap_window_overlap_run as client
from tools import offerwatch_catch_fit as fit
from tools.offerwatch_catch_local import offer
def replay(raw,off):
    tables,_=fit.ledger(raw)
    result={"twice":fit.evaluate(raw,100,sorted(off),offer)["twice"]["valid"]}
    for name,mode,width in [("current","html",1),("json","json",1),("three","run",3),("four","run",4)]:
        valid=bad=0
        devices={}
        prev=0
        for t in range(1,len(tables)):
            if t in off: continue
            data=[(h*3600,tables[h]) for h in range(max(1,t-width+1),t+1)]
            body=client.publish(mode,"Test",data)
            for sku in sorted(set().union(*tables)):
                watch=dict(mode=mode,series="Test",sku=sku,cap=100,wait=True,stop=len(tables)*3600)
                devices[sku],reply=client.decide(devices.get(sku),watch,t*3600,t*3600,body)
                if reply["status"]=="review":
                    h=t
                    while h>prev and 0<tables[h-1].get(sku,0)<=100: h-=1
                    if h>prev and tables[h-1].get(sku,0)>100:valid+=1
                    else:bad+=1
            prev=t
        if name=="json":
            assert (valid,bad)==(result["current"],result["unsupported"])
        else:result[name]=valid
        if name=="current":result["unsupported"]=bad
        if mode=="run":assert bad==0
    return result
for csv,a,b in json.loads(sys.stdin.buffer.readline()):
    print(json.dumps([replay(csv.encode(),off) for off in (set(a),set(a)&set(b))]))
`;
  const result = spawnSync("python3", ["-B", "-c", py], {
    cwd: root,
    input: JSON.stringify(input) + "\n",
    encoding: "utf8",
    timeout: 20000,
  });
  assert.equal(result.status, 0, result.stderr);
  const expected = result.stdout
    .trim()
    .split("\n")
    .map((x) => JSON.parse(x));
  for (const [i, values] of input.entries()) {
    const answers = engines.map((e) => compare(e, ...values));
    assert.deepEqual(answers[0], answers[1]);
    for (const [j, link] of ["a", "ab"].entries()) {
      for (const [key, count] of Object.entries(expected[i][j]))
        assert.equal(
          answers[0][link][key],
          count,
          JSON.stringify([i, link, key]),
        );
    }
  }
});
test(
  "factor shortcut, mobile layout and private reset",
  { skip: process.env.LANTERN_FEED_BROWSER !== "1", timeout: 30000 },
  async () => {
    const browser = await require("playwright").chromium.launch();
    try {
      const page = await browser.newPage({
        locale: "ko-KR",
        offline: true,
        serviceWorkers: "block",
      });
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => {
        if (!r.url().startsWith("file:")) errors.push(r.url());
      });
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      const $ = (id) => page.locator("#" + id);
      page.setDefaultTimeout(5000);
      await page.goto(pathToFileURL(pagePath).href + "#factor");
      assert.equal(await $("factorRows").isVisible(), true);
      assert.match(await $("factorStory").innerText(), /COFFEE.*세 시점/);
      assert.deepEqual(
        await page.locator("#factorRows tr td").allInnerTexts(),
        [
          "2 / 0",
          "3 / 0",
          "0 / 0",
          "3 / 0",
          "2 / 0",
          "3 / 0",
          "2 / 0",
          "3 / 0",
        ],
      );
      await page.locator("#edit summary").click();
      await $("cap").fill("100");
      await $("data").fill(
        feed([0, 120, 0, 120, 100]).replaceAll("BOOK", "Z".repeat(50)),
      );
      await $("run").click();
      assert.match(await $("factorStory").innerText(), /Z{50}.*2시간째.*보류/);
      for (const width of [320, 375, 688, 1100]) {
        await page.setViewportSize({ width, height: 740 });
        const overflow = await page.evaluate(() =>
          Array.from(document.querySelectorAll("body,#factor,#factor *"))
            .filter(
              (x) => x.clientWidth > 0 && x.scrollWidth > x.clientWidth + 1,
            )
            .map((x) => x.tagName),
        );
        assert.deepEqual(overflow, []);
      }
      await $("backup").fill("2,3");
      assert.equal(await $("factorStory").textContent(), "");
      assert.equal(await $("factorRows").textContent(), "");
      await $("backup").press("Enter");
      assert.doesNotMatch(await $("factorStory").innerText(), /보류/);
      await $("clear").click();
      assert.equal(await $("factorRows").textContent(), "");
      assert.equal(await $("factorStory").textContent(), "");
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  },
);
