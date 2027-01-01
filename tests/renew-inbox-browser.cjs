"use strict";
const assert = require("node:assert/strict"),
  { chromium } = require("playwright"),
  { pathToFileURL } = require("node:url"),
  fs = require("node:fs"),
  path = require("node:path");
const root = path.resolve(process.argv[2] || path.join(__dirname, "..")),
  fixture = (k) => path.join(root, "examples/renew-inbox", k);
(async () => {
  const b = await chromium.launch();
  try {
    for (const width of [320, 380, 768, 1060, 1280]) {
      const p = await b.newPage({
        offline: true,
        viewport: { width, height: 880 },
      });
      p.setDefaultTimeout(4500);
      const urls = [],
        errors = [];
      p.on("request", (r) => urls.push(r.url()));
      p.on("pageerror", (e) => errors.push(e.message));
      await p.goto(
        pathToFileURL(path.join(root, "docs/renew-inbox.ko.html")).href,
      );
      const result = () => p.innerText("#big");
      const restore = () => p.click("#sample");
      const fit = async () =>
        assert.equal(
          await p.evaluate(
            () => document.documentElement.scrollWidth > innerWidth,
          ),
          false,
        );
      assert.equal(await result(), "2개");
      await fit();
      await p.click("#amend");
      assert.equal(await result(), "5개");
      assert.equal(await p.locator(".duplicate").count(), 2);
      await fit();
      await p.selectOption("#limit", "3");
      assert.equal(await result(), "3개");
      await p.uncheck("#allow");
      assert.equal(await p.locator(".unit").count(), 0);
      await p.check("#allow");
      assert.equal(await result(), "3개");
      await p.fill("#at", "1767657600000");
      assert.equal(await result(), "보류");
      await p.fill("#end", "1767571200100");
      assert.equal(await p.isDisabled("#download"), true);
      await restore();
      const watch = await p.inputValue("#private");
      const download = async () => {
        const future = p.waitForEvent("download");
        await p.click("#download");
        const file = await future;
        assert.equal(file.suggestedFilename(), "offerwatch-public.json");
        const data = fs.readFileSync(await file.path());
        assert.deepEqual(data, fs.readFileSync(fixture("public.json")));
        await file.delete();
      };
      await download();
      await p.fill(
        "#private",
        watch.replaceAll("100000", "94950").replaceAll("WX-106", "MY-PRIVATE"),
      );
      await download();
      await p.click("#amend");
      assert.equal(await result(), "4개");
      await p.fill("#private", watch + "<script>invalid</script>\n");
      assert.equal(await result(), "보류");
      assert.equal(await p.locator(".unit").count(), 0);
      await p.click("#clear");
      for (const id of ["at", "private", "shop", "delay", "end"])
        assert.equal(await p.inputValue("#" + id), "");
      await p.setInputFiles("#shopFile", fixture("shop.csv"));
      await p.waitForFunction(() =>
        document.querySelector("#shop").value.startsWith("sku,"),
      );
      assert.equal(await p.inputValue("#end"), "");
      await p.fill("#end", "1767657600000");
      await p.setInputFiles("#privateFile", fixture("watch.csv"));
      await p.waitForFunction(() =>
        document.querySelector("#private").value.startsWith("sku,"),
      );
      assert.equal(await p.isChecked("#allow"), false);
      await p.fill("#at", "1767571205000");
      await p.check("#allow");
      assert.equal(await result(), "5개");
      await fit();
      await p.setInputFiles("#shopFile", {
        name: "bad.csv",
        mimeType: "text/csv",
        buffer: Buffer.alloc(524289),
      });
      await p.waitForFunction(() =>
        document.querySelector("#notice").textContent.includes("512 KiB"),
      );
      assert.equal(await p.isDisabled("#download"), true);
      await p.click("#clear");
      await restore();
      assert.equal(await result(), "2개");
      assert.deepEqual(errors, []);
      assert.equal(urls.length, 1);
      await p.close();
      console.log(
        width,
        "PASS CSV, wait, amended, local-only, expiry, upload, reset and export bytes",
      );
    }
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
