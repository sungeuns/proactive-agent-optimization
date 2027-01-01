"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  vm = require("node:vm"),
  assert = require("node:assert/strict");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/renew-cursor.ko.html");
const html = fs.readFileSync(file, "utf8");
const source = JSON.parse(
  fs.readFileSync(
    path.join(root, "results/measured/catch-renew-cursor.json"),
    "utf8",
  ),
);
function content(id) {
  return html.match(
    new RegExp('<script id="' + id + '"[^>]*>([^]*?)</script>'),
  )[1];
}
assert.deepEqual(JSON.parse(content("records")), source);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /<(?:a|iframe|link|img)\s|<script[^>]*\ssrc=|\bfetch\(|navigator\.serviceWorker|showNotification|requestPermission/i,
);
const model = vm.runInNewContext(
  content("model") + "\n({recovery,policy,order,delay})",
  Object.create(null),
  { timeout: 1000 },
);
const cases = [];
const check = (fields, expect) => {
  for (const [key, value] of Object.entries(expect))
    assert.equal(fields[key], value, key);
};
const count = (n) => n + " / 5개";
for (const [group, g] of Object.entries(source.groups)) {
  for (const [key, records] of Object.entries(g.stops)) {
    const [stage, edge] = key.split(":");
    for (const [late, [saved, unknown, status, hit]] of records.entries()) {
      for (const lookup of [true, false]) {
        const blind = unknown && !lookup,
          pre = saved * 5,
          post = blind ? pre : hit;
        const expected = {
          known: blind ? "미확인" : count(hit),
          actual: pre + " → " + post + "개",
          added: post - pre + "개",
        };
        for (const [k, name] of [
          ["down", "receiver_down"],
          ["lost", "lost_reply"],
        ]) {
          const [before, , after] = g.failures[name][late];
          expected[k] = lookup ? before + " → " + after + "개" : "비서 미확인";
        }
        const result = model.recovery(g, stage, edge, late, lookup);
        check(result.fields, expected);
        assert.equal(JSON.stringify(result.raw), JSON.stringify(records[late]));
        assert.ok(result.fields.hint.includes(records[late][4] + "/8개"));
        if (blind) assert.match(result.fields.verdict, /보류/);
        else if (status === "expired")
          assert.match(result.fields.verdict, /만료/);
        cases.push({
          controls: { group, edge, late, lookup: Number(lookup) },
          stage,
          expected,
          proof: "stops." + key + "[" + late + "]",
        });
      }
    }
  }
  for (const [strategy, [, row]] of Object.entries(g.controls).filter(([, x]) =>
    Array.isArray(x),
  )) {
    const [h, m, out, dupes] = row;
    const expected = {
      hit: "이번 대상 " + count(h),
      outside: "놓침 " + m + " · 조건 밖 " + out + " · 그중 중복 " + dupes,
    };
    check(model.policy(g, strategy).fields, expected);
    cases.push({
      controls: { group, strategy },
      expected,
      h,
      proof: "controls." + strategy + "[1]",
    });
  }
  for (const [sequence, [a, b]] of Object.entries(g.order)) {
    const expected = { drop: count(a), keep: count(b) };
    check(model.order(g, sequence), expected);
    cases.push({
      controls: { group, sequence },
      expected,
      proof: "order." + sequence,
    });
  }
  for (const [delay, row] of Object.entries(g.delay.cases)) {
    const expected = { early: count(row.early), wait: count(row.wait) };
    const result = model.delay(g, delay);
    check(result, expected);
    const tag = row.wait_with_recorded_tail + "개가";
    assert.ok(result.tail.includes(tag));
    cases.push({
      controls: { group, delay },
      expected,
      tag,
      proof: "delay.cases." + delay,
    });
  }
}
assert.equal(cases.length, 166);
const timing = Object.values(source.wall_us)
  .map(({ samples }) => {
    const seq = [...samples].sort((a, b) => a - b);
    return [
      String(samples.length),
      ...[0.5, 0.95].map((q) =>
        (seq[Math.ceil(q * seq.length) - 1] / 1000).toFixed(3),
      ),
    ].join("/");
  })
  .sort();
console.log(
  "PASS 80 recovery options, 10 strategies, 60 permutations and 16 delays",
);
async function main() {
  if (process.argv.includes("--data-only")) return;
  const { chromium } = require("playwright"),
    browser = await chromium.launch();
  try {
    const url = pathToFileURL(file).href;
    for (const [width, height] of [
      [320, 720],
      [390, 844],
      [768, 1024],
      [1024, 768],
      [1440, 960],
    ]) {
      const page = await browser.newPage({
          locale: "ko-KR",
          offline: true,
          viewport: { width, height },
          hasTouch: width < 600,
          isMobile: width < 600,
        }),
        errors = [],
        requests = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => requests.push(r.url()));
      await page.goto(url);
      assert.equal(await page.locator("#actual").textContent(), "5 → 5개");
      await page.locator("#lookup").selectOption("0");
      assert.equal(await page.locator("#known").textContent(), "미확인");
      await page.locator("#step-base").click();
      assert.equal(await page.locator("#known").textContent(), "5 / 5개");
      await page.locator("#late").selectOption("1");
      assert.equal(await page.locator("#known").textContent(), "0 / 5개");
      const observed = await page.evaluate((cases) => {
        const el = (id) => document.getElementById(id),
          issues = [];
        for (const det of document.querySelectorAll("details")) det.open = true;
        function fail(i, why) {
          if (issues.length < 5) issues.push([i, why]);
        }
        for (const [i, t] of cases.entries()) {
          let node;
          for (const [key, value] of Object.entries(t.controls)) {
            node = el(key);
            node.value = String(value);
            if (node.value !== String(value)) fail(i, "option " + key);
          }
          if (t.stage) el("step-" + t.stage).click();
          else node.dispatchEvent(new Event("change"));
          for (const [id, text] of Object.entries(t.expected))
            if (el(id).textContent !== text) fail(i, id);
          if (!el("evidence").textContent.includes(t.proof))
            fail(i, "evidence");
          if (
            t.stage &&
            el("step-" + t.stage).getAttribute("aria-pressed") !== "true"
          )
            fail(i, "pressed");
          if (
            t.h !== undefined &&
            el("slots").querySelectorAll(".off").length !== 5 - t.h
          )
            fail(i, "hit");
          if (t.tag && !el("tail").textContent.includes(t.tag)) fail(i, "tail");
          if (document.documentElement.scrollWidth > window.innerWidth)
            fail(i, "overflow");
        }
        const timing = Array.from(el("timings").rows, (r) =>
          Array.from(r.cells)
            .slice(1)
            .map((c) => c.textContent)
            .join("/"),
        ).sort();
        return { issues, timing };
      }, cases);
      assert.deepEqual(observed, { issues: [], timing });
      assert.deepEqual(errors, []);
      assert.deepEqual(requests, [url]);
      await page.close();
    }
    console.log(
      "PASS Chromium",
      browser.version(),
      "166 cases × 5 offline mobile and desktop viewports",
    );
  } finally {
    await browser.close();
  }
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
