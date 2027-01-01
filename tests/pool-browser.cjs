"use strict";
// Check the standalone file in a network-disabled browser against the CLI model.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { execFileSync } = require("node:child_process");
const { readFileSync } = require("node:fs");
const { resolve } = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");

const root = resolve(__dirname, "..");
const file = resolve(process.argv[2] || resolve(root, "docs/pool.ko.html"));
const url = pathToFileURL(file).href;
const src = readFileSync(file, "utf8");
const csp = src
  .match(/http-equiv="Content-Security-Policy" content="([^"]+)"/)[1]
  .split("; ");
for (const tag of ["script", "style"]) {
  const chunks = src.split("<" + tag + ">");
  assert.equal(chunks.length, 2);
  const block = chunks[1].split("</" + tag + ">")[0];
  const digest = createHash("sha256").update(block).digest("base64");
  assert.ok(csp.includes(tag + "-src 'sha256-" + digest + "'"));
}
for (const directive of [
  "default-src",
  "connect-src",
  "base-uri",
  "form-action",
])
  assert.ok(csp.includes(directive + " 'none'"));
const cases = ["dense", "private", "split", "mixed"];
const presets = cases.map((name) =>
  JSON.parse(readFileSync(resolve(root, "examples/pool/" + name + ".json"))),
);
const rows = [];
for (const batch of [1, 2, 10, 100, 999999999]) {
  for (const count of [1, 9, 10, 11, 99, 100, 101, 1234]) {
    for (const items of [1, 2, 11]) {
      for (const extra of [0, 1, 1000]) {
        for (const shared of [true, false]) {
          rows.push({
            batch,
            setup: extra,
            private: extra * 3,
            retry: extra,
            extra,
            groups: [
              {
                copies: 13,
                distinct: shared ? items : count * items,
                agents: [{ count, items }],
              },
            ],
          });
        }
      }
    }
  }
}
rows.push({
  batch: 1,
  setup: 999999999,
  private: 999999999,
  retry: 999999999,
  extra: 999999999,
  groups: [
    { copies: 10000000, distinct: 1, agents: [{ count: 1000, items: 1 }] },
  ],
});
function reference(inputs) {
  return JSON.parse(
    execFileSync(
      "python3",
      [
        "-B",
        "-c",
        "import json,sys; from tools.pool_cost import compare; print(json.dumps([compare(r) for r in json.load(sys.stdin)]))",
      ],
      { cwd: root, input: JSON.stringify(inputs), encoding: "utf8" },
    ),
  );
}
const expected = reference(rows);
const expectedPresets = reference(presets);
async function run() {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
      acceptDownloads: false,
    });
    page.setDefaultTimeout(5000);
    const errors = [];
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => {
      if (r.url() !== url) errors.push("External request");
    });
    const read = (id) => page.textContent("#" + id);
    const report = async () => JSON.parse(await read("out"));
    const fit = async () =>
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
    for (const width of [360, 1280]) {
      await page.setViewportSize({ width, height: 920 });
      await page.goto(url);
      await fit();
      assert.equal(await read("ratio"), "100.77배");
      assert.ok((await read("tip")).includes("16회"));
      assert.equal(await page.isVisible("#inline"), width === 360);
      for (const [i, name] of cases.entries()) {
        await page.click("#" + name);
        assert.equal(
          await page.getAttribute("#" + name, "aria-pressed"),
          "true",
        );
        assert.deepEqual(JSON.parse(await read("request")), presets[i]);
        assert.deepEqual(await report(), expectedPresets[i]);
        assert.equal(await page.locator("svg.bar").count(), 3);
        await page.locator("#raw").evaluate((el) => {
          el.open = true;
        });
        await fit();
      }
      assert.equal(await read("flag"), "요청 증가");
      await page.click("#dense");
      await page.fill("#extra", "265");
      assert.equal((await report()).targets["100"].extra_margin, 0);
      assert.equal(await read("flag"), "100배 달성");
      await page.fill("#extra", "266");
      assert.equal(await read("flag"), "10배 달성");
      assert.equal(await page.getAttribute("#dense", "aria-pressed"), "false");
      await page.click("#dense");
      await page.fill("#privateCalls", "515");
      assert.equal((await report()).targets["100"].met, true);
      await page.fill("#privateCalls", "516");
      assert.equal((await report()).targets["100"].met, false);
      await page.click("#dense");
      await page.click("#add");
      assert.equal((await report()).shared_public, 201);
      await page.locator(".more").last().click();
      await page.locator(".count").last().fill("100");
      assert.equal((await report()).direct_public, 200101);
      await page.locator(".remove").last().click();
      await page.locator(".delete").last().click();
      assert.deepEqual(await report(), expectedPresets[0]);
      await page.check("#aggregate");
      assert.deepEqual(await report(), expectedPresets[0]);
      for (const [watches, direct_public, shared_public, setup, personal] of [
        [40778, 21223, 294, 2920, 11],
        [26444, 15113, 201, 2987, 2290],
      ]) {
        const counts = {
          watches,
          direct_public,
          shared_public,
          setup,
          private: personal,
          retry: 0,
          extra: 0,
        };
        for (const [key, value] of Object.entries(counts)) {
          await page.fill(
            key === "private" ? "#privateCalls" : "#" + key,
            String(value),
          );
        }
        assert.deepEqual(await report(), reference([counts])[0]);
        assert.deepEqual(JSON.parse(await read("request")), counts);
      }
      await page.fill("#shared_public", "15114");
      assert.ok(await page.isVisible("#error"));
      assert.equal(await read("out"), "");
      await page.click("#dense");
      for (const [selector, val] of [
        ["#batch", "0"],
        ["#retry", "-1"],
        ["#extra", ""],
        ["#privateCalls", "1e7"],
        ["#setup", "2.5"],
        [".distinct", "1001"],
        [".items", "2"],
        [".copies", "10000001"],
        [".count", "1000000000"],
        [".count", "<script>"],
      ]) {
        await page.fill(selector, val);
        assert.ok(await page.isVisible("#error"));
        assert.ok(!(await page.isVisible("#result")));
        assert.equal(await read("out"), "");
        assert.equal(await read("request"), "");
        await page.click("#dense");
      }
      const observed = await page.evaluate((inputs) => {
        const el = (sel) => document.querySelector(sel);
        return inputs.map((r) => {
          for (const key of ["batch", "retry", "setup", "extra"])
            el("#" + key).value = r[key];
          el("#privateCalls").value = r.private;
          const g = r.groups[0];
          for (const key of ["copies", "distinct"])
            el("." + key).value = g[key];
          for (const key of ["count", "items"])
            el("." + key).value = g.agents[0][key];
          el("#batch").dispatchEvent(new Event("input", { bubbles: true }));
          return JSON.parse(el("#out").textContent);
        });
      }, rows);
      assert.deepEqual(observed, expected);
      await fit();
      assert.deepEqual(errors, []);
      console.log(
        width +
          " px, 4 presets, 2 monthly aggregates and " +
          rows.length +
          " comparisons match Python, invalid inputs blocked",
      );
    }
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
