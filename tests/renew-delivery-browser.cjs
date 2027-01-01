"use strict";
// Open the exact bundled page in an offline browser, then consume its actual downloads.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { spawnSync } = require("node:child_process");

const archive = process.argv[2]
  ? path.resolve(process.argv[2])
  : path.join(__dirname, "..", "artifacts", "ReturnWatch.pyz");
const python = process.env.RENEW_PYTHON || "python3";
function invoke(args, input, exit = 0) {
  const child = spawnSync(python, ["-I", "-B", archive, ...args], {
    input,
    timeout: 30000,
    maxBuffer: 1024 * 1024,
  });
  if (child.error) throw child.error;
  assert.equal(child.status, exit, child.stderr.toString("utf8"));
  assert.equal(child.stderr.length, 0);
  return child.stdout;
}
async function replay(page, kind, excluded) {
  await page.locator("#" + kind).click();
  const section = page.locator("#seller");
  if (!(await section.evaluate((node) => node.open))) {
    await section.locator("summary").click();
  }
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.locator("#pack").click(),
  ]);
  assert.equal(download.suggestedFilename(), "OfferWatch-public-prices.json");
  const bytes = fs.readFileSync(await download.path());
  assert.deepEqual(bytes, invoke(["example", kind]));
  await download.delete();
  for (const sku of ["PEN", "CUP", "BOX", "BAG"]) {
    const args = ["replay", "--watch", sku];
    const result = JSON.parse(invoke(args, bytes));
    assert.equal(result.sample, kind);
    assert.equal(result.watch, sku);
    assert.equal(result.processes, 4);
    assert.equal(result.simulation, true);
    assert.equal(result.sent, 0);
    assert.equal(result.orders, 0);
    const expected = [sku === excluded ? 0 : 1, 0, 1, 0];
    assert.deepEqual(result.sequence, expected);
    assert.equal(result.steps.length, 4);
    for (const [i, step] of result.steps.entries()) {
      assert.deepEqual(step.check, expected[i] ? [sku] : []);
      if (expected[i]) assert.equal(step.simulated_receipt.total, 99000);
      else assert.equal(step.simulated_receipt, null);
    }
  }
  const edited = Buffer.from(bytes.toString("utf8").replace("95000", "94999"));
  assert.notDeepEqual(edited, bytes);
  const held = JSON.parse(invoke(["replay", "--watch", "PEN"], edited, 2));
  assert.deepEqual(held, {
    simulation: true,
    status: "hold",
    orders: 0,
    sent: 0,
  });
  console.log(
    "PASS",
    kind,
    bytes.length,
    "bytes, four independent watches, edited packet held",
  );
}

(async () => {
  const html = invoke(["page"]);
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "returnwatch-browser-"));
  const filename = path.join(folder, "renew-calendar.ko.html");
  let browser;
  try {
    fs.writeFileSync(filename, html, { flag: "wx" });
    const url = pathToFileURL(filename).href;
    browser = await chromium.launch();
    const page = await browser.newPage({
      offline: true,
      acceptDownloads: true,
      locale: "ko-KR",
    });
    page.setDefaultTimeout(6000);
    const requests = [],
      errors = [];
    page.on("request", (request) => requests.push(request.url()));
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto(url);
    await replay(page, "brief", "BAG");
    await replay(page, "shift", "CUP");
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, [url]);
    console.log(
      "PASS Chromium",
      browser.version(),
      "two downloaded catalogs, eight replays, 32 fresh workers, no network",
    );
  } finally {
    if (browser) await browser.close();
    if (fs.existsSync(filename)) fs.unlinkSync(filename);
    fs.rmdirSync(folder);
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
