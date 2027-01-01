// NODE_PATH=<playwright node_modules> node optional/markup-timing-browser.cjs
"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  http = require("node:http"),
  path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const docs = path.resolve(__dirname, "../docs"),
  prefix = "/proactive-agent-optimization/",
  file = pathToFileURL(docs + path.sep).href;
const lab = "markup.ko.html",
  moduleName = "downloads/offerwatch_compare.js",
  api = require(path.join(docs, moduleName));
const assets = new Map([
  [lab, "text/html; charset=utf-8"],
  [moduleName, "text/javascript"],
  ["downloads/offerwatch_rate.py", "text/plain"],
  ["markup-trial.js", "text/javascript"],
  ["markup.js", "text/javascript"],
  ["markup.css", "text/css"],
  ["pulse.svg", "image/svg+xml"],
]);
async function download(page, id, name) {
  const [d] = await Promise.all([
    page.waitForEvent("download"),
    page.click("#" + id),
  ]);
  try {
    assert.equal(d.suggestedFilename(), name);
    assert.equal(await d.failure(), null);
    return fs.readFileSync(await d.path());
  } finally {
    await d.delete();
  }
}
async function confirm(page, data, tag) {
  const payload = JSON.parse(
    await download(page, "save", "offerwatch-comparison.json"),
  );
  assert.deepEqual(payload, {
    ...api.audit(data.ledger, data.reads),
    browser_source: tag,
  });
  assert(!JSON.stringify(payload).includes("NOT_PUBLIC"));
}
const upload = (page, field, bytes) =>
  page.setInputFiles("#" + field + "File", {
    name: "NOT_PUBLIC.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(bytes),
  });
