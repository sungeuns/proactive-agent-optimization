"use strict";
const assert = require("node:assert/strict"),
  path = require("node:path"),
  fs = require("node:fs"),
  { pathToFileURL } = require("node:url");
const root = path.join(__dirname, ".."),
  file = path.join(root, "docs/renew-roundtrip.ko.html"),
  url = pathToFileURL(file).href;
const html = fs.readFileSync(file, "utf8"),
  data = JSON.parse(html.match(/const data = (.+);/)[1]),
  kit = Buffer.from(
    html.match(/const bundle = "([a-zA-Z0-9+/=]+)";/)[1],
    "base64",
  );
assert.equal(data.events.length, 22);
assert(html.includes("connect-src 'none'"));
for (const k of [
  "tools/offerwatch_renew_roundtrip_audit.js",
  "examples/renew-roundtrip/ui.js",
])
  assert(html.includes(fs.readFileSync(path.join(root, k), "utf8").trim()));
for (const k of ["", "artifacts"]) {
  const f = path.join(root, k, "OfferWatch-Roundtrip.zip");
  if (fs.existsSync(f)) assert.deepEqual(kit, fs.readFileSync(f));
}
async function checkReplacement(p, put, ev, rec, status) {
  // Same filename, event code and price, but a different shop batch.
  const other = ev.replace("100001", "120000").replace(",2000", ",3000");
  const setReceipts = async () => {
    await p.fill("#notes", rec);
    await p.click("#run");
    await status(/둘 다 성공 1/);
  };
  const unknown = async () => {
    assert.equal(await p.inputValue("#notes"), "");
    await p.click("#run");
    await status(/비교 미확인 1/);
  };
  await put("#shopFile", other);
  await p.waitForFunction(
    (text) => document.querySelector("#shopCsv").value === text,
    other,
  );
  assert(await p.isHidden("#result"));
  await unknown();
  await setReceipts();
  await p.fill("#limit", "95000");
  assert.equal(await p.inputValue("#notes"), rec);
  await p.fill("#shopCsv", ev);
  await unknown();

  // Gate a selected file's read so subsequent edits, failures and replacements
  // can be tested in both completion orders without depending on timer delays.
  async function hold(id, text, fail = false) {
    await p.evaluate(
      ({ id, text, fail }) => {
        const input = document.querySelector(id);
        const file = new File([text], "lab.csv");
        file.arrayBuffer = () =>
          new Promise((resolve, reject) => {
            window.finishRead = () =>
              fail
                ? reject(Error("read"))
                : resolve(new TextEncoder().encode(text).buffer);
          });
        Object.defineProperty(input, "files", {
          value: [file],
          configurable: true,
        });
        window.pendingRead = input.onchange();
        delete input.files;
      },
      { id, text, fail },
    );
    assert(await p.isDisabled("#run"));
    assert(await p.isHidden("#result"));
  }
  const finish = () =>
    p.evaluate(() => {
      window.finishRead();
      return window.pendingRead;
    });
  await hold("#noteFile", rec);
  await p.fill("#shopCsv", other);
  await finish();
  await unknown();
  await hold("#shopFile", ev, true);
  await put("#shopFile", other);
  await p.waitForFunction(() => !document.querySelector("#run").disabled);
  await setReceipts();
  await finish();
  await status(/둘 다 성공 1/);
  await hold("#shopFile", ev);
  await p.fill("#notes", rec);
  assert(await p.isDisabled("#run"));
  await finish();
  await p.click("#run");
  await status(/A만 1/);
  await put("#noteFile", Buffer.from([0xff]));
  await p.waitForFunction(() =>
    document.querySelector("#error").textContent.includes("화면 기록 파일"),
  );
  assert(await p.isDisabled("#run"));
  assert(await p.isHidden("#result"));
  assert.equal(await p.inputValue("#notes"), "");
  await p.click("#clear");
  await status(/비교 미확인 1/);
  await p.fill("#notes", rec);
  await put("#shopFile", Buffer.alloc(1000001));
  assert.match(await p.innerText("#error"), /매장 가격 파일/);
  assert.equal(await p.inputValue("#shopCsv"), "");
  assert.equal(await p.inputValue("#notes"), "");
  assert(await p.isDisabled("#run"));
  await hold("#shopFile", ev);
  await p.click("#reset");
  await finish();
  assert.equal(await p.inputValue("#shopCsv"), data.shop);
  assert.equal(await p.inputValue("#notes"), data.observations);
  await status(/재할인 4건/);
}
async function main() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 720, 930, 1280]) {
      console.log("Checking", width);
      const p = await browser.newPage({
          viewport: { width, height: 900 },
          acceptDownloads: true,
        }),
        issues = [];
      p.setDefaultTimeout(8500);
      p.on("pageerror", (e) => issues.push(e.message));
      p.on("request", (r) => {
        if (r.url() !== url) issues.push(r.url());
      });
      const layout = async () =>
        assert(
          await p.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          "overflow " + width,
        );
      await p.goto(url);
      await layout();
      assert.deepEqual(issues, []);
      await p.waitForFunction(
        () =>
          [...document.querySelectorAll("canvas")].length === 2 &&
          [...document.querySelectorAll("canvas")].every((c) =>
            c
              .getContext("2d")
              .getImageData(0, 0, 620, 170)
              .data.some((v, i) => i % 4 !== 3 && v > 0),
          ),
      );
      if (process.env.OW_PREVIEW && [390, 1280].includes(width))
        await p.screenshot({
          path: path.join(process.env.OW_PREVIEW, "rt-" + width + ".png"),
          fullPage: true,
        });
      await p.locator("details").first().locator("summary").click();
      for (const fmt of ["html", "json"]) {
        await p.selectOption("#format", fmt);
        assert.equal(
          await p.textContent("#raw"),
          [data.native[99000][fmt], data.native[98000][fmt]].join("\n\n"),
        );
        for (const name of new Set(data.events.map((e) => e.kind))) {
          if (name === "front" || name === "back")
            await p.locator("#" + name).press("Enter");
          else await p.selectOption("#extra", name);
          const j = data.events.findIndex((e) => e.kind === name);
          const expected = data.events
            .slice(j, j + 2)
            .flatMap((e) =>
              e.reports.filter(
                (r, i) => i % 2 === Number(fmt === "json") && r.first !== null,
              ),
            );
          const actual = await p.innerText("#traces");
          assert.equal(await p.locator(".track i").count(), expected.length);
          for (const r of expected)
            assert(actual.includes(r.first + "~" + r.last + "ms"));
          await layout();
        }
      }
      assert.equal(data.history.events, 404115);
      assert.equal(Object.keys(data.history.options).length, 9);
      for (const [id, vals] of Object.entries(data.history.options)) {
        await p.selectOption("#policy", id);
        const market = await p.innerText("#market");
        for (const n of vals)
          if (n !== null)
            assert(market.includes(n.toLocaleString("ko-KR") + "건"));
        await layout();
      }
      await p.click("#jump");
      assert.equal(
        await p.evaluate(() => document.activeElement.id),
        "shopTitle",
      );
      const status = async (re) =>
        assert.match(await p.innerText("#result"), re);
      await status(/재할인 4건/);
      await status(/B만 2/);
      await p.click("#clear");
      await status(/비교 미확인 4/);
      await p.click("#reset");
      await p.fill("#shopCsv", "oops");
      await p.click("#run");
      assert(await p.isHidden("#result"));
      assert.match(await p.innerText("#error"), /열 이름/);
      const put = async (id, str) =>
        p.setInputFiles(id, {
          name: "lab.csv",
          mimeType: "text/csv",
          buffer: Buffer.from(str),
        });
      const ev = data.shop.split("\n")[0] + "\nabc,100001,90000,90000,1,2000";
      await put("#shopFile", ev);
      await p.waitForFunction(
        (s) => document.querySelector("#shopCsv").value === s,
        ev,
      );
      assert.equal(await p.inputValue("#notes"), "");
      const rec =
        data.observations.split("\n")[0] +
        "\nabc,A,shown,90000,100,1100\nabc,B,shown,90000,100,2000";
      await put("#noteFile", rec);
      await p.waitForFunction(
        (s) => document.querySelector("#notes").value === s,
        rec,
      );
      await p.click("#run");
      await status(/A만 1/);
      await status(/마감 초과 1/);
      if (width === 390 || width === 1280)
        await checkReplacement(p, put, ev, rec, status);
      await p.fill("#limit", "0");
      await p.click("#run");
      assert.match(await p.innerText("#error"), /한도/);
      await p.click("#reset");
      await p.click("#detail summary");
      assert.equal(await p.locator("#rows div").count(), 8);
      await layout();
      if (width === 1280) {
        const wait = p.waitForEvent("download");
        await p.click("#kit");
        const download = await wait;
        assert.equal(download.suggestedFilename(), "OfferWatch-Roundtrip.zip");
        assert.deepEqual(fs.readFileSync(await download.path()), kit);
      }
      assert.deepEqual(issues, []);
      await p.close();
    }
  } finally {
    await browser.close();
  }
  console.log(
    "5 widths, 9 scenarios × 2 formats, local CSV, deadlines, keyboard and ZIP checked.",
  );
}
console.log("Offline bundle and lab data checked.");
if (!process.argv.includes("--data-only"))
  main().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
