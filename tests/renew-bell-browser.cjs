"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { createHash } = require("node:crypto"),
  { inflateSync } = require("node:zlib");
const root = path.resolve(__dirname, "..");
const read = (k) =>
  fs.readFileSync(
    path.join(root, "results/measured/catch-renew-" + k + ".json"),
    "utf8",
  );
const original = JSON.parse(read("bell")),
  lists = JSON.parse(read("baskets"));
const file = path.resolve(
  process.argv[2] && process.argv[2] !== "--data-only" ? process.argv[2] : root,
  "docs/renew-bell.ko.html",
);
const model = JSON.parse(
  fs
    .readFileSync(file, "utf8")
    .match(/id="records"[^>]*>([\s\S]*?)<\/script>/)[1],
);
const modes = ["plain", "linked", "visible", "marked", "visit"];
assert.deepEqual(model.gaps, JSON.parse(read("baskets-gaps")).stores);
const hash = (b) => createHash("sha256").update(b).digest("hex");
const frames = {};
for (const [k, m] of [
  ["before", "plain"],
  ["after", "marked"],
]) {
  const raw = inflateSync(Buffer.from(model[k], "base64"));
  assert.equal(hash(raw), original.main.cases[0][13][m][1].at(-1)[0]);
  const rgb = [];
  for (let i = 0; i < raw.length; i += 4)
    rgb.push(raw[i + 2], raw[i + 1], raw[i]);
  frames[k] = hash(Buffer.from(rgb));
}
for (const [store, groups] of Object.entries(lists.stores)) {
  for (const [gap, d] of Object.entries(groups))
    assert.deepEqual(model.history[store][gap], d.total);
}
for (let i = 0; i < 24; i++) {
  const caseDoc = original.main.cases[i],
    m = model.cases[i];
  assert.deepEqual(
    m.truth,
    caseDoc[6][2]
      .filter((r) => !r[2])
      .map((r) => r[0])
      .reverse(),
  );
  for (const mode of modes) {
    const sku = caseDoc[11][2][mode][0] ?? null;
    assert.equal(m.results[mode][1], sku);
    if (sku) {
      const f = caseDoc[13][mode][1].at(-1);
      assert.equal(f[0], original.main.references[sku][0]);
      assert.equal(m.results[mode][2], f[2] - f[1]);
      assert.equal(m.total[mode], caseDoc[12][mode][6]);
      assert.equal(
        m.results[mode][0],
        m.truth.includes(sku) ? "right" : "other",
      );
    } else assert.equal(m.results[mode][0], "hold");
  }
}
async function run() {
  if (process.argv.includes("--data-only")) return;
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 768, 1024, 1440]) {
      const page = await browser.newPage({
        offline: true,
        viewport: { width, height: 950 },
      });
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => {
        if (!r.url().startsWith("file:")) errors.push(r.url());
      });
      await page.goto(pathToFileURL(file).href);
      await page.waitForFunction(
        () =>
          document.querySelectorAll('canvas[data-ready="yes"]').length === 2,
        null,
        { timeout: 5000 },
      );
      for (const [k, digest] of Object.entries(frames)) {
        const actual = await page
          .locator("#" + k)
          .evaluate((c) =>
            Array.from(
              c.getContext("2d").getImageData(0, 0, 620, 170).data,
            ).filter((_, i) => i % 4 !== 3),
          );
        assert.equal(hash(Buffer.from(actual)), digest);
      }
      if (process.env.OW_SHOT)
        await page.screenshot({
          path: path.join(process.env.OW_SHOT, "bell-" + width + ".png"),
          fullPage: true,
        });
      assert.equal(await page.inputValue("#scope"), "eligible");
      for (const [scope, base, proof, denominator] of [
        ["repeat", 4, 20, 21],
        ["single", 1, 16, 16],
        ["many", 3, 4, 4],
        ["eligible", 5, 21, 22],
      ]) {
        await page.selectOption("#scope", scope);
        assert.deepEqual(
          await page.locator("#bars b").allTextContents(),
          [base, base, proof, proof, proof].map((x) => x + " / " + denominator),
        );
        assert.equal(
          await page
            .locator(".summary")
            .evaluate((el) => el.scrollWidth <= el.clientWidth),
          true,
        );
      }
      await page.locator("#marked").click();
      assert.match(
        await page.locator("#decision").textContent(),
        /104.*98,700.*적합/,
      );
      await page.locator("#plain").click();
      assert.match(
        await page.locator("#decision").textContent(),
        /116.*97,500.*대상 밖/,
      );
      await page.locator("summary").click();
      const result = await page.evaluate(
        ({ modes }) => {
          const change = (id, v) => {
            const el = document.getElementById(id);
            el.value = v;
            el.dispatchEvent(new Event("change"));
          };
          let list = [],
            comparisons = [],
            overflow = 0;
          for (let i = 0; i < 24; i++) {
            change("round", String(i));
            for (const mode of modes) {
              change("mode", mode);
              list.push([
                document.querySelector("#decision").textContent,
                document.querySelectorAll(".chosen").length,
                document.querySelectorAll(".hit").length,
              ]);
              overflow = Math.max(
                overflow,
                document.body.scrollWidth - innerWidth,
              );
            }
          }
          for (const shop of ["coles22", "wool22"]) {
            change("shop", shop);
            for (const gap of ["4", "7", "10", "14"]) {
              change("gap", gap);
              const guarded = document.getElementById("replace").textContent;
              if (
                !guarded.includes("근거가 이어지는 상품") ||
                /undefined|NaN/.test(guarded)
              )
                throw Error("Missing gap comparison");
              comparisons.push(
                Array.from(document.querySelectorAll("tbody tr")).map((row) =>
                  [...row.cells]
                    .slice(1)
                    .map((c) => Number(c.textContent.replaceAll(",", ""))),
                ),
              );
              overflow = Math.max(
                overflow,
                document.documentElement.scrollWidth - innerWidth,
              );
            }
          }
          return { list, comparisons, overflow };
        },
        { modes },
      );
      assert.equal(result.overflow, 0);
      for (const c of model.cases)
        for (const mode of modes) {
          const [text, chosen, hits] = result.list.shift();
          const [state, sku] = c.results[mode];
          assert.equal(chosen, Number(!!sku));
          assert.equal(hits, c.truth.length);
          assert.ok(
            text.includes(
              { right: "적합", other: "대상 밖", hold: "보류" }[state],
            ),
          );
          if (sku) assert.ok(text.includes(sku));
        }
      for (const shop of ["coles22", "wool22"])
        for (const gap of ["4", "7", "10", "14"]) {
          const d = model.history[shop][gap];
          assert.deepEqual(
            result.comparisons.shift(),
            ["plain", "drop", "change", "extra", "fallback", "proof"].map((m) =>
              ["hit", "other", "hold"].map((k) => d[m + "_" + k]),
            ),
          );
        }
      assert.deepEqual(errors, []);
      await page.close();
    }
  } finally {
    await browser.close();
  }
}
run()
  .then(() =>
    console.log(
      "PASS 24 paired records, 120 outcomes, two exact receipt frames, eight historical panels",
    ),
  )
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