const loaded = (page) => page.waitForSelector("#save:enabled");
const failed = async (page) => {
  await page.waitForSelector("#message:not(:empty)");
  assert(await page.isDisabled("#save"));
  assert.equal(await page.innerText("#panels"), "");
  assert.equal(await page.innerText("#counts"), "");
  assert(!(await page.innerText("body")).includes("NOT_PUBLIC"));
};
async function checkDelivery(p, policy) {
  assert.equal(await p.isVisible("#delivery"), policy !== "demo");
  if (policy === "demo") return;
  const rows = require("../results/markup-delivery.json").policies[policy];
  for (const arm of ["A", "B"]) {
    await p.selectOption("#arm", arm);
    for (const transit of [30, 50, 70]) {
      await p.selectOption("#transit", String(transit));
      for (const offset of [-10, 0, 10]) {
        await p.selectOption("#offset", String(offset));
        const actual = await p
          .locator("#deliveryRows tr")
          .evaluateAll((rs) =>
            rs.map((r) => [
              r.dataset.rule,
              ...Array.from(r.querySelectorAll("td"), (x) => x.textContent),
            ]),
          );
        assert.deepEqual(
          actual,
          rows[arm]
            .filter(([d, o]) => d === transit && o === offset)
            .map(([, , rule, a, b, c, d, e]) => [
              rule,
              a + " / " + b,
              c + " / " + d,
              String(e),
            ]),
        );
      }
    }
  }
  await p.selectOption("#transit", "50");
  await p.selectOption("#offset", "0");
}
async function checkShipping(p, language) {
  const en = language === "en";
  const { totals, eligible, watches, example } = await p.evaluate(
    () => window.MarkupShipping,
  );
  assert(await p.isVisible("#shipping"));
  const scope = await p.textContent("#shippingScope");
  assert(scope.includes(String(eligible)) && scope.includes(String(watches)));
  const arms = ["A", "B", "C", "D", "retry"];
  assert.deepEqual(
    await p
      .locator("#shippingRows tr")
      .evaluateAll((rows) =>
        rows.map((row) => [
          row.dataset.arm,
          ...Array.from(row.querySelectorAll("td"), (x) =>
            Number(x.textContent.replaceAll(",", "")),
          ),
        ]),
      ),
    arms.map((arm) => {
      const { received, shown, checks, invalid } = totals[arm];
      return [arm, received, shown, checks, invalid];
    }),
  );
  const first = example[0],
    next = example[1];
  assert(
    first.unit === next.unit && first.total > 100000 && next.total <= 100000,
  );
  for (const arm of arms) {
    await p.selectOption("#shippingArm", arm);
    assert.equal(
      await p.getAttribute("#shippingRows [aria-current]", "data-arm"),
      arm,
    );
    const steps = await p.locator("#shippingSteps li").allTextContents();
    assert.equal(steps.length, example.length);
    for (const [i, r] of example.entries()) {
      for (const cost of [r.unit, r.shipping, r.total])
        assert(steps[i].includes(cost.toLocaleString("en-US")));
    }
    const saved = arm === "C" || arm === "D";
    assert(
      steps[0].includes(
        saved
          ? en
            ? "Check saved"
            : "조회 보류"
          : en
            ? "Cart checked"
            : "카트 확인",
      ),
    );
    assert(
      steps[1].includes(
        saved || arm === "retry"
          ? en
            ? "Qualifies"
            : "조건 충족"
          : en
            ? "No cart checks left"
            : "조회 한도 소진",
      ),
    );
  }
  await p.selectOption("#shippingArm", "B");
}
async function inputs(p, demo) {
  const ledger = demo.ledger.replaceAll(",Q,", ",NOT_PUBLIC,");
  await upload(p, "ledger", ledger);
  await loaded(p);
  assert(await p.isDisabled("#readsSample"));
  assert(!(await p.innerText("body")).includes("NOT_PUBLIC"));
  assert.equal(await p.textContent("#aligned strong"), "—");
  await confirm(p, { ledger }, "files");
  assert(!(await p.isVisible("#delivery")));
  assert.equal(await p.textContent("#deliveryRows"), "");
  assert(!(await p.isVisible("#shipping")));
  assert.equal(await p.textContent("#shippingSteps"), "");
  assert.equal(await p.textContent("#shippingRows"), "");
  await upload(p, "reads", demo.reads);
  await loaded(p);
  await confirm(p, { ledger, reads: demo.reads }, "files");
  assert(!(await p.innerText("body")).includes("NOT_PUBLIC"));
  await upload(p, "ledger", demo.ledger);
  await loaded(p);
  assert.equal(await p.textContent("#aligned strong"), "—");
  await upload(p, "reads", demo.reads.replace("t1A", "NOT_PUBLIC"));
  await failed(p);
  await upload(p, "reads", demo.reads);
  await loaded(p);
  const stop = demo.ledger
    .split("\n")
    .map((line, i) => {
      if (i < 1 || i > 2) return line;
      const row = line.split(",");
      row[3] = row[7] = "interest";
      return row.join(",");
    })
    .join("\n");
  await upload(p, "ledger", stop);
  await p.waitForSelector("#status.stop");
  assert(!(await p.isVisible("#comparison")));
  assert(await p.isVisible("#details"));
  assert.equal(await p.innerText("#panels"), "");
  await confirm(p, { ledger: stop }, "files");
  for (const text of [
    "NOT_PUBLIC<script>bad</script>",
    Buffer.from([255]),
    Buffer.alloc(2097153),
  ]) {
    await upload(p, "ledger", text);
    await failed(p);
    assert(await p.isDisabled("#readsButton"));
  }
  await p.evaluate(() => {
    const real = File.prototype.arrayBuffer;
    File.prototype.arrayBuffer = function () {
      File.prototype.arrayBuffer = real;
      return new Promise((resolve) => {
        window.finishTestRead = () => resolve(real.call(this));
      });
    };
  });
  await upload(p, "ledger", demo.ledger);
  await p.waitForFunction(() => !!window.finishTestRead);
  await p.selectOption("#example", "visible");
  await p.evaluate(() => window.finishTestRead());
  await p.waitForTimeout(60);
  assert.equal(await p.inputValue("#example"), "visible");
  assert(await p.isVisible("#shipping"));
  await p.click("#clear");
  assert(!(await p.isVisible("#shipping")));
  assert(await p.isDisabled("#save"));
  assert(!(await p.isVisible("#details")));
  assert.equal(await p.innerText("#panels"), "");
  assert(!(await p.inputValue("#ledgerFile")));
}
async function run() {
  const server = http.createServer((req, res) => {
    const pathname = new URL(req.url, "http://localhost").pathname;
    const asset = pathname.slice(prefix.length);
    if (!pathname.startsWith(prefix) || !assets.has(asset)) {
      res.writeHead(404).end();
      return;
    }
    res.writeHead(200, { "Content-Type": assets.get(asset) });
    res.end(fs.readFileSync(path.join(docs, asset)));
  });
  const browser = await chromium.launch();
  try {
    await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
    const site = "http://127.0.0.1:" + server.address().port + prefix;
    const p = await browser.newPage();
    p.setDefaultTimeout(4500);
    const errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("console", (e) => {
      if (e.type() === "error") errors.push(e.text());
    });
    await p.route("**/*", (route) => {
      const url = route.request().url();
      if (
        [site, file].some(
          (origin) =>
            url.startsWith(origin) &&
            assets.has(url.slice(origin.length).split("?")[0]),
        ) &&
        route.request().method() === "GET"
      )
        return route.continue();
      errors.push(url);
      return route.abort();
    });
    let layouts = 0;
    for (const root of [site, file]) {
      await p.goto(root + lab + (root === site ? "?lang=en" : ""));
      assert.equal(
        await p.locator("html").getAttribute("lang"),
        root === site ? "en" : "ko",
      );
      const samples = {
        demo: api.example(),
        ...(await p.evaluate(() => window.MarkupTrial)),
      };
      assert.equal(await p.inputValue("#example"), "adaptive");
      await p.click("#jumpShipping");
      await p.waitForFunction(
        () =>
          location.hash === "#shipping" &&
          document.querySelector("#shipping").getBoundingClientRect().top <
            innerHeight,
      );
      if (root === site)
        assert.deepEqual(
          await download(p, "rate", "offerwatch_rate.py"),
          fs.readFileSync(path.join(docs, "downloads/offerwatch_rate.py")),
        );
      assert.equal(await p.inputValue("#shippingArm"), "B");
      assert.equal(await p.getAttribute("#checker", "href"), moduleName);
      if (root === site)
        assert.deepEqual(
          await download(p, "checker", "offerwatch_compare.js"),
          fs.readFileSync(path.join(docs, moduleName)),
        );
      for (const language of ["en", "ko"]) {
        if ((await p.locator("html").getAttribute("lang")) !== language)
          await p.click("#language");
        assert.equal(
          await p.getAttribute("#home", "href"),
          "./index.html?lang=" + language,
        );
        for (const key of ["demo", "adaptive", "visible"]) {
          await p.selectOption("#example", key);
          await checkDelivery(p, key);
          if (key === "adaptive") await checkShipping(p, language);
          const sample = samples[key],
            expected = api.audit(sample.ledger, sample.reads);
          assert.equal(
            Boolean(await p.textContent("#warning")),
            key !== "demo",
          );
          assert.equal(
            (await p.textContent("#aligned .expired"))
              .split(" · ")
              .slice(1)
              .join(","),
            "A " +
              expected.aligned.expired_receipts.control +
              ",B " +
              expected.aligned.expired_receipts.treatment,
          );
          assert(!/NaN|undefined/.test(await p.innerText("body")));
          assert.equal(
            /[가-힣]/.test(await p.innerText("main")),
            language === "ko",
          );
          for (const [id, metric] of [
            ["strict", "one_valid_only"],
            ["any", "before_expiry"],
          ]) {
            await p.click("#" + id);
            for (const group of ["all", "aligned"]) {
              const result = expected[group][metric];
              assert.equal(
                parseFloat(await p.textContent("#" + group + " strong")),
                result.delta_pp,
              );
              const bars = await p
                .locator("#" + group + " progress")
                .evaluateAll((ms) => ms.map((m) => [m.value, m.max]));
              assert.deepEqual(
                bars,
                [result.control_only, result.treatment_only].map((n) => [
                  n + result.both,
                  result.complete_pairs,
                ]),
              );
            }
          }
          await p.click("#strict");
          for (const width of [320, 375, 555, 631, 815, 816, 950, 1240]) {
            await p.setViewportSize({ width, height: 790 });
            assert(
              await p.evaluate(
                () =>
                  document.documentElement.scrollWidth <= innerWidth &&
                  [
                    ...document.querySelectorAll(
                      ".panel,.picker,.files,.kit,.results,#shipping,#shippingSteps li,#shipping td,#shipping th",
                    ),
                  ].every((el) => el.scrollWidth <= el.clientWidth + 1),
              ),
              language + " " + width,
            );
            layouts++;
          }
          if (language === "en") {
            await confirm(p, sample, key);
            assert.equal(
              String(await download(p, "ledgerSample", "observations.csv")),
              sample.ledger,
            );
            assert.equal(
              String(await download(p, "readsSample", "reads.csv")),
              sample.reads,
            );
          }
        }
      }
      await inputs(p, samples.demo);
      assert.deepEqual(errors, []);
    }
    console.log(
      "Markup checked",
      layouts,
      "layouts, 3 examples, both outcomes, 144 delivery scenarios, WooCommerce replay, local joins, errors, delayed reads and download bytes.",
    );
  } finally {
    await browser.close();
    server.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
