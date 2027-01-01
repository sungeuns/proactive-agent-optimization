"use strict";
// Run the same HTML from disk. The fixture includes neither merchant nor account data.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { pathToFileURL } = require("node:url");
const path = require("node:path");
const pageURL = pathToFileURL(
  path.resolve(__dirname, "../docs/catch-proof.ko.html"),
).href;
const file = (name, data) => ({
  name,
  mimeType: "application/octet-stream",
  buffer: Buffer.from(data),
});
const json = (i, p, stock = 1) =>
  file(
    "saved-" + i + ".json",
    JSON.stringify({
      page: 1,
      size: 50,
      totalElements: 1,
      totalPages: 1,
      first: true,
      last: true,
      contents: [
        {
          originProductNo: 101,
          channelProducts: [
            {
              originProductNo: 101,
              channelProductNo: 901,
              channelServiceType: "STOREFARM",
              statusType: "SALE",
              channelProductDisplayStatusType: "ON",
              salePrice: 150000,
              discountedPrice: p,
              deliveryFee: 3000,
              stockQuantity: stock,
              name: "NEVER_RENDER_THIS",
              modifiedDate: "2026-03-15T09:00:00+09:00",
            },
          ],
        },
      ],
    }),
  );
function catalog(i, prices) {
  const header =
    "Handle,Variant SKU,Published,Status,Variant Price,Variant Compare At Price,Option1 Name,Option1 Value,Variant Inventory Tracker,Variant Inventory Qty,Variant Requires Shipping";
  return file(
    "csv-" + i + ".csv",
    "\ufeff" +
      header +
      "\r\n" +
      prices
        .map((p, j) =>
          [
            "item-" + j,
            "SKU" + j,
            "true",
            "active",
            p,
            "",
            "Title",
            "Default Title",
            "shopify",
            4,
            true,
          ].join(","),
        )
        .join("\r\n") +
      "\r\n",
  );
}
(async () => {
  const browser = await chromium.launch();
  try {
    const ctx = await browser.newContext({
      offline: true,
      serviceWorkers: "block",
      locale: "ko-KR",
    });
    const page = await ctx.newPage();
    page.setDefaultTimeout(4500);
    const problems = [];
    page.on("request", (r) => {
      if (r.url() !== pageURL) problems.push(r.url());
    });
    page.on("pageerror", (e) => problems.push(e.message));
    page.on("console", (event) => {
      if (event.type() === "error") problems.push(event.text());
    });
    await page.goto(pageURL);
    const id = (k) => page.locator("#" + k);
    const read = (k) => id(k).textContent();
    const click = (k) => id(k).click();
    const expect = async (k, re) => assert.match(await read(k), re, k);
    const fit = async () =>
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth + 1,
        ),
        "horizontal scroll",
      );
    for (const width of [320, 360, 390, 768, 1024, 1440]) {
      await page.setViewportSize({ width, height: 860 });
      await fit();
      await expect("whole", /5번째/);
      assert.equal(await page.locator("#sequence .kept").count(), 5);
    }
    await page.getByRole("button", { name: "108,000원", exact: true }).click();
    await expect("whole", /4번째/);
    await id("cap").fill("112000");
    await expect("whole", /근거 없음/);
    await id("cap").fill("111999");
    await expect("whole", /4번째/);
    await id("cap").fill("98000");
    await expect("explain", /넘습니다/);
    await id("cap").fill("10.001");
    await expect("whole", /—/);
    await page.locator("#clock summary").press("Enter");
    const labels = () =>
      page.locator("#clock-rows td:last-child").allTextContents();
    assert.deepEqual(await labels(), ["오인", "보류", "보류", "보류"]);
    await id("scenario").selectOption("hidden");
    assert.deepEqual(await labels(), ["누락", "누락", "재검토", "재검토"]);
    await id("scenario").selectOption("fall");
    assert.deepEqual(await labels(), ["오인", "오인", "오인", "보류"]);
    await page.setViewportSize({ width: 320, height: 800 });
    await page.locator("#clock summary").press("Enter");
    await click("show-trials");
    const source = require("../results/measured/catch-proof-age.json").hours;
    for (const hours of ["72", "144"]) {
      await id("hours").selectOption(hours);
      for (const n of ["2", "7", "13", "25"]) {
        await id("reads").selectOption(n);
        for (const limit of ["equal", "below"]) {
          await id("basis").selectOption(limit);
          const panel = source[hours].budgets[n].caps[limit];
          const expected = [
            "file",
            "changed",
            "previous",
            "conservative",
            "delta",
          ].flatMap((key) =>
            ["tp", "fp", "fn"].map((col) =>
              panel[key][col].toLocaleString("en-US"),
            ),
          );
          assert.deepEqual(
            await page.locator("#trial-rows td").allTextContents(),
            expected,
          );
          await fit();
        }
      }
    }
    await fit();
    await click("own");
    await fit();
    const submit = async () => {
      await id("confirm").check();
      await click("run");
    };
    const result = async () => {
      await submit();
      await id("result").waitFor({ state: "visible" });
      await fit();
    };
    const files = async (f) => {
      await id("files").setInputFiles(f);
      assert.ok(await id("run").isDisabled());
      assert.ok(await id("result").isHidden());
    };
    assert.ok(await id("currency").isDisabled());
    await files([json(1, 99000)]);
    await expect("status", /2~32/);
    await files([json(1, 99000), json(3, 99000), json(2, 120000)]);
    await result();
    await expect("findings", /상품은 0개/);
    await page.getByRole("button", { name: "3번 파일 위로" }).click();
    assert.ok(await id("run").isDisabled());
    assert.ok(await id("result").isHidden());
    await result();
    await expect("findings", /1개에서 놓치는/);
    await expect("whole", /3번째/);
    assert.ok(!(await page.content()).includes("NEVER_RENDER_THIS"));
    await files([json(1, 99000), json(2, 120000, 0), json(3, 99000)]);
    await result();
    await expect("counts", /0개 비교 · 1개 보류/);
    assert.ok(await id("focus").isHidden());
    await files([json(1, 99000), file("bad.json", "{SECRET-NEVER-QUOTE")]);
    await submit();
    await page.waitForFunction(() =>
      document.querySelector("#status").textContent.includes("2번째"),
    );
    assert.ok(!(await page.content()).includes("SECRET-NEVER-QUOTE"));
    await files([json(1, 99000), file("utf.json", [255, 254])]);
    await submit();
    await page.waitForFunction(() =>
      document.querySelector("#status").textContent.includes("UTF-8"),
    );
    await id("format").selectOption("shopify");
    await id("currency").selectOption("USD");
    await page.setViewportSize({ width: 320, height: 880 });
    const csv = [
      catalog(1, ["120.01", "97.00"]),
      catalog(2, ["98.20", "112.02"]),
      catalog(3, ["99.99", "99.99"]),
    ];
    await files(csv);
    await fit();
    await result();
    await expect("source", /SKU1/);
    await expect("gap", /99.99 USD 이상 112.02 USD 미만/);
    await id("choose").selectOption({ index: 1 });
    await expect("source", /SKU0/);
    await expect("ends", /3번째/);
    await expect("whole", /2번째/);
    await id("currency").selectOption("EUR");
    assert.ok(await id("result").isHidden());
    assert.ok(await id("run").isDisabled());
    await result();
    await expect("gap", /EUR/);
    await files(
      Array.from({ length: 32 }, (_, i) =>
        catalog(i, ["9999999999999" + (72 - i) + ".99"]),
      ),
    );
    await result();
    assert.equal(await page.locator("#sequence .kept").count(), 32);
    await click("clear");
    assert.ok(await id("result").isHidden());
    assert.equal(await id("cap").inputValue(), "");
    assert.equal(await id("files").inputValue(), "");
    assert.ok(!(await page.content()).includes("SKU0"));
    // Clearing during the asynchronous read must also invalidate its callback.
    await click("own");
    await files(csv);
    await page.evaluate(() => {
      const original = File.prototype.arrayBuffer;
      File.prototype.arrayBuffer = function () {
        return new Promise((resolve) => {
          window.release = () => resolve(original.call(this));
        });
      };
    });
    await submit();
    await click("clear");
    await page.evaluate(() => window.release());
    await click("sample");
    await expect("source", /가상 매장/);
    await expect("whole", /5번째/);
    await fit();
    assert.deepEqual(problems, []);
    await ctx.close();
    console.log(
      "Offline sample, input guards, reordering, private thresholds and reset verified at six widths.",
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
