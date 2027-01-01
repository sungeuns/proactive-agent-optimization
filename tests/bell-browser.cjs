"use strict";
const { chromium } = require("playwright");
const fs = require("node:fs");
const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
(async () => {
  const b = await chromium.launch({ headless: true, args: ["--no-sandbox"] });
  const p = await b.newPage({
    offline: true,
    locale: "ko-KR",
    acceptDownloads: true,
  });
  const noise = [];
  p.on("pageerror", (e) => noise.push(e.message));
  p.on("request", (r) => {
    if (!r.url().startsWith("file:")) noise.push(r.url());
  });
  try {
    await p.goto(
      pathToFileURL(path.resolve(process.argv[2] || "docs/bell.ko.html")).href,
    );
    await p.waitForSelector("#score strong", { timeout: 5000 });
    assert.match(await p.innerText("#score"), /시간 충족 2\/2/);
    assert.match(await p.innerText('[data-id="page7"]'), /0 \/ 2/);
    assert.match(await p.innerText('[data-method="total"]'), /968건/);
    await p.selectOption("#fault", "three_days");
    assert.match(await p.innerText('[data-method="total"]'), /117건/);
    assert.match(await p.innerText("#pay"), /748,195건/);
    assert.match(await p.innerText('[data-recovery="repeat"]'), /865 \/ 996건/);
    for (const level of ["clean", "target", "loss50", "silent12"]) {
      await p.selectOption("#loss", level);
      for (const hours of ["6", "12", "24"]) {
        await p.selectOption("#interval", hours);
        assert.equal(await p.locator("#money .line").count(), 4);
        if (level === "clean")
          assert.match(await p.innerText("#pay"), /순증 없음/);
      }
    }
    const outcome = await p.evaluate(() => {
      let trials = 0,
        offsets = 0,
        hist = 0;
      const must = (b, x) => {
        if (!b) throw Error(x);
      };
      const select = (k, v) => {
        document.getElementById(k).value = v;
        document.getElementById(k).dispatchEvent(new Event("change"));
      };
      for (const [i, key] of ["short", "long", "early", "repeat"].entries()) {
        document.getElementById(key).click();
        const store = records.stores[i];
        for (const scenario of ["basic", "miss", "room", "delay", "all"]) {
          select("scenario", scenario);
          for (const m of [0, 3, 5, 7, 10, 20]) {
            select("margin", String(m));
            const rows = Array.from(document.querySelectorAll(".method"));
            const size = [6, i >= 2 ? 5 : 4, 3, 4, i >= 2 ? 12 : 11][
              ["basic", "miss", "room", "delay", "all"].indexOf(scenario)
            ];
            must(rows.length === size, "size " + scenario);
            for (const row of rows) {
              const r = store.agents[row.dataset.id];
              const scores = r.display.filter(Array.isArray);
              must(
                row.querySelectorAll(".pin").length === scores.length &&
                  row.querySelectorAll(".cart").length === r.carts,
                "points",
              );
              const wins = scores.filter((v) => v[1] >= m * 1000).length;
              must(
                row.querySelector(".method>div:last-child b").innerText ===
                  wins + " / 2",
                "margin",
              );
            }
            trials++;
          }
        }
        for (const option of document.getElementById("cycle").options) {
          select("cycle", option.value);
          for (const duration of ["500", "1000", "2000"]) {
            select("latency", duration);
            must(
              document.querySelectorAll("#shifts>.line").length === 2,
              "shifts",
            );
            offsets++;
          }
        }
      }
      for (const fuel of Object.keys(records.history)) {
        select("fuel", fuel);
        for (const fault of Object.keys(records.history[fuel])) {
          select("fault", fault);
          const r = records.history[fuel][fault];
          for (const [k, [n, carts]] of Object.entries(r.methods)) {
            const el = document.querySelector('[data-method="' + k + '"]');
            must(
              el.innerText.includes(n.toLocaleString("ko-KR") + "건") &&
                el.innerText.includes(carts.toLocaleString("ko-KR")),
              "hist " + k,
            );
          }
          hist++;
        }
      }
      return [trials, offsets, hist];
    });
    assert.deepEqual(outcome, [120, 84, 24]);
    await p.click("#early");
    await p.selectOption("#scenario", "miss");
    await p.selectOption("#margin", "0");
    assert.match(await p.innerText('[data-id="retry60"]'), /1 \/ 2/);
    assert.match(await p.innerText('[data-id="echo"]'), /2 \/ 2/);
    await p.click("#repeat");
    assert.match(await p.innerText('[data-id="retry30"]'), /1 \/ 2/);
    assert.match(await p.innerText('[data-id="echo"]'), /2 \/ 2/);
    const ackChecks = await p.evaluate(() => {
      const select = (k, v) => {
        const el = document.getElementById(k);
        el.value = v;
        el.dispatchEvent(new Event("change"));
      };
      let combos = 0;
      for (const [i, store] of records.receipts.entries()) {
        select("ackTime", String(i));
        const seen = new Set();
        for (const opt of document.getElementById("ackFault").options) {
          select("ackFault", opt.value);
          for (const u of ["messages", "bytes"]) {
            select("ackUnit", u);
            for (const row of document.querySelectorAll("#ackRows .line")) {
              const k = row.dataset.volume,
                r = store[k],
                expected =
                  u === "messages"
                    ? r.sent + r.replies + "건"
                    : r.bytes.toLocaleString("ko-KR") + " B";
              if (
                !row.innerText.includes(expected) ||
                !row.innerText.includes(r.hits + " / 2")
              )
                throw Error(k);
              seen.add(k);
            }
            combos++;
          }
        }
        if (seen.size !== 12) throw Error("arms");
      }
      return combos;
    });
    assert.equal(ackChecks, 20);
    await p.selectOption("#ackFault", "loss");
    await p.selectOption("#ackTime", "0");
    assert.match(await p.innerText("#ackScore"), /1,462 B/);
    assert.match(await p.innerText("#ackScore"), /표시 2 \/ 2/);
    await p.selectOption("#linkPeriod", "30m");
    assert.match(await p.innerText("#linkHint"), /15\.93/);
    assert.match(await p.innerText("#linkHint"), /2\.05/);
    await p.selectOption("#linkPeriod", "6");
    await p.selectOption("#linkFault", "clean");
    assert.match(await p.innerText("#linkRows"), /1,840,242건/);
    assert.match(await p.innerText("#choice"), /508,183건/);
    const cases = await p.evaluate(() => {
      let count = 0;
      const f = document.getElementById("planFault"),
        target = document.getElementById("target");
      for (const opt of f.options) {
        f.value = opt.value;
        f.dispatchEvent(new Event("change"));
        for (const n of target.options) {
          target.value = n.value;
          target.dispatchEvent(new Event("change"));
          const rows = [...document.querySelectorAll("#planRows .line")];
          const data = Object.assign(
            {},
            records.schedules[opt.value],
            records.cost[opt.value],
          );
          const ok = rows.filter(
            (row) =>
              data[row.dataset.volume][1] * 100 >= 996 * parseInt(n.value, 10),
          );
          if (
            rows.length !==
            (opt.value.startsWith("from")
              ? 5
              : opt.value === "duplex"
                ? 11
                : 15)
          )
            throw Error("missing schedule");
          if (rows.some((r) => r.innerText.includes("undefined")))
            throw Error("labels");
          const selected = rows.filter((row) => row.classList.contains("best"));
          if (ok.length === 0) {
            if (
              selected.length ||
              !document.getElementById("choice").innerText.includes("없습니다")
            )
              throw Error("miss");
          } else if (
            selected.length !== 1 ||
            data[selected[0].dataset.volume][0] !==
              Math.min(...ok.map((el) => data[el.dataset.volume][0]))
          )
            throw Error("not cheapest");
          count++;
        }
      }
      return count;
    });
    assert.equal(cases, 72);
    await p.selectOption("#target", "95%");
    await p.selectOption("#planFault", "clean");
    assert.match(await p.innerText("#choice"), /172,514건/);
    await p.locator("#planner summary").click();
    for (const width of [320, 360, 390, 561, 710, 768, 1024, 1440]) {
      await p.setViewportSize({ width, height: 910 });
      await p.selectOption("#scenario", "all");
      assert.deepEqual(
        await p.evaluate(() =>
          Array.from(
            document.querySelectorAll(
              "body,main,section,div,b,small,header,label",
            ),
          )
            .filter(
              (e) => e.clientWidth > 0 && e.scrollWidth > e.clientWidth + 1,
            )
            .slice(0, 3)
            .map((e) => [e.className, e.id, e.clientWidth, e.scrollWidth]),
        ),
        [],
        "overflow at " + width,
      );
    }
    for (const [id, name] of [
      ["agent", "Bell"],
      ["store", "Counter"],
      ["receiptKit", "Ack"],
    ]) {
      const [download] = await Promise.all([
        p.waitForEvent("download"),
        p.click("#" + id),
      ]);
      assert.equal(download.suggestedFilename(), "OfferWatch-" + name + ".zip");
      const base = path.resolve(
        path.dirname(process.argv[2] || "docs/bell.ko.html"),
        "..",
      );
      const file = download.suggestedFilename();
      const bundle = fs.existsSync(path.join(base, file))
        ? path.join(base, file)
        : path.join(base, "artifacts", file);
      assert.deepEqual(
        fs.readFileSync(await download.path()),
        fs.readFileSync(bundle),
      );
      await download.delete();
    }
    assert.deepEqual(noise, []);
    console.log(
      "70 screens, 20 receipt comparisons, 72 plan choices, 120 comparisons, 84 timing changes, 24 historical conditions, 8 widths, offline and three ZIPs verified.",
    );
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
