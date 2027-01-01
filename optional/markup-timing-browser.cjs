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
  rate = require("../docs/markup-rate.js"),
  moduleName = "downloads/offerwatch_compare.js",
  api = require(path.join(docs, moduleName));
const assets = new Map([
  [lab, "text/html; charset=utf-8"],
  [moduleName, "text/javascript"],
  ["downloads/offerwatch_rate.py", "text/plain"],
  ["markup-trial.js", "text/javascript"],
  ["markup-rate.js", "text/javascript"],
  ["markup-live.js", "text/javascript"],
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
async function checkRates(p) {
  await p.click("#jumpRate");
  assert.equal(new URL(p.url()).hash, "#rateLab");
  assert(await p.isVisible("#rateLab"));
  assert.equal(await p.textContent("#rateSource"), "가상 예제");
  assert.equal(
    String(await download(p, "rateSample", "history.csv")),
    rate.sample,
  );
  const summary = async () =>
    JSON.parse(await download(p, "rateSave", "offerwatch-cart-summary.json"));
  assert.deepEqual(await summary(), rate.analyze(Buffer.from(rate.sample)));
  const history = rate.sample
    .replaceAll("sample1", "NOT_PUBLIC")
    .replace("97500,2500,100000", "97500,2501,100000");
  const report = rate.analyze(Buffer.from(history));
  const [picker] = await Promise.all([
    p.waitForEvent("filechooser"),
    p.click("#rateOpen"),
  ]);
  await picker.setFiles({
    name: "NOT_PUBLIC.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(history),
  });
  await p.waitForSelector("#rateSave:enabled");
  assert.equal(await p.inputValue("#rateFile"), "");
  assert.equal(await p.textContent("#rateSource"), "내 이력");
  assert(await p.isDisabled("#save"));
  await p.click("#language");
  assert.equal(await p.textContent("#rateSource"), "Your history");
  assert(!(await p.innerText("body")).includes("NOT_PUBLIC"));
  assert.equal(await p.locator("#rateRows tr").count(), 4);
  assert(!(await p.isVisible("#rateExtra")));
  assert(!(await p.isVisible("#rateVersions")));
  await p.click("#rateMore");
  assert.equal(await p.getAttribute("#rateMore", "aria-expanded"), "true");
  assert(await p.isVisible("#rateExtra"));
  assert.equal(await p.locator("#rateExtra tr").count(), 10);
  await p.click("#rateVersions summary");
  for (const language of ["en", "ko"]) {
    if (language === "ko") await p.click("#language");
    const label = language === "en" ? "Modeled version" : "모의 버전";
    assert.equal(
      (await p.locator("#rateExtra th").allTextContents()).filter((t) =>
        t.includes(label),
      ).length,
      4,
    );
    assert.equal(
      /[가-힣]/.test(await p.innerText("#rateVersions")),
      language === "ko",
    );
    for (const width of [320, 375, 815, 1240]) {
      await p.setViewportSize({ width, height: 790 });
      assert(
        await p.evaluate(
          () =>
            document.documentElement.scrollWidth <= innerWidth &&
            [
              ...document.querySelectorAll(
                "#rateLab,#rateVersions,#rateExtra td,#rateExtra th",
              ),
            ].every((el) => el.scrollWidth <= el.clientWidth + 1),
        ),
        language + " versions " + width,
      );
    }
  }
  await p.click("#language");
  const rows = await p
    .locator("#rateLab tbody tr")
    .evaluateAll((rs) =>
      Object.fromEntries(
        rs.map((r) => [
          r.dataset.policy,
          Array.from(r.querySelectorAll("td"), (cell) =>
            Number(cell.textContent),
          ),
        ]),
      ),
    );
  assert.deepEqual(
    rows,
    Object.fromEntries(
      Object.entries(report.policies).map(([key, r]) => [
        key,
        [r.checks, r.hits, r.eligible - r.hits, r.first_hit],
      ]),
    ),
  );
  assert.deepEqual(await summary(), report);
  const noHits = rate.sample.replaceAll(",100000,", ",10000,");
  await upload(p, "rate", noHits);
  await p.waitForSelector("#rateSave:enabled");
  assert(!(await p.isVisible("#rateVersions")));
  assert((await p.textContent("#rateDelta")).includes("No verified totals"));
  assert.deepEqual(await summary(), rate.analyze(Buffer.from(noHits)));
  await p.click("#language");
  for (const bad of [
    "NOT_PUBLIC",
    Buffer.from([255]),
    Buffer.alloc(rate.maxBytes + 1),
  ]) {
    await upload(p, "rate", bad);
    await p.waitForSelector("#rateStatus.rateError");
    assert(await p.isDisabled("#rateSave"));
    assert(!(await p.isVisible("#rateResults")));
    assert.equal(await p.textContent("#rateRows"), "");
    assert.equal(await p.textContent("#rateExtra"), "");
    assert(!(await p.innerText("body")).includes("NOT_PUBLIC"));
    await p.click("#rateDemo");
    assert(await p.isEnabled("#rateSave"));
  }
  for (const mode of ["clear", "replace"]) {
    await p.evaluate(() => {
      const real = File.prototype.arrayBuffer;
      File.prototype.arrayBuffer = function () {
        File.prototype.arrayBuffer = real;
        return new Promise((resolve) => {
          window.finishRateRead = () => resolve(real.call(this));
        });
      };
    });
    await upload(p, "rate", mode === "clear" ? history : "bad");
    await p.waitForFunction(() => !!window.finishRateRead);
    assert(await p.isDisabled("#rateSave"));
    assert.equal(await p.textContent("#rateRows"), "");
    if (mode === "clear") await p.click("#rateClear");
    else {
      await upload(p, "rate", history);
      await p.waitForSelector("#rateSave:enabled");
    }
    await p.evaluate(() => {
      window.finishRateRead();
      delete window.finishRateRead;
    });
    await p.waitForTimeout(60);
    if (mode === "clear") {
      assert(await p.isDisabled("#rateSave"));
      assert.equal(await p.textContent("#rateSource"), "");
    } else assert.deepEqual(await summary(), report);
  }
  await p.click("#rateClear");
  assert.equal(await p.textContent("#rateDelta"), "");
  assert.equal(await p.textContent("#rateMismatch"), "");
}

async function checkRevisions(p) {
  const panels = require("../results/markup-versions.json").panels;
  await p.click("#jumpRevision");
  assert.equal(new URL(p.url()).hash, "#revisionStudy");
  assert.equal(await p.inputValue("#revisionCohort"), "1");
  assert(await p.isChecked("#revisionEnroll"));
  const format = (n) => n.toLocaleString("en-US");
  for (const language of ["ko", "en"]) {
    await p.locator("html[lang=" + language + "]").waitFor();
    for (const cohort of ["1", "2", "woo"]) {
      const { watches, policies } = panels[cohort];
      await p.selectOption("#revisionCohort", cohort);
      for (const include of [true, false]) {
        await p.setChecked("#revisionEnroll", include);
        const initial = include ? watches : 0;
        const baseline = policies.retry.checks + initial;
        const saved = policies.retry.checks - policies.version.checks;
        const missed =
          policies.version.first_hit - policies.version_lag.first_hit;
        const readout = await p.locator("#revisionRows tr").evaluateAll((rs) =>
          rs.map((row) => {
            const meter = row.querySelector("progress");
            return [
              row.dataset.policy,
              meter.value,
              meter.max,
              row.querySelector("b").textContent,
              row.querySelector("td:last-child").textContent,
            ];
          }),
        );
        assert.deepEqual(
          readout,
          ["retry", "version", "version_lag"].map((key) => {
            const stats = policies[key];
            return [
              key,
              stats.checks + initial,
              baseline,
              format(stats.checks + initial),
              format(stats.first_hit) + " / " + format(stats.eligible),
            ];
          }),
        );
        assert(
          (await p.innerText("#revisionSavings")).includes(
            ((saved * 100) / baseline).toFixed(1) + "%",
          ),
        );
        const note = await p.innerText("#revisionDelay");
        assert(note.includes(format(saved)) && note.includes(format(missed)));
        assert((await p.innerText("#revisionScope")).includes(format(watches)));
        assert.equal(
          /[가-힣]/.test(await p.innerText("#revisionStudy")),
          language === "ko",
        );
        for (const width of [320, 375, 640, 641, 1240]) {
          await p.setViewportSize({ width, height: 790 });
          assert(
            await p.evaluate(
              () =>
                document.documentElement.scrollWidth <= innerWidth &&
                [
                  ...document.querySelectorAll(
                    "#revisionStudy,#revisionChart td,#revisionChart th,.revisionSummary",
                  ),
                ].every((el) => el.scrollWidth <= el.clientWidth + 1),
            ),
            [language, cohort, include, width].join(" "),
          );
        }
      }
    }
    await p.click("#language");
    assert.equal(await p.inputValue("#revisionCohort"), "woo");
    assert(!(await p.isChecked("#revisionEnroll")));
  }
  assert(await p.isDisabled("#rateSave"));
  const chart = await p.innerText("#revisionStudy");
  await p.click("#rateDemo");
  assert.equal(await p.innerText("#revisionStudy"), chart);
  await p.click("#rateClear");
}

async function checkLive(p) {
  const methods = [
    "plain",
    "native",
    "rate",
    "text",
    "retry",
    "unit",
    "shipping",
    "terms",
    "lag",
  ];
  const study = await p.evaluate(() => window.OfferLive);
  assert.equal(study.end, 3000000);
  await p.click("#jumpLive");
  assert.equal(new URL(p.url()).hash, "#liveLab");
  assert.equal(await p.inputValue("#liveCase"), "fee");
  assert.equal(await p.inputValue("#liveRun"), "first");
  assert(await p.isVisible("#livePacking"));
  assert(!(await p.isChecked("#livePacking")));
  // Changing only the disclosure must immediately replace the selected run.
  const original = await p.innerText("#liveRows");
  await p.locator("#livePacking").press("Space");
  assert.equal(await p.locator("#liveRows .livePackingRow").count(), 2);
  assert.equal(await p.inputValue("#liveCase"), "fee");
  assert.equal(await p.inputValue("#liveRun"), "first");
  await p.locator("#livePacking").press("Space");
  assert.equal(await p.innerText("#liveRows"), original);
  for (const language of ["ko", "en"]) {
    assert.equal(await p.getAttribute("html", "lang"), language);
    for (const run of ["first", "repeat"]) {
      const base = require("../results/measured/markup-live-" + run + ".json");
      const packed = require(
        "../results/measured/markup-live-packing-" + run + ".json",
      );
      assert.equal(packed.packing, true);
      await p.selectOption("#liveRun", run);
      for (const packing of [false, true]) {
        const raw = packing ? packed : base;
        assert.equal(raw.cases.length, 9);
        await p.setChecked("#livePacking", packing);
        for (const { name, phases } of raw.cases) {
          const expected = phases.map((r) => ({
            unit: r.probe.unit,
            shipping: r.probe.shipping,
            fee: r.probe.fee,
            total: r.probe.total,
            revoked: r.revoked,
            lanes: Object.fromEntries(
              methods.map((id) => [
                id,
                {
                  read: Object.hasOwn(r.requested, id),
                  check: Object.hasOwn(r.carts, id),
                  received: Object.hasOwn(r.messages, id) ? r.received : null,
                  shown: Object.hasOwn(r.rows, id) ? r.ack : null,
                },
              ]),
            ),
          }));
          assert.deepEqual(
            (packing ? study.packing : study.runs)[run][name],
            expected,
          );
          for (const phase of phases) {
            for (const id of ["rate", "text"]) {
              if (Object.hasOwn(phase.seen, id)) {
                assert.equal(
                  phase.seen[id].packing,
                  packing ? phase.probe.fee : undefined,
                );
              }
            }
          }
          await p.selectOption("#liveCase", name);
          const view = await p.locator("#liveLab").evaluate((lab) => ({
            text: lab.innerText,
            contrasts: lab
              .querySelector("#livePackingEffect")
              .textContent.match(/\d+\/2/g),
            labeled: [...lab.querySelectorAll("#liveRows tr")]
              .filter((r) =>
                /본문 포장비|packing in text/.test(r.cells[0].textContent),
              )
              .map((r) => r.dataset.lane),
            fees: [...lab.querySelectorAll("#liveSteps li")].map(
              (item) =>
                item.querySelector("span").textContent.match(/[\d,]+$/)?.[0],
            ),
            outcomes: lab
              .querySelector("#liveOutcome")
              .textContent.match(/\d+\/9/g),
            after: [...lab.querySelectorAll("#liveRows tr")].map(
              (row) => row.cells[3].textContent,
            ),
            totals: [...lab.querySelectorAll("#liveSteps li")].map((item) => [
              item.querySelector("strong").textContent.replace(/\D/g, ""),
              item.classList.contains("liveEligible"),
            ]),
            rows: [...lab.querySelectorAll("#liveRows tr")].map((row) => [
              row.dataset.lane,
              row.cells[1].innerText,
              ...Array.from(row.cells)
                .slice(2)
                .map((cell) => [
                  cell.classList.contains("liveShown"),
                  [...cell.querySelectorAll("span")].map((stamp) => [
                    stamp.textContent.match(/\d+\.\d{3}/)?.[0] ?? null,
                    stamp.classList.contains("liveLate"),
                  ]),
                ]),
            ]),
          }));
          assert(!/NaN|undefined/.test(view.text));
          assert.equal(/[가-힣]/.test(view.text), language === "ko");
          assert.deepEqual(
            view.fees,
            phases.map((r) => r.probe.fee.toLocaleString("en-US")),
          );
          assert.deepEqual(view.labeled, packing ? ["rate", "text"] : []);
          assert.deepEqual(
            view.contrasts,
            [base, packed].map((data) => {
              const checks = data.cases
                .find((c) => c.name === name)
                .phases.slice(1);
              return (
                ["rate", "text"].filter((id) =>
                  checks.some(
                    (phase) =>
                      Object.hasOwn(phase.rows, id) && phase.ack < data.end,
                  ),
                ).length + "/2"
              );
            }),
          );
          assert.deepEqual(
            view.outcomes,
            phases
              .slice(1)
              .map(
                (r) =>
                  (r.ack < raw.end ? Object.keys(r.rows).length : 0) + "/9",
              ),
          );
          if (name === "revoke")
            assert(
              view.after.every(
                (s) => s === (language === "ko" ? "동의 철회" : "Revoked"),
              ),
            );
          if (name === "early") {
            for (const id of Object.keys(phases[1].rows)) {
              assert.equal(
                view.after[methods.indexOf(id)],
                language === "ko" ? "알림 완료" : "Already alerted",
              );
            }
          }
          assert.deepEqual(
            view.totals,
            phases.map((r) => [
              String(r.probe.total),
              !r.revoked && r.probe.total <= raw.limit,
            ]),
          );
          assert.deepEqual(
            view.rows,
            methods.map((id, i) => {
              const reads = expected.slice(1).map((r) => r.lanes[id]);
              return [
                id,
                reads.filter((x) => x.check).length + " / " + (i < 4 ? 1 : 2),
                ...reads.map((r) => [
                  r.shown !== null && r.shown < raw.end,
                  r.received === null
                    ? []
                    : [r.received, r.shown].map((n) => [
                        n === null ? null : (n / 1000).toFixed(3),
                        n >= raw.end,
                      ]),
                ]),
              ];
            }),
          );
          if (run === "first") {
            for (const width of name === "fee"
              ? [320, 375, 540, 541, 740, 741, 1240]
              : [320]) {
              await p.setViewportSize({ width, height: 790 });
              assert(
                await p.evaluate(
                  () =>
                    document.documentElement.scrollWidth <= innerWidth &&
                    Array.from(
                      document.querySelectorAll(
                        "#liveLab,#liveSteps li,#liveLab th,#liveLab td,#liveLab td span",
                      ),
                    ).every((el) => el.scrollWidth <= el.clientWidth + 1),
                ),
                [language, name, width].join(" "),
              );
            }
          }
        }
      }
    }
    await p.click("#language");
    assert.equal(await p.inputValue("#liveCase"), "expiry");
    assert.equal(await p.inputValue("#liveRun"), "repeat");
    assert(await p.isChecked("#livePacking"));
  }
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
                      ".panel,.picker,.files,.kit,.results,#shipping,#shippingSteps li,#shipping td,#shipping th,#rateLab,#rateLab th,#rateLab td",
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
      await checkRates(p);
      await checkRevisions(p);
      await checkLive(p);
      assert.deepEqual(errors, []);
    }
    console.log(
      "Markup checked",
      layouts,
      "layouts, 3 examples, both outcomes, 144 delivery scenarios, WooCommerce replay, local joins, price histories, 3 revision cohorts with and without enrollment, 36 restart cases with and without packing disclosure and 9 methods, errors, delayed reads and download bytes.",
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
