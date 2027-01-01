"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  url = require("node:url");
const root = path.join(__dirname, "..");
const read = (f) => fs.readFileSync(path.join(root, f), "utf8");
const { convert, score } = require("../docs/lantern-rollcall.js");
const { panels, order, modes } = JSON.parse(
  read("docs/lantern-rollcall-data.js")
    .split("\n")[0]
    .split(" = ")[1]
    .slice(0, -1),
);
const sample = read("examples/lantern/rollcall-seller.csv");
test("312 watches and 700 price writes agree with the displayed costs", () => {
  let updates = 0,
    shown = 0;
  for (const [i, panel] of panels.entries()) {
    const c = JSON.parse(
      read("results/measured/lantern-rollcall" + (i ? "-bulk" : "") + ".json"),
    ).cases[0];
    assert.deepEqual(
      c.stages.map((s) => s.branch),
      order,
    );
    for (const k of modes) {
      const rows = c.reads.flatMap((b) =>
        b.users
          .filter((u) => u.db.key.startsWith(k + "-"))
          .map((u) => ({ ...u, t: b.t, sku: u.db.key.split("-")[1] })),
      );
      updates += rows.length;
      const p = panel[k];
      const details = rows.filter((u) => u.t >= 0);
      assert.equal(details.length, p.products);
      assert.equal(p.registered, 26);
      const list = c.stages
        .map((s, j) => s.receipts[k]?.[2]?.bytes ?? c.bulk?.[j][1][k]?.body)
        .filter((n) => n !== undefined);
      assert.equal(
        p.list_body,
        list.reduce((x, y) => x + y, 0),
      );
      assert.equal(score(p, "public"), details.length + list.length);
      assert.equal(
        score(p, "body"),
        details.reduce((n, u) => n + u.wire.bytes, p.list_body),
      );
      assert.equal(
        score(p, "all"),
        details.filter((u) => u.cart).length * 3 + details.length + list.length,
      );
      assert.equal(p.shown, rows.filter((u) => u.screen).length);
      for (const s of order) {
        const checks = details.filter((u) => u.sku === s);
        assert.deepEqual(
          checks.map((u) => u.t),
          p.traces[s]?.checks || [],
        );
        for (const u of checks.filter((u) => u.screen)) {
          const at = c.epoch + u.t * 5000;
          const first = u.screen[1].find((v) => v[1] === s)[2];
          assert.equal(order[u.t], s);
          assert.equal(first - at, p.traces[s].first);
          assert.equal(u.cart[1].total, 100000);
          assert.ok(p.traces[s].cleared < 3000);
          shown++;
        }
      }
    }
  }
  assert.deepEqual([updates, shown], [700, 191]);
});
test("public rows only and identical output across both seller tools", () => {
  const cp = require("node:child_process");
  for (const fmt of ["json", "html"]) {
    const cli = cp.execFileSync(
      "python3",
      ["-I", "-B", "tools/lantern_rollcall_seller.py", "--format", fmt],
      { cwd: root, encoding: "utf8" },
    );
    const res = convert(sample, fmt);
    assert.equal(res.result, cli);
    assert.equal(
      convert("\uFEFF" + sample.replaceAll("\n", "\r\n"), fmt).result,
      cli,
    );
    assert.doesNotMatch(cli, /LOC0[234]/);
    assert.match(res.summary, /공개 2곳/);
  }
  for (const bad of [
    sample.replace("LOC01", "LOC02"),
    sample.replace("LOC01", "<script>"),
    sample.replace(",?,", ",0,"),
    sample.replace("demo", "Demo"),
    sample.replace("1800000000", "1800000001"),
    sample.trim() + "\n\n",
    sample.replaceAll(",1\n", ",0\n"),
    sample.replace("LOC01", "@A"),
  ])
    assert.throws(() => convert(bad, "json"));
});
if (process.env.LANTERN_ROLLCALL_BROWSER === "1")
  test("seller form and two trials work at phone and desktop widths offline", async () => {
    const browser = await require("playwright").chromium.launch();
    try {
      for (const single of [true, false]) {
        const page = await browser.newPage({
          offline: true,
          hasTouch: true,
          serviceWorkers: "block",
          locale: "ko-KR",
        });
        const errors = [],
          requests = [];
        page.on("pageerror", (e) => errors.push(e.message));
        page.on("console", (e) => {
          if (e.type() === "error") errors.push(e.text());
        });
        page.on("request", (r) => requests.push(r.url()));
        const file = url.pathToFileURL(
          path.join(
            root,
            single
              ? "artifacts/OfferWatch-Rollcall.ko.html"
              : "docs/lantern-rollcall.ko.html",
          ),
        ).href;
        await page.goto(file);
        for (const width of [1120, 375, 320]) {
          await page.setViewportSize({ width, height: 970 });
          const fits = async () =>
            assert.ok(
              await page.evaluate(
                () => document.documentElement.scrollWidth <= innerWidth,
              ),
            );
          await page.tap("#compare");
          await page.tap("#bulk");
          await page.selectOption("#metric", "shown");
          await fits();
          if (single && process.env.ROLLCALL_CAPTURE === "1")
            await page.screenshot({
              path: "/tmp/rollcall162-" + width + ".png",
            });
          for (const i of [0, 1]) {
            await page.tap(i ? "#bulk" : "#original");
            for (const metric of [
              "shown",
              "public",
              "all",
              "body",
              "list_body",
            ]) {
              await page.selectOption("#metric", metric);
              const values = await page
                .locator(".bar strong")
                .allTextContents();
              assert.deepEqual(
                values.map((t) =>
                  Number(t.split(" ")[0].replace(/[^0-9]/g, "")),
                ),
                modes.map((k) => score(panels[i][k], metric)),
              );
              await fits();
            }
            for (const s of ["LOC04", "LOC03", "LOC12"]) {
              await page.selectOption("#branch", s);
              await fits();
              assert.match(
                await page.textContent("#detail"),
                s === "LOC04"
                  ? /철회 후/
                  : s === "LOC03"
                    ? /한도 초과/
                    : /마감 전 표시/,
              );
            }
          }
          await page.tap("#prepare");
          await fits();
          await page.selectOption("#format", "html");
          assert.equal(
            await page.textContent("#output"),
            convert(sample, "html").result,
          );
          await page.fill("#csv", "<script>x</script>");
          assert.equal(await page.textContent("#output"), "");
          await page.tap("#reset");
          assert.equal(await page.inputValue("#csv"), sample);
        }
        assert.deepEqual(errors, []);
        assert.deepEqual(
          requests.sort(),
          (single
            ? [file]
            : [
                file,
                file.replace(".ko.html", ".js"),
                file.replace(".ko.html", "-data.js"),
              ]
          ).sort(),
        );
        await page.close();
      }
    } finally {
      await browser.close();
    }
  });
