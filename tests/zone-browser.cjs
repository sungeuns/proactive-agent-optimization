"use strict";
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { pathToFileURL } = require("node:url");
const path = require("node:path");
const data = require("../results/measured/zone.json");
const extra = require("../results/measured/zone-refresh.json");
const dual = require("../results/measured/zone-pair.json");
const uri = pathToFileURL(path.resolve(__dirname, "../docs/zone.ko.html")).href;
const modes = ["prefer", "cheap", "flat", "html", "json", "all"];
// Independent reconstruction from the six planned shipping classes.
function hundredExpected(index) {
  const ids = Array.from({ length: 100 }, (_, i) => i);
  const setups = [
    [37],
    [38],
    ids.filter((i) => i % 20 === 3),
    ids.filter((i) => i % 10 === 3),
    ids,
    [],
  ];
  const active = setups[index],
    prior = setups[index === 0 ? 1 : index - 1];
  const rows = Array.from({ length: 6 }, () => [0, 0, 0, 0]);
  for (const step of [1, -1])
    for (const first of ids) {
      const order = ids.map((i) => (first + 100 + i * step) % 100);
      const best = order.find((i) => active.includes(i));
      const before = order.find((i) => prior.includes(i));
      const checks = [
        [first],
        [0],
        order.slice(0, best === undefined ? 100 : order.indexOf(best) + 1),
        order,
        best === undefined ? [] : [best],
        before === undefined ? [] : [before],
      ];
      checks.forEach((xs, i) => {
        const got = xs.find((n) => active.includes(n));
        rows[i][0] += xs.length;
        rows[i][got === best ? 1 : got === undefined ? 3 : 2]++;
      });
    }
  return rows.map(([checks, ...rest]) => [checks / 200, ...rest]);
}
async function check(browser, width) {
  const p = await browser.newPage({
    offline: true,
    serviceWorkers: "block",
    viewport: { width, height: 930 },
  });
  const errors = [],
    requests = [];
  p.on("pageerror", (e) => errors.push(e.message));
  p.on("request", (req) => requests.push(req.url()));
  p.setDefaultTimeout(4000);
  try {
    await p.goto(uri);
    assert.deepEqual(errors, []);
    const fit = async () =>
      assert(
        await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        "width " + width,
      );
    const snap = async (key) => {
      if (process.argv.includes("--preview") && [390, 1240].includes(width))
        await p.screenshot({
          path: path.resolve(__dirname, "../artifacts/OfferWatch-zone-" + key + width + ".png"),
          fullPage: true,
        });
    };
    await fit();
    await snap("");
    assert.equal(await p.textContent("#top"), "A2 · 101,000원");
    const display = () =>
      p
        .locator("#methods .line")
        .evaluateAll((xs) =>
          xs.map((x) => [
            parseInt(x.children[1].innerText),
            x.children[2].innerText,
            x.children[3].innerText,
          ]),
        );
    assert.deepEqual(
      (await display()).map((r) => r[1]),
      ["—", "A2", "—", "A2", "A2", "A2"],
    );
    if (width === 1240) {
      for (const [i, shop] of data.stores.entries()) {
        await p.selectOption("#shop", String(i));
        for (const [key, c] of Object.entries(shop.cases)) {
          await p.selectOption("#kind", key);
          for (const code of ["63122", "04524"]) {
            await p.selectOption("#area", code);
            const best = ["A4", "A0", "A1", "A3", "A2"].find(
              (s) => Number(c.truth[code].find((r) => r[0] === s)[2]) <= 101000,
            );
            const expected = modes.map((m) => {
              const t = c.screens.find((x) => x.id === m && x.postcode === code);
              const found = t.screen.runs.find((r) => r[3] - r[2] >= 200)?.[0];
              return [
                t.check?.items.length ?? 0,
                found ?? "—",
                found ? (found === best ? "최우선" : "하위") : best ? "놓침" : "보류",
              ];
            });
            assert.deepEqual(await display(), expected);
          }
        }
      }
    }
    await p.selectOption("#area", "63122");
    await p.selectOption("#kind", "high");
    await p.getByRole("button", { name: "A2 최우선으로 이동" }).click();
    assert.equal(await p.textContent("#mode"), "순서 모의 계산");
    assert((await display()).every((x) => x[2] === "최우선"));
    await p.click("#reset");
    assert.equal(await p.textContent("#mode"), "화면 실측");
    await p.click('[data-tab="refresh"]');
    await fit();
    await snap("second-");
    if (width === 1240)
      for (const [i, shop] of extra.stores.entries()) {
        await p.selectOption("#shop", String(i));
        for (const [key, c] of Object.entries(shop.cases)) {
          await p.selectOption("#late", key);
          const rows = await p.locator(".barline span").allTextContents();
          let j = 0;
          for (const when of ["first", "checked"])
            for (const id of ["html", "json"]) {
              const r = c.screens.find((r) => r.when === when && r.id === id).screen.runs[0];
              const actual = rows[j++];
              if (!r) assert.equal(actual, "놓침");
              else assert(actual.startsWith(r[0]) && actual.endsWith(r[3] - r[2] + "ms"));
            }
        }
      }
    await p.click('[data-tab="pair"]');
    await fit();
    await snap("two-");
    await p.click("#twoCard summary");
    await fit();
    if (width === 1240)
      for (const [i, shop] of dual.stores.entries()) {
        await p.selectOption("#shop", String(i));
        for (const [key, c] of Object.entries(shop.cases)) {
          await p.selectOption("#two", key);
          const expected = ["serial", "priceTwo", "areaOne", "areaTwo", "all"].map((id) => {
            const t = c.screens.find((t) => t.id === id);
            return [
              t.checks.length,
              t.checks.flatMap((q) => q.items).length,
              t.screen.runs[0]?.[0] ?? "놓침",
            ];
          });
          assert.deepEqual(
            await p
              .locator("#twoRows .line")
              .evaluateAll((elements) =>
                elements.map((r) => [
                  parseInt(r.children[1].textContent),
                  parseInt(r.children[2].textContent),
                  r.children[3].textContent.split(" ")[0],
                ]),
              ),
            expected,
          );
        }
      }
    await p.click('[data-tab="hundred"]');
    await p.waitForSelector("#metricRows .current");
    assert.equal(p.url(), uri + "#hundred");
    assert.equal(await p.isVisible("#settings"), false);
    assert.match(await p.textContent("#intro"), /700건/);
    await snap("hundred-");
    for (let i = 0; i < 6; i++) {
      await p.selectOption("#scenario", String(i));
      await fit();
      assert.equal(await p.locator("#map .active").count(), [1, 1, 5, 10, 100, 0][i]);
      assert.equal(await p.locator("#map .prior").count(), [1, 1, 1, 5, 10, 100][i]);
      assert.equal(await p.textContent("#goal"), i === 5 ? "정상 보류" : "최우선 선택");
      const observed = await p.locator("#metricRows tr").evaluateAll((rows) =>
        rows.map((r) => {
          const result = r.cells[2];
          return [
            parseFloat(r.cells[1].textContent),
            parseInt(result.textContent),
            ...(result.querySelector("small")?.textContent.match(/\d+/g)?.map(Number) ?? [0, 0]),
          ];
        }),
      );
      assert.deepEqual(observed, hundredExpected(i));
      const active = [1, 1, 5, 10, 100, 0][i],
        prior = [1, 1, 1, 5, 10, 100][i],
        both = [0, 0, 0, 5, 10, 0][i];
      assert.deepEqual(
        await p
          .locator("#singleRows tr")
          .evaluateAll((rows) =>
            rows.map((r) => Array.from(r.querySelectorAll("td"), (x) => parseInt(x.textContent))),
          ),
        [
          [100, active, 0],
          [active, active, 0],
          [prior, both, active - both],
        ],
      );
      assert(
        (await p.textContent("#singleNote")).includes(
          active ? "적격 상품 " + active + "개" : "예산에 맞는 상품이 없어",
        ),
      );
    }
    await p.click('[data-tab="seller"]');
    await p.waitForSelector("#singleWatch", { state: "hidden" });
    await fit();
    await snap("seller-");
    const upload = (id, text) =>
      p.setInputFiles("#" + id, {
        name: "price.json",
        mimeType: "application/json",
        buffer: Buffer.from(text),
      });
    const { initial, live } = data.stores[0].cases.high;
    const wait = (part) => p.locator("#output").filter({ hasText: part }).waitFor();
    await upload("initial", JSON.stringify(initial));
    await wait("모두 선택");
    await upload("live", JSON.stringify(live));
    await wait("선택한 파일");
    assert.equal(await p.locator("#output .result").count(), 6);
    const got = await p.locator("#output .result").nth(1).locator("span").allTextContents();
    assert.deepEqual(got, ["100,000원", "103,000원"]);
    await p.click("#seller summary");
    await fit();
    await upload("live", JSON.stringify(live).replace('"fee":3000', '"fee":3000,"fee":2500'));
    await wait("중단");
    assert.equal(await p.locator("#output .result").count(), 0);
    await upload("live", JSON.stringify(initial));
    await wait("없습니다");
    await upload("live", JSON.stringify(live).replace("63122", "63123"));
    await wait("중단");
    await p.click("#example");
    await wait("예시 · 할인");
    assert.equal(await p.inputValue("#initial"), "");
    assert.equal(await p.inputValue("#live"), "");
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, [uri]);
    if (width === 1240) {
      await p.goto(uri + "#hundred");
      await p.waitForSelector('[data-tab="hundred"][aria-pressed=true]');
      assert(await p.isVisible("#hundredCard"));
      await p.click('[data-tab="trial"]');
      await p.waitForSelector("#trial");
      assert.match(await p.textContent("#intro"), /다섯/);
      assert.deepEqual(errors, []);
    }
    console.log("Zone offline", width, "OK");
  } finally {
    await p.close();
  }
}
(async () => {
  const b = await chromium.launch();
  try {
    for (const w of [320, 390, 768, 1240]) await check(b, w);
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
