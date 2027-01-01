"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { pathToFileURL } = require("node:url");
const ui = require("../examples/renew-doorbell/ui.js");
const root = path.join(__dirname, ".."),
  web = path.join(root, "docs/renew-doorbell.ko.html");
const html = fs.readFileSync(web, "utf8");
const data = JSON.parse(html.match(/const data = (.+);/)[1]);
const zip = Buffer.from(
  html.match(/const bundle = "([a-zA-Z0-9+/=]*)";/)[1],
  "base64",
);
assert.deepEqual(
  data.samples,
  require("../results/measured/catch-renew-doorbell.json").samples,
);
assert.equal(data.samples.length, 42);
assert.deepEqual(
  data.extension,
  require("../results/measured/catch-renew-doorbell-close.json").samples.slice(
    0,
    12,
  ),
);
assert(
  html.includes(
    fs
      .readFileSync(path.join(root, "examples/renew-doorbell/ui.js"), "utf8")
      .trim(),
  ),
);
assert(!html.includes("/* DATA */"));
assert(html.includes("connect-src 'none'"));
assert(zip.length > 0);
for (const prefix of ["artifacts", ""]) {
  const filename = path.join(root, prefix, "OfferWatch-Doorbell.zip");
  if (fs.existsSync(filename)) assert.deepEqual(fs.readFileSync(filename), zip);
}
const extra = data.extension || [];
function verify(row) {
  const times = row.frames;
  assert(times.length > 0 && times.at(-1)[0] >= 1800);
  let length = 0,
    after = 0,
    last = null,
    first = -1;
  for (const [i, [at, state]] of times.entries()) {
    assert(["exact", "blank", "wrong", "unknown"].includes(state));
    assert(Number.isInteger(at) && (!i || at > times[i - 1][0]));
    if (!["exact", "wrong"].includes(state)) continue;
    if (first < 0) first = i;
    if (at >= 1800) {
      after++;
      last = at - 1800;
      continue;
    }
    if (state === "wrong") continue;
    let j = i;
    while (
      j > 0 &&
      times[j - 1][1] === "exact" &&
      times[j][0] - times[j - 1][0] <= 100
    )
      j--;
    length = Math.max(length, at - times[j][0]);
  }
  assert.deepEqual(ui.score(row), {
    first,
    length,
    after,
    last,
    unknown: times.filter((t) => t[1] === "unknown").length,
  });
  return { first, length, after, last };
}
for (const row of data.samples) {
  const { after, length } = verify(row);
  assert.equal(after > 0, row.scene === "crash");
  assert.equal(
    length >= 1000,
    row.result.status === "requested" && row.scene !== "blocked",
  );
}
for (const row of extra) {
  assert(["clear", "crash", "queue"].includes(row.scene));
  assert.equal(typeof row.backup, "boolean");
  assert.equal(typeof row.html, "boolean");
  verify(row);
}
assert.equal(
  ui.score({
    frames: [
      [0, "exact"],
      [101, "exact"],
      [102, "exact"],
      [103, "unknown"],
      [104, "exact"],
      [1800, "exact"],
    ],
  }).length,
  1,
);
assert.equal(
  ui.score({
    frames: [
      [1799, "exact"],
      [1800, "exact"],
    ],
  }).after,
  1,
);
console.log(
  data.samples.length +
    " web trials, " +
    extra.length +
    " extension trials, offline bundle and deadline boundaries checked.",
);
async function main() {
  const browser = await require("playwright").chromium.launch();
  try {
    await Promise.all(
      [320, 390, 720, 920, 1280].map(async (width) => {
        const page = await browser.newPage({
            viewport: { width, height: 830 },
          }),
          errors = [],
          url = pathToFileURL(web).href;
        page.setDefaultTimeout(9500);
        page.on("pageerror", (e) => errors.push(e.message));
        page.on("request", (r) => {
          if (r.url() !== url) errors.push(r.url());
        });
        await page.goto(url);
        const layout = async () =>
          assert(
            await page.evaluate(
              () => document.documentElement.scrollWidth <= innerWidth,
            ),
            "overflow " + width,
          );
        const choose = async (row) => {
          const ext = typeof row.backup === "boolean",
            which = ext ? "extension" : "web";
          if ((await page.inputValue("#source")) !== which)
            await page.selectOption("#source", which);
          for (const [id, value] of [
            ["scene", row.scene],
            ext ? ["backup", String(row.backup)] : ["kind", row.kind],
            ["format", row.html ? "html" : "json"],
          ]) {
            if ((await page.inputValue("#" + id)) !== value)
              await page.selectOption("#" + id, value);
          }
          const m = verify(row);
          assert.equal(
            await page.innerText("#duration"),
            m.length.toLocaleString("ko-KR") + "ms",
          );
          assert.equal(
            await page.innerText("#stale"),
            m.after ? "표본 " + m.after + "개" : "관측되지 않음",
          );
          assert.equal(await page.isDisabled("#first"), m.first < 0);
          assert.equal(await page.locator(".row.selected").count(), 1);
          const frames = row.frames,
            point = Math.floor(frames.length / 2);
          await page.locator("#frame").evaluate((x, i) => {
            x.value = String(i);
            x.dispatchEvent(new Event("input"));
          }, point);
          assert(
            (await page.innerText("#elapsed")).startsWith(
              frames[point][0].toLocaleString("ko-KR") + "ms",
            ),
          );
          await layout();
        };
        await layout();
        assert.deepEqual(errors, []);
        assert.equal(await page.isVisible("#sourceBox"), extra.length > 0);
        await page.click("#missed");
        assert.equal(await page.inputValue("#scene"), "gap");
        await page.selectOption("#kind", "last");
        assert.equal(await page.innerText("#duration"), "0ms");
        await page.click("#waited");
        assert.match(await page.innerText("#passed"), /미만/);
        await page.click("#halt");
        assert.match(await page.innerText("#passed"), /이상/);
        await page.click("#end");
        assert.equal(
          await page.locator("#panel").getAttribute("data-state"),
          "stale",
        );
        await page.click("#first");
        assert.equal(
          await page.locator("#panel").getAttribute("data-state"),
          "seen",
        );
        await page.click("#deadline");
        assert.match(await page.innerText("#position"), /마감 (시점|후)/);
        await page.locator("#frame").press("Home");
        assert.equal(await page.inputValue("#frame"), "0");
        await page.click("#normal");
        await page.click("#reference summary");
        await page.waitForSelector('#wrong[data-source="web"]');
        assert(
          await page.evaluate(
            () =>
              document.getElementById("exact").toDataURL() !==
              document.getElementById("wrong").toDataURL(),
          ),
        );
        await page.selectOption("#source", "extension");
        await page.waitForSelector('#wrong[data-source="extension"]');
        await layout();
        for (const selector of ["summary", "p", "small"])
          assert.equal(
            await page
              .locator("#reference " + selector)
              .evaluate((el) => getComputedStyle(el).color),
            "rgb(22, 62, 54)",
          );
        if (process.env.OW_PREVIEW && width === 390)
          await page.locator("#reference").screenshot({
            path: path.join(process.env.OW_PREVIEW, "reference-390.png"),
          });
        await page.click("#reference summary");
        await page.click("#normal");
        if (process.env.OW_PREVIEW && [390, 1280].includes(width))
          await page.screenshot({
            path: path.join(
              process.env.OW_PREVIEW,
              "doorbell-" + width + ".png",
            ),
            fullPage: true,
          });
        for (const row of width === 1280
          ? [...data.samples, ...extra]
          : [data.samples[12], data.samples[32], ...extra.slice(-2)])
          await choose(row);
        if (width === 1280) {
          const next = page.waitForEvent("download");
          await page.click("#kit");
          const download = await next;
          assert.equal(download.suggestedFilename(), "OfferWatch-Doorbell.zip");
          assert.deepEqual(fs.readFileSync(await download.path()), zip);
        }
        assert.deepEqual(errors, []);
        await page.close();
      }),
    );
    console.log(
      "Five viewport widths, condition selectors, frame slider and offline download verified.",
    );
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  main().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
