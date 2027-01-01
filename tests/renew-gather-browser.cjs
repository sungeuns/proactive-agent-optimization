"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-gather.ko.html");
const copy = process.env.OW_GATHER_COPY || source;
const html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const { parse, run, example, csv } = runInNewContext(
  model + "\n;({parse,run,example,csv})",
);
const clean = (x) => JSON.parse(JSON.stringify(x));

const strategies = ["one", "drain", "wait", "board"];
const goals = {
  default: [37, 64, 64, 64],
  clustered: [12, 64, 0, 48],
  sparse: [8, 8, 0, 8],
  changed: [28, 48, 48, 48],
};
const text = csv(example());
for (const [mode, expected] of Object.entries(goals)) {
  const rows = example(mode),
    original = clean(rows);
  assert.deepEqual(clean(parse(csv(rows))), original);
  assert.deepEqual(
    strategies.map((k) => run(rows, k).correct),
    expected,
  );
  assert.deepEqual(clean(run(rows, "drain")), clean(run(rows, "wait", 0)));
  assert.equal(run(rows, "board").wrong, mode === "changed" ? 16 : 0);
  assert.deepEqual(clean(rows), original);
}
assert.equal(
  csv(
    parse(
      "\ufeff" +
        text
          .trim()
          .split("\n")
          .map((line) =>
            line
              .split(",")
              .map((x) => JSON.stringify(x))
              .join(","),
          )
          .join("\r\n"),
    ),
  ),
  text,
);
const rejected = [
  text.replace("arrival_ms", "cost"),
  text.split("\n").slice(0, 4).join("\n"),
  text + "X,1,2,\n",
  text + "\n",
  ...["ow-02", "<img>", "B".repeat(65), "=1", "-1", "@", 'X"', "\x00"].map(
    (x) => text.replace("OW-01", x),
  ),
  ...[
    "01,9,",
    "1,01,",
    "1,1,",
    "1,9,2",
    "1,9,0",
    "0,1,1",
    "-1,1,",
    "0,60001,",
    "１,2,",
    "1e0,2,",
    "0,1",
    "0,1,,",
    "1,9, ",
  ].map((x) => text.replace("0,1000,", x)),
];
for (const bad of rejected) assert.throws(() => parse(bad));
for (const invalid of [501, -1, 1.1, "0", NaN, null])
  assert.throws(() => run(example(), "wait", invalid));
