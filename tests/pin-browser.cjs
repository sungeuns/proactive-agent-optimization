"use strict";
const { chromium } = require("playwright"),
  assert = require("node:assert/strict");
const { resolve, join } = require("node:path"),
  fs = require("node:fs"),
  os = require("node:os");
const { pathToFileURL } = require("node:url"),
  { execFileSync } = require("node:child_process");
async function download(page, dest) {
  const input = page.locator("#store");
  for (const raw of [
    "http://host.test",
    "https://host.test:443/",
    "https://user@a.test/",
    "https://127.0.0.1",
    "https://example.lan",
    "https://*.store.com/",
    "https://shop.test/a?customer=private",
    "https://shop.test/a#token",
    "https://a.test\\@b.test/",
    "https://user:pass@example.org",
  ]) {
    await input.fill(raw);
    assert(await page.isDisabled("#save"), raw);
  }
  await input.fill("https://offerwatch.invalid/product/lamp-한글42/");
  assert.equal(await page.isEnabled("#save"), true);
  assert(
    (await page.innerText("#target")).includes("https://offerwatch.invalid"),
  );
  const event = page.waitForEvent("download", { timeout: 3500 });
  await page.click("#save");
  const zip = await event;
  assert.equal(zip.suggestedFilename(), "OfferWatch-Shop.zip");
  await zip.saveAs(dest);
  const names = execFileSync("unzip", ["-Z1", dest], { encoding: "utf8" })
    .trim()
    .split("\n")
    .sort();
  assert.deepEqual(names, [
    "manifest.json",
    "popup.css",
    "popup.html",
    "popup.js",
    "proof.js",
    "worker.js",
  ]);
  for (const key of names) {
    const bytes = execFileSync("unzip", ["-p", dest, key]);
    assert(!bytes.includes("lamp-"));
    if (key !== "manifest.json") {
      assert.deepEqual(
        bytes,
        fs.readFileSync(join("examples/pin-extension", key)),
      );
    } else {
      const m = JSON.parse(bytes);
      assert.deepEqual(m.host_permissions, ["https://offerwatch.invalid/*"]);
      assert.deepEqual(m.permissions, ["storage", "alarms", "notifications"]);
      assert(
        !m.content_scripts &&
          !m.optional_permissions &&
          !m.optional_host_permissions,
      );
      assert(
        m.content_security_policy.extension_pages.includes(
          "connect-src https://offerwatch.invalid data:;",
        ),
      );
    }
  }
}
async function merchant(page, dest) {
  await page.click("#seller summary");
  assert.match(await page.innerText("#auditResult"), /두 곳 모두/);
  await page.click("#afterFee");
  assert.equal(await page.getAttribute("#afterFee", "aria-pressed"), "true");
  assert.equal(
    await page.innerText("#auditTotals"),
    "공개 예상액 100,000원 · 지역 A 100,000원 · 지역 B 105,000원",
  );
  assert.match(await page.innerText("#auditResult"), /공개 보류/);
  await page.click("#beforeFee");
  assert.match(await page.innerText("#auditTotals"), /지역 B 100,000원/);
  assert.equal(await page.inputValue("#budget"), "100000");
  for (const n of [100000, 96999, 97000, 100998, 100999]) {
    await page.locator("#budget").fill(String(n));
    assert.equal(
      await page.getAttribute("#budget", "aria-valuetext"),
      n.toLocaleString("ko-KR") + "원",
    );
    for (const [id, total] of [
      ["#free", 97000],
      ["#paid", 100999],
    ]) {
      assert.equal(await page.innerText(id), n >= total ? "한도 이내" : "초과");
    }
  }
  const event = page.waitForEvent("download", { timeout: 3500 });
  await page.click("#sellerZip");
  const zip = await event;
  assert.equal(zip.suggestedFilename(), "offerwatch-delivery-0.1.0.zip");
  await zip.saveAs(dest);
  const names = ["offerwatch-delivery.php", "readme.txt"].map(
    (file) => "offerwatch-delivery/" + file,
  );
  assert.deepEqual(
    execFileSync("unzip", ["-Z1", dest], { encoding: "utf8" })
      .trim()
      .split("\n")
      .sort(),
    names,
  );
  for (const name of names) {
    assert.deepEqual(
      execFileSync("unzip", ["-p", dest, name]),
      fs.readFileSync(join("woocommerce", name)),
    );
  }
}
async function board(page) {
  const money = (n) => n.toLocaleString("ko-KR");
  assert.equal(await page.innerText("#boardApi"), "564");
  assert.equal(await page.innerText("#directApi"), "6,102");
  assert.equal(await page.innerText("#boardBytes"), "22.4 MB");
  assert.equal(await page.innerText("#directBytes"), "4.2 MB");
  for (const n of [100, 200, 1000, 5000]) {
    await page.locator("#people").fill(String(n));
    for (const [period, rounds, builds] of [
      ["1", 59, 360],
      ["15", 95, 8640],
    ]) {
      await page.selectOption("#rhythm", period);
      for (const [kind, drops] of [
        ["base", 0],
        ["sparse", 2],
        ["broad", 31],
        ["shipping", 62],
      ]) {
        await page.selectOption("#ending", kind);
        const eligible = (drops * n) / 100;
        const reads = n * rounds + eligible;
        const bulletin = 2 * eligible;
        const delta = builds * 721 + bulletin * 28 - reads * 28;
        for (const [field, value] of Object.entries({
          directApi: reads + 2 * n,
          boardApi: bulletin + 2 * n + builds,
          directDb: reads * 28,
          boardDb: builds * 721 + bulletin * 28,
          directClient: reads + 2 * n,
          boardClient: bulletin + (rounds + 2) * n,
        }))
          assert.equal(await page.innerText("#" + field), money(value));
        assert.equal(
          (await page.innerText("#recommend")).includes("직접 확인을 권합니다"),
          delta > 0,
        );
      }
    }
  }
  await page.click("#board details summary");
}
async function checkSignals(p, dest) {
  const source = JSON.parse(
    fs.readFileSync("results/pulse-replay.json", "utf8"),
  );
  let count = 0;
  for (const [key, sets] of Object.entries(source.results)) {
    for (const [width, arms] of Object.entries(sets)) {
      await p.selectOption("#casePulse", key + width);
      count++;
      for (const [i, mode] of ["direct", "board", "pulse"].entries()) {
        const row = arms[mode],
          reads = [0, 360, source.seller[key].reads][i];
        const expected = [
          row.hits,
          200 + row.api + reads,
          200 + row.api + row.static + row.pulses,
          (row.bytes / 1e6).toFixed(2),
          reads,
        ].map((n) => n.toLocaleString("ko-KR"));
        assert.deepEqual(
          await p
            .locator("#signalBody tr td:nth-child(" + (i + 2) + ")")
            .allTextContents(),
          expected,
        );
      }
      if (key === "lost_short")
        assert.match(await p.innerText("#signalTitle"), /2건을 모두 놓쳤/);
      if (key === "lost_long")
        assert.match(await p.innerText("#signalTitle"), /3분 늦게/);
    }
  }
  assert.equal(count, 10);
  await p.click("#pulseSetup summary");
  for (const [id, name] of [
    ["pulseZip", "offerwatch-pulse-0.1.0.zip"],
    ["pulseCard", "OfferWatch-Card.zip"],
  ]) {
    const event = p.waitForEvent("download", { timeout: 3500 });
    await p.click("#" + id);
    const download = await event;
    assert.equal(download.suggestedFilename(), name);
    const file = dest + "." + name;
    await download.saveAs(file);
    const expected = execFileSync("python3", [
      "-B",
      "-c",
      id === "pulseZip"
        ? "from tools import pack_woo as b;import sys;sys.stdout.buffer.write(b.pulse_package())"
        : "from tools import card_kit as b;import sys;sys.stdout.buffer.write(b.package())",
    ]);
    assert.deepEqual(fs.readFileSync(file), expected);
  }
}
async function changeTable(p) {
  const trial = JSON.parse(
    fs.readFileSync("results/trail-replay.json", "utf8"),
  );
  const from = await p.locator("#trailCase option").count();
  assert.equal(from, 16);
  const arms = ["direct", "old", "frequent", "changes"];
  for (const [key, widths] of Object.entries(trial.results)) {
    for (const [width, data] of Object.entries(widths)) {
      await p.selectOption("#trailCase", key + width);
      for (const field of [
        "bytes",
        "compressed",
        "hits",
        "client",
        "dynamic",
        "static",
      ]) {
        await p.selectOption("#trailMetric", field);
        const rows = arms.map((mode) => {
          const r = data[mode],
            builds = trial.counts[key][mode];
          if (field === "client") return r.api + 200 + r.static + r.pulses;
          if (field === "dynamic") return r.api + 200 + builds;
          return r[field];
        });
        assert.deepEqual(
          await p.locator("#trailBars strong").allTextContents(),
          rows.map((x) =>
            ["bytes", "compressed"].includes(field)
              ? (x / 1e6).toFixed(2) + " MB"
              : x.toLocaleString("ko-KR"),
          ),
        );
        const widths = await p
          .locator("#trailBars i")
          .evaluateAll((els) => els.map((e) => parseFloat(e.style.width)));
        for (const [i, x] of rows.entries())
          assert(
            Math.abs(widths[i] - (100 * x) / Math.max(1, ...rows)) < 0.001,
          );
      }
      if (key === "rush")
        assert.match(await p.innerText("#trailCopy"), /5,900회에서 100회/);
      if (key === "storm")
        assert.match(await p.innerText("#trailTitle"), /세 번/);
      if (key === "lost_short")
        assert.match(await p.innerText("#trailCopy"), /모두 놓쳤/);
    }
  }
  await p.click("#trailDelay summary");
  for (const [time, g] of Object.entries(trial.phase)) {
    await p.selectOption("#trailLength", time);
    const rendered = await p.innerText("#trailRisk");
    assert.deepEqual(
      rendered.match(/[0-9]+[.][0-9]%/g),
      ["300", "90", "60"].map(
        (k) => ((100 * g[k].margin) / g[k].cases).toFixed(1) + "%",
      ),
    );
  }
}
async function build(html, dest) {
  const browser = await chromium.launch({
    args: [
      "--disable-background-networking",
      "--host-resolver-rules=MAP * ~NOTFOUND",
    ],
  });
  try {
    const p = await browser.newPage({ offline: true });
    const errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("request", (r) => {
      if (!r.url().startsWith("file:")) errors.push(r.url());
    });
    await p.goto(pathToFileURL(resolve(html)).href);
    await merchant(p, dest + ".seller.zip");
    await board(p);
    await checkSignals(p, dest);
    await changeTable(p);
    for (const width of [320, 390, 768, 1360]) {
      await p.setViewportSize({ width, height: 880 });
      assert(
        await p.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
    }
    await download(p, dest);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}
if (require.main === module)
  (async () => {
    const dir = fs.mkdtempSync(join(os.tmpdir(), "shop-pack-"));
    try {
      await build(process.argv[2] || "docs/pin.ko.html", join(dir, "shop.zip"));
      console.log(
        "Four widths · offline · 32 cost, 10 pulse, 96 changed-row scenarios and 7 deadlines · 6 add-on files and 3 ZIPs · 1 KRW boundaries",
      );
    } finally {
      fs.rmSync(dir, { recursive: true, force: true });
    }
  })().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
module.exports = build;
