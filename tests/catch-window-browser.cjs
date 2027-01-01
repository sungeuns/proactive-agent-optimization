"use strict";
const { chromium } = require("playwright"),
  assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path");
const root = path.resolve(__dirname, "..");
const uri = require("node:url").pathToFileURL(
  path.join(root, "docs/catch-window.ko.html"),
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
      if (process.env.WINDOW_SCREEN && [390, 1010].includes(n))
        await p.screenshot({ path: process.env.WINDOW_SCREEN + n + ".png" });
    }

    const artifact = "OfferWatch-CheckPlan.zip";
    const kit = fs.existsSync(path.join(root, artifact))
      ? path.join(root, artifact)
      : path.join(root, "artifacts", artifact);

    const cp = require("node:child_process");
    const download = async (k, name) => {
      const [file] = await Promise.all([
        p.waitForEvent("download"),
        id(k).click(),
      ]);
      assert.equal(file.suggestedFilename(), name);
      return fs.readFileSync(await file.path());
    };
    await p.setViewportSize({ width: 390, height: 1080 });
    await id("fare").evaluate((node) => node.scrollIntoView());
    if (process.env.WINDOW_SCREEN)
      await p.screenshot({ path: process.env.WINDOW_SCREEN + "fare.png" });
    assert.equal(await p.locator('a[href="#fare"]').count(), 1);
    assert.match(await id("fare").innerText(), /가상 실습/);
    assert.equal(await id("fare-threshold").inputValue(), "93000");
    assert.match(await id("fare-example").innerText(), /93,000원.*97,000원/);
    await p.setViewportSize({ width: 320, height: 1080 });
    for (const [size, levels] of [
      [
        6,
        [
          [96000, 0],
          [95000, 1],
          [94000, 2],
          [93000, 3],
          [92000, 4],
          [91000, 5],
          [90000, 6],
        ],
      ],
      [
        100,
        [
          [96000, 0],
          [95000, 1],
          [94100, 10],
          [85100, 100],
        ],
      ],
    ]) {
      await id("fare-size").selectOption(String(size));
      assert.equal(
        await p.locator("#fare-threshold option").count(),
        levels.length,
      );
      for (const [threshold, changed] of levels) {
        await id("fare-threshold").selectOption(String(threshold));
        assert.equal(
          await id("fare-summary").innerText(),
          "영수증 " +
            size +
            "장 중 " +
            changed +
            "장 재확인 · 처음 포함 " +
            (size + changed) +
            "회",
        );
        assert.deepEqual(
          await p.locator("#fare-table tbody td").allTextContents(),
          [
            "0회",
            size + "회",
            changed + "건",
            changed + "회",
            size + changed + "회",
            "0건",
            size + "회",
            2 * size + "회",
            "0건",
          ],
        );
        assert.equal(await p.locator("#fare-map .changed").count(), changed);
        const labels = await p
          .locator("#fare-map > div")
          .evaluateAll((els) => els.map((e) => e.title));
        const krw = (v) => v.toLocaleString("ko-KR") + "원";
        assert.equal(labels.length, size);
        labels.forEach((label, i) => {
          const price = 95000 - i * (size === 6 ? 1000 : 100);
          const total = price + (i < changed ? 0 : 4000);
          assert.equal(
            label,
            krw(price) + " 상품 · " + krw(price + 4000) + " → " + krw(total),
          );
        });
        assert.equal(
          await p.evaluate(() => document.documentElement.scrollWidth),
          320,
        );
      }
    }
    await id("fare-size").selectOption("6");
    assert.equal(await id("fare-threshold").inputValue(), "93000");
    assert.equal(await p.locator('a[href="#echo"]').count(), 1);
    assert.equal(await id("echo-blind").getAttribute("aria-pressed"), "true");
    assert.match(await id("echo").innerText(), /NGINX/);
    for (const [mode, counts, note] of [
      ["blind", [6, 6, 0], /200이어도/],
      ["hold", [0, 0, 12], /전부 보류/],
      ["recover", [12, 0, 0], /한 번 더/],
      ["origin", [12, 0, 0], /바로 읽고/],
    ]) {
      await id("echo-" + mode).click();
      assert.equal(
        await p.locator('#echo-modes [aria-pressed="true"]').getAttribute("id"),
        "echo-" + mode,
      );
      assert.deepEqual(
        await p.locator("#echo-results .meter-row strong").allTextContents(),
        counts.map((n) => n + "/12건"),
      );
      assert.deepEqual(
        await p
          .locator("#echo-results .meter-track div")
          .evaluateAll((bars) =>
            bars.map((bar) => [bar.style.width, bar.hidden]),
          ),
        counts.map((n) => [(100 * n) / 12 + "%", n === 0]),
      );
      assert.match(await id("echo-results").innerText(), note);
      assert.equal(
        await p.evaluate(() => document.documentElement.scrollWidth),
        320,
      );
    }
    await p.setViewportSize({ width: 390, height: 1080 });
    await id("echo-blind").click();
    await id("echo").evaluate((node) => node.scrollIntoView());
    if (process.env.WINDOW_SCREEN)
      await p.screenshot({ path: process.env.WINDOW_SCREEN + "echo.png" });
    const opening = id("echo-openings");
    const comparison = id("echo-opening-result");
    assert.equal(await opening.locator("button").count(), 2);
    assert.match(await opening.innerText(), /같은 최신 목록/);
    const previousResult = await id("echo-results").innerText();
    for (const [before, extra, ratio] of [
      [1, 9, 10],
      [8, 2, 1.25],
    ]) {
      for (const width of [320, 390]) {
        await p.setViewportSize({ width, height: 1080 });
        await id("echo-start-" + before).click();
        assert.equal(
          await opening
            .locator('button[aria-pressed="true"]')
            .getAttribute("id"),
          "echo-start-" + before,
        );
        assert.equal(await id("echo-results").innerText(), previousResult);
        assert.equal(
          await comparison.locator(":scope > strong").innerText(),
          `정확한 첫 표시 ${before}건 → 10건`,
        );
        assert.deepEqual(
          await comparison.locator(".meter-row strong").allTextContents(),
          [before + "/10건", "10/10건"],
        );
        assert.deepEqual(
          await comparison
            .locator(".meter-track div")
            .evaluateAll((bars) => bars.map((bar) => bar.style.width)),
          [before * 10 + "%", "100%"],
        );
        const explanation = await comparison.locator(".caption").innerText();
        assert.ok(explanation.includes("장바구니를 " + extra + "회 더"));
        assert.ok(explanation.includes("새 할인 " + extra + "개"));
        assert.ok(explanation.includes(ratio + "배"));
        assert.equal(
          await p.evaluate(() => document.documentElement.scrollWidth),
          width,
        );
      }
      if (process.env.WINDOW_SCREEN) {
        await opening.evaluate((node) =>
          node.scrollIntoView({ block: "center" }),
        );
        const area = await opening.boundingBox();
        const suffix = before === 1 ? "" : "-8";
        await p.screenshot({
          path: process.env.WINDOW_SCREEN + "echo-openings" + suffix + ".png",
          clip: {
            x: 0,
            y: Math.floor(area.y) - 8,
            width: 390,
            height: Math.ceil(area.height) + 24,
          },
        });
      }
    }
    await id("echo-recover").click();
    assert.equal(await id("echo-start-8").getAttribute("aria-pressed"), "true");
    await id("echo-start-1").click();
    await id("echo-blind").click();
    assert.equal(await p.locator('a[href="#seen"]').count(), 1);
    assert.equal(await p.locator("#echo + #seen").count(), 1);
    assert.equal(await p.locator("#seen-catalog .products button").count(), 20);
    assert.match(await id("seen-summary").innerText(), /마감순의 10배/);
    assert.match(
      await id("seen-summary").innerText(),
      /11건 → 20건으로 1\.82배/,
    );
    const seenRows = () =>
      id("seen-table")
        .locator("tbody tr")
        .evaluateAll((rows) =>
          rows.map((row) =>
            Array.from(row.querySelectorAll("td"), (cell) => cell.textContent),
          ),
        );
    const displayRow = (checks, repeats, fresh, total) =>
      [checks, repeats, fresh, total].map(String);
    for (const [early, late] of [
      [9, 1],
      [1, 9],
      [5, 5],
    ]) {
      for (const width of [320, 390, 780]) {
        await p.setViewportSize({ width, height: 1080 });
        const preset = id(`seen-preset-${early}-${late}`);
        await preset.click();
        assert.equal(await preset.getAttribute("aria-pressed"), "true");
        assert.equal(
          await p.locator('#seen-catalog [data-state="shown"]').count(),
          10,
        );
        assert.deepEqual(await seenRows(), [
          displayRow(10, early, late, 10 + late),
          displayRow(10, late, early, 10 + early),
          displayRow(10, 0, 10, 20),
          displayRow(10, 0, 10, 20),
        ]);
        assert.equal(
          await p.evaluate(() => document.documentElement.scrollWidth),
          width,
        );
        if (process.env.WINDOW_SCREEN && width === 390 && early === 9) {
          await id("seen").evaluate((node) => node.scrollIntoView());
          await p.screenshot({ path: process.env.WINDOW_SCREEN + "seen.png" });
        }
      }
    }
    await p.setViewportSize({ width: 320, height: 1080 });
    await id("seen-retry").uncheck();
    assert.deepEqual(await seenRows(), Array(4).fill(displayRow(0, 0, 0, 10)));
    await id("seen-preset-9-1").click();
    assert.equal(await id("seen-retry").isChecked(), false);
    await id("seen-retry").check();
    const product = id("seen-product-1");
    await product.click();
    assert.equal(await product.getAttribute("data-state"), "missed");
    assert.equal(
      await p.locator('#seen-presets [aria-pressed="true"]').count(),
      0,
    );
    assert.deepEqual((await seenRows())[2], displayRow(10, 0, 10, 19));
    await product.click();
    assert.equal(await product.getAttribute("data-state"), "unknown");
    assert.match(await id("seen-summary").innerText(), /미확인 1건은 보류/);
    assert.deepEqual((await seenRows())[2], displayRow(10, 0, 10, "19–20"));
    await product.press("Enter");
    assert.equal(await product.getAttribute("data-state"), "shown");
    assert.equal(
      await id("seen-preset-9-1").getAttribute("aria-pressed"),
      "true",
    );
    await id("seen-preset-unknown").click();
    assert.deepEqual(
      await seenRows(),
      Array(4).fill(displayRow(0, 0, 0, "0–20")),
    );
    await product.click();
    assert.deepEqual((await seenRows())[2], displayRow(0, 0, 0, "1–20"));
    await product.click();
    assert.deepEqual(
      await seenRows(),
      Array(4).fill(displayRow(1, 0, 1, "1–20")),
    );
    await id("seen-retry").uncheck();
    assert.deepEqual(
      await seenRows(),
      Array(4).fill(displayRow(0, 0, 0, "0–19")),
    );
    assert.equal(
      await p.evaluate(() => document.documentElement.scrollWidth),
      320,
    );
    await id("seen-retry").check();
    await id("seen-preset-9-1").click();
    assert.equal(await p.locator('a[href="#renew"]').count(), 1);
    assert.equal(await p.locator("#seen + #renew").count(), 1);
    const renewRows = (name) =>
      id("renew-" + name)
        .locator("tbody tr")
        .evaluateAll((rows) =>
          rows.map((row) =>
            Array.from(row.querySelectorAll("td"), (cell) => cell.textContent),
          ),
        );
    assert.deepEqual(await renewRows("price"), [
      ["정상", "정상", "할인", "3초 전"],
      ["정상", "정상", "할인", "18초 전"],
      ["할인", "할인", "할인", "3초 전"],
      ["할인", "정상", "할인", "18초 전"],
    ]);
    for (const width of [320, 390, 780]) {
      await p.setViewportSize({ width, height: 1080 });
      for (const [name, valid, missing, prior] of [
        ["full", 6, 0, 4],
        ["missed", 4, 4, 4],
        ["late", 0, 0, 0],
      ]) {
        const button = id("renew-" + name);
        await button.click();
        assert.equal(await button.getAttribute("aria-pressed"), "true");
        assert.equal(
          await p.locator('#renew .switch [aria-pressed="true"]').count(),
          1,
        );
        assert.match(
          await id("renew-time").innerText(),
          name === "late" ? /^6초 전 등록/ : /^12초 전 등록/,
        );
        assert.equal(
          await p.locator('#renew-price [data-state="missing"]').count(),
          missing,
        );
        assert.equal(
          await p.locator('#renew-price [data-state="earlier"]').count(),
          name === "late" ? 8 : 0,
        );
        assert.deepEqual(await renewRows("scores"), [
          ["6", "2", "0"],
          [String(prior), "0", String(6 - prior)],
          ["2", "2", "4"],
          [String(valid), "0", String(6 - valid)],
        ]);
        assert.ok(
          (await id("renew-status").innerText()).includes(
            `6개 중 ${valid}개 확인`,
          ),
        );
        assert.equal(
          await p.evaluate(() => document.documentElement.scrollWidth),
          width,
        );
        if (process.env.WINDOW_SCREEN && width === 390 && name === "full") {
          await id("renew").evaluate((node) => node.scrollIntoView());
          await p.screenshot({ path: process.env.WINDOW_SCREEN + "renew.png" });
        }
      }
    }
    await id("renew-full").click();
    for (const [pair, totals] of [
      [101, "99,000원, 98,900원"],
      [103, "98,800원, 98,700원"],
      [105, "98,600원, 98,500원"],
      [107, "98,400원, 98,300원"],
    ]) {
      const button = id("renew-pair-" + pair);
      await button.press("Enter");
      assert.equal(await button.getAttribute("aria-pressed"), "true");
      assert.ok((await id("renew-detail").innerText()).includes(totals));
    }
    const openImport = p.locator("#renew-import > summary");
    await openImport.press("Enter");
    const countImport = () =>
      Promise.all(
        ["current", "missed", "evidence", "held"].map(async (key) =>
          Number(await id("renew-count-" + key).innerText()),
        ),
      );
    await id("renew-sample").click();
    assert.deepEqual(await countImport(), [4, 2, 3, 1]);
    for (const width of [320, 390, 780, 1280]) {
      await p.setViewportSize({ width, height: 1040 });
      assert.equal(
        await p.evaluate(() => document.documentElement.scrollWidth),
        width,
      );
      if (process.env.WINDOW_SCREEN && width === 390) {
        await id("renew-import").evaluate((node) => node.scrollIntoView());
        await p.screenshot({ path: process.env.WINDOW_SCREEN + "import.png" });
      }
    }
    const header = "sku,from_ms,to_ms,regular,unit\n";
    let fixture = header;
    const answer = [];
    for (let n = 0; n < 81; n++) {
      const states = Array.from(
        { length: 4 },
        (_, i) => Math.floor(n / 3 ** i) % 3,
      );
      const sku = "trial-" + n;
      const history = states.map((s, i) => {
        const at = 2000 + 2000 * i;
        const [regular, unit] = [
          [120000, 120000],
          [120000, 99000],
          [90000, 90000],
        ][s];
        fixture += [sku, at, at + 100, regular, unit].join(",") + "\n";
        return { regular, unit };
      });
      const final = history.at(-1);
      const saved = history.filter((r) => r.regular === r.unit).at(-1);
      const verdict =
        final.unit === final.regular
          ? "현재 정상가"
          : !saved || saved.unit <= final.unit
            ? "보류"
            : states[0] === 1
              ? "재할인"
              : "할인 전환";
      answer.push([sku, verdict]);
    }
    await id("renew-register").fill("1000");
    await id("renew-file").setInputFiles({
      name: "price.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(fixture),
    });
    await p.waitForFunction(() =>
      document.querySelector("#renew-csv").value.includes("trial-80"),
    );
    await id("renew-run").click();
    const verdicts = () =>
      p
        .locator("#renew-output tbody tr")
        .evaluateAll((rs) =>
          rs.map((row) => [row.cells[0].textContent, row.cells[3].textContent]),
        );
    assert.deepEqual(await verdicts(), answer);
    const manual = async (csv) => {
      await id("renew-csv").fill(header + csv);
      await id("renew-run").press("Enter");
    };
    await manual("J,1000,1001,99000,99000\nJ,2000,2000,99000,95000");
    assert.deepEqual(await verdicts(), [["J", "보류"]]);
    await manual("J,1001,1002,99000,99000\nJ,2000,2000,99000,95000");
    assert.deepEqual(await verdicts(), [["J", "할인 전환"]]);
    for (const bad of [
      "X,1100,2101,1000,900",
      "X,1100,1102,1000,1001",
      "X,1100,1200,999,999\nX,1199,1200,999,500",
      "X,1100,1200,99.9,98",
      "<b>,1100,1200,99000,98000",
      Array.from(
        { length: 101 },
        (_, i) => "id" + i + ",1100,1102,999,500",
      ).join("\n"),
    ]) {
      await manual(bad);
      assert.ok((await id("renew-error").textContent()).length);
      assert.equal((await verdicts()).length, 0);
    }
    await id("renew-reset").click();
    assert.equal(await id("renew-csv").inputValue(), "");
    assert.equal(await id("renew-file").inputValue(), "");
    assert.equal((await verdicts()).length, 0);
    await openImport.click();
    await p.setViewportSize({ width: 390, height: 1080 });
    await id("notice").evaluate((node) => node.scrollIntoView());
    if (process.env.WINDOW_SCREEN)
      await p.screenshot({ path: process.env.WINDOW_SCREEN + "notice.png" });
    assert.match(await id("notice-title").innerText(), /34\.35/);
    assert.match(await id("notice-advice").innerText(), /677 B/);
    for (const size of [1, 5, 10, 25, 50, 100]) {
      await id("notice-n" + size).click();
      for (const k of ["bytes", "cpu_us", "host_us", "gzip"]) {
        await id("notice-metric").selectOption(k);
        assert.equal(
          await id("notice-n" + size).getAttribute("aria-pressed"),
          "true",
        );
        assert.equal(await p.locator("#notice-bars .meter-row").count(), 3);
        if (k === "host_us" && size === 1)
          assert.match(await id("notice-title").innerText(), /개별 조회가/);
        if (k === "host_us" && size === 100)
          assert.match(await id("notice-title").innerText(), /14\.15/);
      }
    }
    await p.locator("#notice summary").click();
    const noticeKit = await download("notice-kit", "CheckEnd.pyz");
    assert.deepEqual(await download("echo-kit", "CheckEnd.pyz"), noticeKit);
    assert.deepEqual(
      await download("echo-guide", "ECHO.ko.md"),
      fs.readFileSync(path.join(root, "pilot/catch-echo.ko.md")),
    );
    await p.locator("#fare summary").click();
    assert.match(await id("fare").innerText(), /12건 중 6건.*12건/);
    assert.match(
      await id("fare").innerText(),
      /700회에서 42회.*4,410회에서 2,372회/,
    );
    assert.deepEqual(await download("fare-kit", "CheckEnd.pyz"), noticeKit);
    assert.deepEqual(
      await download("fare-guide", "FARE.ko.md"),
      fs.readFileSync(path.join(root, "pilot/catch-fare.ko.md")),
    );
    assert.deepEqual(
      await download("notice-guide", "NOTICE.ko.md"),
      fs.readFileSync(path.join(root, "pilot/catch-notice.ko.md")),
    );
    assert.match(await id("notice-checks").innerText(), /2회에서 매번 3개/);
    await id("pool").evaluate((node) => node.scrollIntoView());
    if (process.env.WINDOW_SCREEN)
      await p.screenshot({ path: process.env.WINDOW_SCREEN + "pool.png" });
    for (const [kind, sizes, rows] of [
      ["scale", [1, 10, 100], 4],
      ["waves", [1, 10, 100], 6],
      ["rounds", [10, 11, 21, 99, 100], 2],
    ]) {
      await id("pool-test").selectOption(kind);
      assert.equal(
        await p.locator("#pool-size button:visible").count(),
        sizes.length,
      );
      for (const n of sizes) {
        await id("pool-n" + n).click();
        assert.equal(await p.locator("#pool-body tr").count(), rows);
        assert.equal(await p.locator("#pool-body tr.selected").count(), 1);
        assert.ok((await id("pool-note").innerText()).includes(n + "/" + n));
        assert.ok(!(await id("pool-summary").innerText()).includes("NaN"));
        if (n === 100 && kind === "waves")
          assert.match(await id("pool-summary").innerText(), /13회 → 10회/);
        if (n === 11)
          assert.match(await id("pool-summary").innerText(), /0\.45–0\.47초/);
      }
    }
    await p.locator("#pool summary").click();
    assert.deepEqual(await download("pool-kit", "CheckEnd.pyz"), noticeKit);
    assert.deepEqual(
      await download("pool-guide", "POOL.ko.md"),
      fs.readFileSync(path.join(root, "pilot/catch-pool.ko.md")),
    );
    await id("closing").evaluate((node) => node.scrollIntoView());
    if (process.env.WINDOW_SCREEN)
      await p.screenshot({ path: process.env.WINDOW_SCREEN + "closing.png" });
    for (const [key, correct, wrong] of [
      ["before", 1, 3],
      ["jsonld", 3, 0],
      ["visible", 3, 0],
      ["price", 1, 1],
    ]) {
      await id("end-" + key).click();
      assert.equal(await id("end-" + key).getAttribute("aria-pressed"), "true");
      assert.equal(await p.locator("#end-list .caught").count(), correct);
      assert.equal(await p.locator("#end-list .error").count(), wrong);
      assert.equal(
        await id("end-score").innerText(),
        "정확한 표시 " +
          correct +
          "/3 · 오표시 " +
          wrong +
          " · 누락 " +
          (3 - correct),
      );
    }
    await p.locator("#end-info summary").click();
    assert.deepEqual(await download("end-kit", "CheckEnd.pyz"), noticeKit);
    assert.deepEqual(
      noticeKit,
      cp.execFileSync("python3", [
        "-I",
        "-B",
        "-c",
        "import sys,zipfile;sys.stdout.buffer.write(zipfile.ZipFile(sys.argv[1]).read('CheckEnd.pyz'))",
        kit,
      ]),
    );
    assert.deepEqual(
      await download("end-guide", "END.ko.md"),
      fs.readFileSync(path.join(root, "pilot/catch-batch.ko.md")),
    );
    await p.setViewportSize({ width: 320, height: 1080 });
    assert.equal(
      await p.evaluate(() => document.documentElement.scrollWidth),
      320,
    );
    await p.setViewportSize({ width: 390, height: 1080 });
    await id("partial").evaluate((node) => node.scrollIntoView());
    if (process.env.WINDOW_SCREEN)
      await p.screenshot({ path: process.env.WINDOW_SCREEN + "partial.png" });
    const baseline = JSON.parse(await download("save-gap", "discover.json"));
    assert.deepEqual(
      baseline,
      JSON.parse(
        cp.execFileSync("python3", [
          "-I",
          "-B",
          "-c",
          "import sys,zipfile;print(zipfile.ZipFile(sys.argv[1]).read('discover.json').decode())",
          kit,
        ]),
      ),
    );
    const scenarios = await p.evaluate(() => {
      const buttons = Array.from(
        document.querySelectorAll("#disclosures button"),
      );
      const result = [];
      for (let bits = 0; bits < 64; bits++) {
        buttons.forEach((b, i) => {
          if (
            (b.getAttribute("aria-pressed") === "true") !==
            Boolean(bits & (1 << i))
          )
            b.click();
        });
        for (const priority of ["spread", "opening"])
          for (const max_gap of [2, 3, 8]) {
            document.getElementById("priority").value = priority;
            const input = document.getElementById("maxgap");
            input.value = max_gap;
            input.dispatchEvent(new Event("change"));
            const visits = Array.from(
              document.querySelectorAll("#visits .stop"),
              (s) => Number(s.textContent) - 1,
            );
            const hits = buttons.filter(
              (b) => !b.classList.contains("lost"),
            ).length;
            result.push({ bits, priority, max_gap, visits, hits });
          }
      }
      return result;
    });
    assert.equal(scenarios.length, 384);
    cp.execFileSync(
      "python3",
      [
        "-B",
        "-c",
        `
import json,sys
from tools import offerwatch_catch_gap_priority as planner
from optional.catch_gap import WINDOWS
base,cases=json.load(sys.stdin)
p=base["policy"]
t=p["slots_ms"]
for r in cases:
    rows=[dict(sku=p["skus"][i],start_ms=t[l]-2000,end_ms=t[h]+6000) for i,(l,h) in enumerate(WINDOWS) if r["bits"]&(1<<i)]
    plan=planner.prepare(base|dict(rows=rows,priority=r['priority'],max_gap=r['max_gap']),preview=True)
    assert [t[i] for i in r["visits"]]==plan["times_ms"], r
    assert sum(any(l<=j<=h for j in r["visits"]) for l,h in WINDOWS)==r["hits"], r
`,
      ],
      { cwd: root, input: JSON.stringify([baseline, scenarios]) },
    );
    await p.locator("#disclosures button").first().click();
    const partial = await download("save-gap", "discover.json");
    const doc = JSON.parse(partial);
    assert.equal(doc.policy.consent, false);
    assert.equal(doc.allow_catalog, false);
    assert.equal(doc.rows.length, 5);
    assert.equal(doc.priority, "opening");
    const scheduled = JSON.parse(
      cp.execFileSync("python3", ["-I", "-B", kit, "discover", "preview"], {
        input: partial,
      }),
    );
    assert.deepEqual(
      await p.locator("#visits .stop").allTextContents(),
      scheduled.times_ms.map((t) => String(1 + doc.policy.slots_ms.indexOf(t))),
    );
    await id("counter-gap").click();
    assert.match(await id("selection").innerText(), /3개 확인/);
    assert.match(await id("gap-baseline").innerText(), /2·5번째에 6개/);
    assert.match(await id("gap-sweep").innerText(), /20가지 조합 중 19가지/);
    await id("default-gap").click();
    assert.deepEqual(await p.locator("#visits .stop").allTextContents(), [
      "2",
      "5",
    ]);
    await p.locator("#gap-proof summary").click();
    assert.deepEqual(
      await p.locator("#observed-gap tr td:last-child").allTextContents(),
      ["2/3", "0/3", "3/3", "3/3"],
    );
    await p.setViewportSize({ width: 320, height: 1000 });
    assert.equal(
      await p.evaluate(() => document.documentElement.scrollWidth),
      320,
    );
    for (const [mode, n] of [
      ["regular", 4],
      ["biggest", 5],
      ["best", 6],
    ]) {
      await id(mode).click();
      assert.equal(await p.locator(".cell.hit").count(), n);
      assert.equal(await id(mode).getAttribute("aria-pressed"), "true");
    }
    await p.locator("#board button").first().click();
    assert.equal(
      await p.locator("#board button[aria-pressed=true]").count(),
      2,
    );
    await p.locator("#proof summary").click();
    assert.deepEqual(
      await p.locator("#actual tr td:last-child").allTextContents(),
      ["4/6", "5/6", "6/6", "6/6"],
    );
    for (const [s, t] of [
      ["late", "11,973"],
      ["stable", "13,378"],
      ["wide", "7,390"],
      ["shift", "9,707"],
    ]) {
      await id("scenario").selectOption(s);
      assert((await id("results").innerText()).includes(t));
    }
    assert.deepEqual(await download("kit", artifact), fs.readFileSync(kit));
    assert.deepEqual(
      await download("guide", "START.ko.md"),
      fs.readFileSync(path.join(root, "pilot/catch-window.ko.md")),
    );
    const sample = await download("get-sample", "windows.json");
    const input = (raw) =>
      id("local").setInputFiles({
        name: "sample.json",
        buffer: Buffer.from(raw),
        mimeType: "application/json",
      });
    for (const text of [
      "unexpected",
      "[]",
      '[{"sku":"A","start_ms":5,"end_ms":5}]',
      String(sample).replace('"sku":', '"sku":"bad","sku":'),
      String(sample).replace("WX-1", "<img>"),
      "a".repeat(131073),
    ]) {
      await input(text);
      await id("review").waitFor({ state: "hidden" });
      await p.waitForFunction(
        () => document.getElementById("err").textContent.length > 0,
      );
      assert(!(await id("save").isVisible()));
    }
    await input(sample);
    await id("review").waitFor();
    for (const k of ["1", "2", "5"]) {
      await id("limit").selectOption(k);
      const out = await download("save", "review.json");
      const doc = JSON.parse(out);
      assert.equal(doc.policy.consent, false);
      const plan = JSON.parse(
        cp.execFileSync("python3", ["-I", "-B", kit, "preview"], {
          input: out,
        }),
      );
      assert.equal(plan.covered, k === "1" ? 4 : 6);
      assert.equal(await p.locator("#times li").count(), plan.schedule.length);
    }
    await id("sample").click();
    await id("spacing").selectOption("3600000");
    assert.match(await id("answer").innerText(), /1개 확인/);
    const compare = await p.evaluate(() => {
      const picked = [];
      for (let n = 1; n <= 9; n++)
        for (let j = 1; j <= Math.min(5, n); j++)
          for (let q = 1; q <= 12; q++) {
            const masks = Array(n).fill(0n);
            for (let t = 0; t < q; t++) {
              const l = (t * 3 + q) % n,
                r = l + ((q * t + n) % (n - l));
              for (let i = l; i <= r; i++) masks[i] |= 1n << BigInt(t);
            }
            const result = solve(masks, j);
            let best = { value: 0, path: [] };
            for (let m = 1; m < 2 ** n; m++) {
              const path = masks.flatMap((_, i) => (m & (1 << i) ? [i] : []));
              if (path.length > j) continue;
              const count =
                path
                  .reduce((a, i) => a | masks[i], 0n)
                  .toString(2)
                  .split("1").length - 1;
              if (
                count > best.value ||
                (count === best.value &&
                  (path.length < best.path.length ||
                    (path.length === best.path.length &&
                      String(path) < String(best.path))))
              )
                best = { value: count, path };
            }
            if (
              result.value !== best.value ||
              String(result.path) !== String(best.path)
            )
              throw Error("planner mismatch");
            picked.push(1);
          }
      return picked.length;
    });
    assert.equal(compare, 420);
    await p.goto("about:blank");
    await p.setViewportSize({ width: 390, height: 820 });
    await p.goto(uri + "#seen");
    await p.waitForFunction(() => {
      const top = document.getElementById("seen").getBoundingClientRect().top;
      return top >= 0 && top < 30;
    });
    assert.match(await id("seen-summary").innerText(), /마감순의 10배/);
    await p.locator('a[href="#renew"]').click();
    await p.waitForFunction(() => {
      const top = document.getElementById("renew").getBoundingClientRect().top;
      return top >= 0 && top < 30;
    });
    assert.match(await id("renew-status").innerText(), /6개 중 6개 확인/);
    assert.deepEqual(errors, []);
    console.log(
      "11 widths, 420 schedule checks, 384 partial calendars, four post-cart checks, 11 shipping thresholds, four cached-list checks, two new-offer cohorts, display history and retries, three renewed discount scenarios, 81 imported histories, six CSV rejections, 24 cost comparisons, 11 shared reads, six invalid inputs, eighteen downloads",
    );
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
