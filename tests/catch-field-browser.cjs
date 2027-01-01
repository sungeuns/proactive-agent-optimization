"use strict";
const { chromium } = require("playwright"),
  assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path");
const root = path.resolve(__dirname, "..");
const uri = require("node:url").pathToFileURL(
  path.join(root, "docs/catch-field.ko.html"),
).href;
(async () => {
  const b = await chromium.launch();
  try {
    const errors = [];
    const p = await b.newPage({ offline: true, locale: "ko-KR" });
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("request", (q) => {
      if (q.url() !== uri && !q.url().startsWith("blob:")) errors.push(q.url());
    });
    p.setDefaultTimeout(4500);
    await p.goto(uri);
    const id = (k) => p.locator("#" + k);
    for (const n of [320, 360, 390, 425, 575, 720, 780, 781, 860, 1010, 1390]) {
      await p.setViewportSize({ width: n, height: 1010 });
      assert.equal(
        await p.evaluate(() => document.documentElement.scrollWidth),
        n,
      );
      if (process.env.FIELD_SCREEN && [390, 1010].includes(n))
        await p.screenshot({ path: process.env.FIELD_SCREEN + n + ".png" });
    }

    const grid = () => p.locator("#grid .row span").allInnerTexts();
    assert.deepEqual(await grid(), [
      "1/10",
      "0",
      "10",
      "1/10",
      "0",
      "10",
      "10/10",
      "0",
      "10",
      "10/10",
      "0",
      "10",
      "10/10",
      "0",
      "55",
      "10/10",
      "0",
      "10",
    ]);
    for (const run of [0, 1]) {
      await id("run").selectOption(String(run));
      for (const [mode, total, wrong] of [
        ["rank", "10/10", "0"],
        ["clock", "1/3", "0"],
        ["exclude", "—", "0"],
        ["errors", "0/2", "1"],
        ["first", "3/3", "0"],
      ]) {
        await p.locator('[data-case="' + mode + '"]').click();
        const values = await grid();
        assert.equal(values[6], total);
        assert.equal(values[7], wrong);
      }
      await p.locator("section summary").first().click();
      await id("strict").check();
      assert.equal((await grid())[0], run ? "3/3" : "2/3");
      await id("strict").uncheck();
      await p.locator("section summary").first().click();
    }
    await id("budget").selectOption("10");
    await id("pattern").selectOption("stale");
    assert.match(await id("spare").innerText(), /955/);
    await id("size").selectOption("2");
    assert.equal(await id("budget").inputValue(), "2");
    const count = await p.evaluate(() => {
      let rows = 0;
      for (const [n, b, type, trial] of lab.trials) {
        id("size").value = n;
        choices();
        id("pattern").value = type;
        id("budget").value = b;
        replay();
        for (const k of Object.keys(trial)) {
          const text = Array.from(
            id(k).querySelectorAll("b,small"),
            (e) => e.textContent,
          );
          if (
            text[0] !==
              (type === "resume"
                ? trial[k].cards + "건 생성"
                : trial[k].cards + " / " + n) ||
            Number(text[1].replace(/\D/g, "")) !== trial[k].calls
          )
            throw Error("Mismatched budget");
        }
        rows++;
      }
      return rows;
    });
    assert.equal(count, 80);
    const zipName = "OfferWatch-Field.zip",
      kit = fs.existsSync(path.join(root, zipName))
        ? path.join(root, zipName)
        : path.join(root, "artifacts", zipName);
    await p.locator("#kit summary").click();
    for (const [k, name] of [
      ["guide", "START.ko.md"],
      ["zip", zipName],
      ...["html", "html_id", "jsonld", "jsonld_id"].map((k) => [
        "save-" + k,
        k + (k.startsWith("html") ? ".html" : ".json"),
      ]),
    ]) {
      const [file] = await Promise.all([
        p.waitForEvent("download"),
        id(k).click(),
      ]);
      assert.equal(file.suggestedFilename(), name);
      const expected = k.startsWith("save-")
        ? require("node:child_process").execFileSync("python3", [
            "-I",
            "-B",
            "-c",
            "import sys,zipfile; sys.stdout.buffer.write(zipfile.ZipFile(sys.argv[1]).read('samples/'+sys.argv[2]))",
            kit,
            name,
          ])
        : fs.readFileSync(
            k === "guide" ? path.join(root, "pilot/catch-field.ko.md") : kit,
          );
      assert.deepEqual(fs.readFileSync(await file.path()), expected);
    }
    assert.deepEqual(errors, []);
    console.log(
      "11 widths, two runs, 80 budget comparisons, six offline downloads",
    );
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
