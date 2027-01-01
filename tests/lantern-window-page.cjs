"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");

const url = pathToFileURL(
  path.resolve(__dirname, "../docs/lantern-window.ko.html"),
).href;
const full = Array.from({ length: 442 }, (_, index) => index + 1);

function actualList(items, wanted, limit) {
  // Build the explicit pages independently of the view's closed-form formulas.
  let reads = 0,
    rows = 0,
    found = false;
  const copy = items.slice();
  do {
    const page = copy.splice(0, 100);
    rows += page.length;
    reads++;
    found = page.includes(wanted);
  } while (!found && copy.length && reads < limit);
  const position = items.indexOf(wanted) + 1;
  return {
    found,
    verdict: found ? "발견" : copy.length ? "조회 한도 도달" : "목록에 없음",
    position: position
      ? position + "번째 · " + Math.ceil(position / 100) + "쪽"
      : "태그에서 제외",
    receipt: "조회 " + reads + "회 · " + rows + "개 읽음",
    selected: position,
    dots: items.length,
    shown: rows,
  };
}

async function check(page, wanted, count, member, limit) {
  const others = full.filter((item) => item !== wanted).slice(0, count - 1);
  const withTag = member ? [...others, wanted].sort((a, b) => a - b) : others;
  const status = await page.evaluate(() => {
    function view(id) {
      const root = document.getElementById(id);
      const dots = [...root.querySelectorAll("circle")].filter(
        (dot) => dot.style.display !== "none",
      );
      return {
        found: root.dataset.hit === "true",
        verdict: root.querySelector(".verdict").textContent,
        position: root.querySelector(".receipt b").textContent,
        receipt: root.querySelector(".receipt span").textContent,
        selected: dots.findIndex((dot) => dot.classList.contains("chosen")) + 1,
        dots: dots.length,
        shown: dots.filter((dot) => dot.closest(".seen")).length,
      };
    }
    return {
      full: view("all"),
      tag: view("tag"),
      headline: document.querySelector("#outcome").textContent,
      overflow: [
        ...document.querySelectorAll(
          "body,main,section,.receipt,figure,.pages,.line,fieldset,details",
        ),
      ]
        .filter((node) => node.scrollWidth > node.clientWidth + 1)
        .map((node) => node.className || node.tagName),
    };
  });
  assert.deepEqual(status.full, actualList(full, wanted, limit));
  assert.deepEqual(status.tag, actualList(withTag, wanted, limit));
  assert.ok(status.headline);
  assert.deepEqual(status.overflow, []);
}

async function main() {
  const browser = await chromium.launch();
  let checks = 0;
  try {
    for (const width of [320, 390, 600, 601, 965, 966, 1366]) {
      const page = await browser.newPage({
        offline: true,
        serviceWorkers: "block",
        viewport: { width, height: 850 },
      });
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => {
        if (r.url() !== url) errors.push(r.url());
      });
      page.setDefaultTimeout(5000);
      await page.goto(url);
      await page.locator("summary").press("Enter");
      await check(page, 221, 99, true, 1);
      await page.locator("#count").selectOption("101");
      await check(page, 221, 101, true, 1);
      await page.locator("input[name=limit]:checked").press("ArrowRight");
      await check(page, 221, 101, true, 2);
      await page.locator("#track").press("End");
      await check(page, 442, 101, true, 2);
      assert.equal(await page.inputValue("#rank"), "442");
      await page.locator("#listed").uncheck();
      await check(page, 442, 101, false, 2);
      await page.locator("#count").selectOption("1");
      await check(page, 442, 1, false, 2);
      await page.locator("#rank").fill("100");
      await page.locator("#rank").press("Tab");
      await check(page, 100, 1, false, 2);
      await page.locator("#rank").fill("443");
      await page.locator("#rank").press("Tab");
      assert.equal(await page.inputValue("#rank"), "100");
      await page.locator("#reset").click();
      await check(page, 221, 99, true, 1);
      checks += 8;
      if (width === 390 || width === 1366) {
        for (const index of [1, 99, 100, 101, 200, 201, 301, 400, 401, 442]) {
          for (const size of [1, 99, 100, 101, 442]) {
            for (const listed of [true, false]) {
              for (const limit of [1, 2, 5]) {
                await page.evaluate(
                  ([pos, n, include, max]) => {
                    document.querySelector("#count").value = n;
                    document.querySelector("#listed").checked = include;
                    document.querySelector(
                      "input[name=limit][value='" + max + "']",
                    ).checked = true;
                    const slider = document.querySelector("#track");
                    slider.value = pos;
                    slider.dispatchEvent(new Event("input", { bubbles: true }));
                  },
                  [index, size, listed, limit],
                );
                await check(page, index, size, listed, limit);
                checks++;
              }
            }
          }
        }
      }
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log(
      "Window page passed " +
        checks +
        " offline Chromium comparisons across seven widths; no external requests.",
    );
  } finally {
    await browser.close();
  }
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
