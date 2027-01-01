"use strict";
// One isolated document per case. Observe the six cells from screenshots only.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { readFileSync } = require("node:fs");
const { setTimeout: delay } = require("node:timers/promises");
const { chromium } = require("playwright");
const sharp = require("sharp");
const W = 216,
  H = 88;
const html = `<!doctype html><html lang="ko"><meta charset="utf-8"><style>
*{box-sizing:border-box}body{margin:0;background:#f4f5ed;display:grid;grid-template-columns:repeat(3,${W}px)}
section{height:${H}px;padding:4px 6px;overflow:hidden}
p{width:204px;height:37px;line-height:37px;margin:1px 0;color:white;background:#104640;
text-align:center;border-radius:7px;font-family:system-ui;font-size:15px;font-weight:bold}
</style><body>${"<section></section>".repeat(6)}</body></html>`;

async function capture(cdp) {
  const { data } = await cdp.send("Page.captureScreenshot", {
    format: "png",
    optimizeForSpeed: true,
  });
  const { data: pixels, info } = await sharp(Buffer.from(data, "base64"))
    .removeAlpha()
    .raw()
    .toBuffer({ resolveWithObject: true });
  assert.deepEqual([info.width, info.height, info.channels], [W * 3, H * 2, 3]);
  return Array.from({ length: 6 }, (_, i) => {
    const hash = createHash("sha256");
    for (let y = 0; y < H; y++) {
      const offset = ((Math.floor(i / 3) * H + y) * W * 3 + (i % 3) * W) * 3;
      hash.update(pixels.subarray(offset, offset + W * 3));
    }
    return hash.digest("hex");
  });
}

async function calibrate(page, cdp) {
  await page.setContent(html);
  for (const path of ["docs/catch-surface.js", "docs/catch-mount.js"])
    await page.addScriptTag({ path });
  await page.evaluate(() => {
    const cells = Array.from(document.querySelectorAll("section"));
    function build({ sku, total }) {
      const line = document.createElement("p");
      line.textContent = sku + "  ·  " + total.toLocaleString("ko-KR") + "원";
      return line;
    }
    window.sample = async (total) => {
      for (const slot of cells) {
        slot.replaceChildren();
        if (total) slot.append(build({ sku: "SKU0000", total }));
      }
      await document.fonts.ready;
      await new Promise((done) =>
        requestAnimationFrame(() => requestAnimationFrame(done)),
      );
    };
    window.begin = ({ watch, requests, zero }) => {
      const elapsed = () => Date.now() - zero;
      const clock = () => requests[0].observed * 1000 + elapsed();
      const hosts = cells.map((slot) => {
        if (OfferMount.bind(slot, watch) !== "bound") throw Error("bind");
        return OfferMount.create({ slot, clock, build });
      });
      window.submit = () => {
        const start = elapsed();
        const status = hosts.map((host, i) => host.present(requests[i]));
        return { start, end: elapsed(), status };
      };
    };
  });
  const templates = {};
  let blank;
  for (const amount of [0, 99000, 98000, 100000, 97000, 0]) {
    await page.evaluate((n) => sample(n), amount);
    const keys = await capture(cdp);
    assert.deepEqual(await capture(cdp), keys);
    if (!amount) assert.deepEqual(keys, (blank ??= keys));
    // Rasterization can differ by cell position. Reject any label collision.
    const label = amount ? String(amount) : "blank";
    for (const key of keys) assert.equal((templates[key] ??= label), label);
  }
  assert.equal(new Set(Object.values(templates)).size, 5);
  return templates;
}

async function run(page, cdp, templates, { name, watch, requests }) {
  assert.equal(requests.length, 6);
  assert.equal(new Set(requests.map((r) => r.observed)).size, 1);
  const zero = Date.now(),
    since = () => Date.now() - zero;
  await page.evaluate((input) => begin(input), { watch, requests, zero });
  const frames = [],
    attempts = [];
  const submit = async () => {
    await delay(Math.max(0, 200 - since()));
    attempts.push(await page.evaluate(() => submit()));
    await delay(300);
    attempts.push(await page.evaluate(() => submit()));
  };
  const observe = async () => {
    while (true) {
      const start = since(),
        raw = await capture(cdp);
      frames.push([start, raw.map((k) => templates[k] ?? "?"), since()]);
      if (attempts.length === 2 && start >= attempts[0].end + 4000) return;
      if (start > 10000) throw Error("submit timeout");
      await delay(9);
    }
  };
  await Promise.all([observe(), submit()]);
  return { name, attempts, frames };
}

async function main() {
  const jobs = JSON.parse(readFileSync(0, "utf8"));
  const browser = await chromium.launch();
  try {
    const rows = [],
      errors = [];
    let templates;
    for (const job of jobs) {
      const page = await browser.newPage({
        offline: true,
        serviceWorkers: "block",
        locale: "ko-KR",
        viewport: { width: W * 3, height: H * 2 },
        deviceScaleFactor: 1,
      });
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", () => errors.push("unexpected request"));
      const cdp = await page.context().newCDPSession(page);
      const table = await calibrate(page, cdp);
      templates ??= table;
      assert.deepEqual(table, templates);
      rows.push(await run(page, cdp, templates, job));
      await page.close();
    }
    assert.deepEqual(errors, []);
    process.stdout.write(
      JSON.stringify({ version: browser.version(), templates, rows }),
    );
  } finally {
    await browser.close();
  }
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