assert.throws(() => run(example(), "bogus"));
// All arrive at 1 ms. A catalog answer lands at 30, a drained batch at
// 31, and a delayed batch at 32. A serial worker can only win at 28.
for (let mask = 0; mask < 4096; mask++) {
  const rows = Array.from({ length: 4 }, (_, i) => {
    const n = (mask >> (3 * i)) & 7;
    return {
      sku: String(i),
      arrival_ms: 1,
      cutoff_ms: [28, 30, 31, 32][n % 4],
      change_ms: n < 4 ? null : 1,
    };
  });
  const stable = rows.filter((x) => !x.change_ms),
    soon = Math.min(...rows.map((x) => x.cutoff_ms));
  const first = rows.find((x) => x.cutoff_ms === soon);
  const catalog = run(rows, "board");
  assert.equal(catalog.correct, stable.filter((x) => x.cutoff_ms > 30).length);
  assert.equal(
    catalog.wrong,
    rows.filter((x) => x.change_ms && x.cutoff_ms > 30).length,
  );
  assert.equal(run(rows, "one").correct, Number(soon > 28 && !first.change_ms));
  assert.equal(
    run(rows, "drain").correct,
    stable.filter((x) => x.cutoff_ms === 32).length,
  );
  assert.equal(run(rows, "wait", 1).missed, stable.length);
  assert.equal(run(rows, "wait", 500).finish, 0);
}
const arrivals = parse(
  "sku,arrival_ms,cutoff_ms,change_ms\nA,0,1,\nB,10,91,\nC,60,89,60\nD,120,145,",
);
const wake = run(arrivals, "wait", 60);
assert.equal(wake.finish, 88);
assert.equal(wake.requests, 1);
assert.equal(wake.items, 2);
assert.deepEqual(clean(wake.steps.map((x) => x.status)), [
  "missed",
  "correct",
  "silent",
  "missed",
]);
console.log(
  "4,096 deadline and fee scenarios agree with independent time checks",
);
async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 460, 461, 620, 621, 920, 921, 1024, 1280]) {
      const url = pathToFileURL(copy).href;
      const page = await browser.newPage({
        viewport: { width, height: 880 },
        offline: true,
        acceptDownloads: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      const errors = [];
      page.setDefaultTimeout(5000);
      page.on("request", (r) => {
        if (r.url() !== url && !r.url().startsWith("blob:"))
          errors.push(r.url());
      });
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      await page.goto(url);
      const at = (id) => page.locator("#" + id),
        click = (id) => at(id).click(),
        content = (id) => at(id).textContent();
      const fit = async () => {
        const over = await page.evaluate(() =>
          Array.from(
            document.querySelectorAll(
              "html,body,header,main,section,p,button,label,ol,li,div,small,b,span,h1,h2,h3,strong,footer",
            ),
          )
            .filter(
              (x) =>
                x.scrollWidth > x.clientWidth + 1 &&
                getComputedStyle(x).display !== "inline",
            )
            .map((x) => [x.tagName, x.id, x.className]),
        );
        assert.deepEqual(
          over,
          [],
          "overflow at " + width + "px " + JSON.stringify(over),
        );
      };
      const preview = async (type) => {
        await fit();
        if (process.env.OW_PREVIEW && [320, 390, 1280].includes(width))
          await page.screenshot({
            path: path.join(
              process.env.OW_PREVIEW,
              "gather-" + type + "-" + width + ".png",
            ),
            fullPage: true,
          });
      };
      const save = async (id, filename) => {
        const [file] = await Promise.all([
          page.waitForEvent("download"),
          click(id),
        ]);
        assert.equal(file.suggestedFilename(), filename);
        return fs.readFileSync(await file.path());
      };
      const upload = async (blob) => {
        const [picker] = await Promise.all([
          page.waitForEvent("filechooser"),
          click("open"),
        ]);
        await picker.setFiles({
          name: "PRIVATE.csv",
          mimeType: "text/csv",
          buffer: Buffer.from(blob),
        });
        await page.waitForFunction(
          () => !document.getElementById("open").disabled,
        );
      };

      const scores = () =>
        Promise.all(
          strategies.map(async (k) =>
            parseInt(await content("result-" + k), 10),
          ),
        );
      assert.deepEqual(await scores(), goals.default);
      assert.equal(await content("page"), "1~5 / 64");
      await preview("start");
      for (const lag of ["base", "lag"]) {
        await at("lag").selectOption(lag);
        for (const kind of ["html", "json", "all"]) {
          await at("kind").selectOption(kind);
          const observed = page.locator("#measured tr");
          assert.equal(await observed.count(), lag === "base" ? 7 : 3);
          const faces = kind === "all" ? 24 : 12;
          assert.equal(
            await observed.last().locator("td").nth(1).innerText(),
            faces + "/" + faces,
          );
          assert.equal(
            await observed.last().locator("td").last().innerText(),
            "0",
          );
          await fit();
        }
      }
      await click("method-one");
      assert.equal(await at("sku").inputValue(), "37");
      assert.equal(await content("page"), "36~40 / 64");
      await click("next");
      assert.equal(await at("sku").inputValue(), "40");
      await click("prev");
      assert.equal(await at("sku").inputValue(), "35");
      await click("changed");
      assert.deepEqual(await scores(), goals.changed);
      assert.match(await content("headline"), /잘못된 알림 16개/);
      assert.equal(await page.locator(".status.wrong").count(), 1);
      await preview("changed");
      await click("method-drain");
      assert.equal(await page.locator(".status.wrong").count(), 0);
      await click("clustered");
      assert.deepEqual(await scores(), goals.clustered);
      await fit();
      await click("sparse");
      assert.deepEqual(await scores(), goals.sparse);
      await at("range").press("Home");
      assert.equal(await at("wait_ms").inputValue(), "0");
      assert.deepEqual(await scores(), [8, 8, 8, 8]);
      await at("wait_ms").fill("501");
      assert.equal(await at("timeline").isHidden(), true);
      assert.equal(await at("save").isDisabled(), true);
      await at("wait_ms").fill("1");
      assert.equal(await at("range").inputValue(), "1");
      await at("sku").selectOption("1");
      await at("change_ms").fill("131");
      assert.equal(await at("sku").isDisabled(), true);
      assert.equal(await at("change_ms").getAttribute("aria-invalid"), "true");
      await fit();
      await at("change_ms").fill("130");
      await at("cutoff_ms").fill("130");
      assert.equal(await at("save").isDisabled(), true);
      await at("cutoff_ms").fill("60000");
      const edited = example("sparse");
      edited[1].change_ms = 130;
      edited[1].cutoff_ms = 60000;
      assert.equal(
        (await save("save", "offerwatch-gather.csv")).toString(),
        csv(edited),
      );
      assert.equal((await save("sample", "example.csv")).toString(), text);
      edited[0].sku = "X".repeat(64);
      await upload(csv(edited));
      assert.equal(await content("notice"), "");
      assert.match(await content("source"), /내 CSV/);
      await at("sku").selectOption("0");
      assert.equal(await at("wait_ms").inputValue(), "60");
      await fit();
      for (const bad of [
        rejected[5],
        Buffer.from([0xfe, 0xff]),
        "X".repeat(65537),
      ]) {
        await upload(bad);
        assert.match(await content("notice"), /이전 조건/);
        assert.equal(await page.locator("img").count(), 0);
        assert.equal(await at("sku").inputValue(), "0");
      }
      assert.equal(
        (await save("save", "offerwatch-gather.csv")).toString(),
        csv(edited),
      );
      await upload(text);
      assert.deepEqual(await scores(), goals.default);
      const kit = html.match(/const kit =\s*"([^"]+)"/)[1];
      if (kit !== "OW_KIT") {
        const bytes = await save("kit", "OfferWatch-GatherTools.zip");
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(
        width +
          "px gather comparisons, CSV roundtrip and rejection checks passed",
      );
    }
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  browserCheck().catch((error) => {
    console.error(error);
    process.exitCode = 1;
  });
