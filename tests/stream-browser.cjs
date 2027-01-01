"use strict";
const { chromium } = require("playwright");
const { pathToFileURL } = require("node:url");
const path = require("node:path");
const fs = require("node:fs");
const assert = require("node:assert/strict");
(async () => {
  const browser = await chromium.launch({
    headless: true,
    args: ["--no-sandbox"],
  });
  try {
    const p = await browser.newPage({
      offline: true,
      acceptDownloads: true,
      locale: "ko-KR",
    });
    const noise = [];
    p.on("pageerror", (e) => noise.push(e.message));
    p.on("request", (r) => {
      if (!r.url().startsWith("file:")) noise.push(r.url());
    });
    const here = path.resolve(process.argv[2] || "docs/stream.ko.html");
    await p.goto(pathToFileURL(here).href);
    await p.waitForSelector("#screens .entry", { timeout: 5000 });
    assert.match(await p.innerText('#screens [data-key="native"]'), /2 \/ 4건/);
    assert.match(await p.innerText("#summary"), /12\.01배/);
    assert.match(await p.innerText("#summary"), /487 증가/);
    assert.match(await p.innerText("#work"), /5,000회/);
    assert.match(await p.innerText("#capacity"), /132건/);
    assert.match(
      await p.innerText('#broker [data-key="session"]'),
      /100 \/ 100대/,
    );
    const counts = await p.evaluate(() => {
      const get = (id) => document.getElementById(id),
        set = (id, v) => {
          get(id).value = v;
          get(id).dispatchEvent(new Event(id === "rate" ? "input" : "change"));
        },
        check = (ok, msg) => {
          if (!ok) throw Error(msg);
        },
        fmt = (x) => x.toLocaleString("ko-KR", { maximumFractionDigits: 1 });
      let trials = 0,
        history = 0,
        work = 0;
      for (const [index, store] of records.trial.entries()) {
        set("length", index);
        for (const opt of get("slack").options) {
          set("slack", opt.value);
          for (const [key, item] of Object.entries(store)) {
            const row = get("screens").querySelector(
              '[data-key="' + key + '"]',
            );
            const scores = [item.members.one, item.members.two]
              .flatMap((m) => m.display)
              .filter(Array.isArray);
            const want = scores.filter(
              (w) => w[1] >= Number(opt.value) * 1000,
            ).length;
            check(
              row.querySelectorAll(".hit").length === want &&
                row.querySelectorAll(".late").length === scores.length - want &&
                row.querySelectorAll(".dots i").length === 4,
              key,
            );
            trials++;
          }
        }
      }
      for (const [store, variants] of Object.entries(records.history)) {
        set("store", store);
        for (const [policy, d] of Object.entries(variants)) {
          set("participation", policy);
          for (const price of [0, 1, 50, 91, 92, 100, 150]) {
            set("rate", price);
            const total = d.carts * 3 + (d.personal * price) / 100;
            for (const [key, cost] of [
              ["direct", d.personal + d.carts * 3],
              ["shared", total + d.shared],
              ["public", total + d.known_pack],
            ]) {
              const row = get("routes").querySelector(
                '[data-key="' + key + '"]',
              );
              check(
                row.lastElementChild.firstChild.textContent === fmt(cost),
                key + " " + store + " " + policy + " " + price,
              );
            }
            check(
              !/NaN|Infinity|undefined/.test(get("cost").innerText),
              "non-finite comparison",
            );
            check(
              get("summary").innerText.includes("비교 불가") === !d.shared,
              "empty sample",
            );
            check(
              get("trade").innerText.includes("관측되지 않아") === !d.unique,
              "missing observations",
            );
            history++;
          }
        }
      }
      for (const [i, group] of records.scale.entries()) {
        set("seats", i);
        for (const metric of ["calls", "requests", "decisions"]) {
          set("unit", metric);
          for (const [key, row] of Object.entries(group.arms)) {
            check(
              get("work").querySelector('[data-key="' + key + '"]')
                .lastElementChild.firstChild.textContent ===
                fmt(row[metric]) + "회",
              metric,
            );
          }
          work++;
        }
      }
      let sprint = 0;
      for (const [index, group] of records.sprint.screen.entries()) {
        set("sprintLength", index);
        for (const delay of ["5", ""]) {
          set("sprintLag", delay);
          for (const opt of get("sprintSlack").options) {
            set("sprintSlack", opt.value);
            for (const mode of ["fresh", "reuse"]) {
              const item = group[mode + delay],
                row = get("sprintScreens").querySelector(
                  '[data-key="' + mode + '"]',
                );
              const want = [item.members.one, item.members.two]
                .flatMap((x) => x.display)
                .filter(
                  (x) => Array.isArray(x) && x[1] >= Number(opt.value) * 1000,
                ).length;
              check(
                row.querySelectorAll(".hit").length === want &&
                  row.innerText.includes(item.requests + "건"),
                mode,
              );
              sprint++;
            }
          }
        }
      }
      check(get("sprintHistory").textContent.includes("23,965"), "history");
      check(get("sprintSetup").value === "both", "same approval by default");
      for (const setup of ["both", "extra"]) {
        set("sprintSetup", setup);
        check(
          get("sprintChoice").textContent.includes(
            setup === "both" ? "최초 확인" : "가정한 비교",
          ),
          "initial verification",
        );
        for (let n = 0; n <= 300; n++) {
          get("sprintCount").value = n;
          get("sprintCount").dispatchEvent(new Event("input"));
          const v = Array.from(
            get("sprintCost").querySelectorAll("strong"),
            (x) => x.textContent,
          );
          const fresh = (setup === "both" ? 300 : 0) + 3 * n;
          check(
            v[0] === fmt(fresh) + "건" && v[1] === fmt(300 + n) + "건",
            "sprint costs " + n,
          );
        }
      }

      check(get("sprintRace").innerText.includes("101,500원"), "race");
      check(get("sprintLoad").innerText.includes("144 / 400건"), "load");
      let cutoff = 0;
      for (const [scene, group] of Object.entries(records.cutoff.cases)) {
        set("cutCase", scene);
        for (const cap of ["once", "twice"]) {
          set("cutLimit", cap);
          for (const score of ["useful", "timely", "visible"]) {
            set("cutScore", score);
            for (const mode of ["plain", "time", "cart", "json", "html"]) {
              const r = group[mode + "_" + cap],
                tr = get("cutTable").querySelector('[data-key="' + mode + '"]');
              check(
                tr.querySelectorAll(".hit").length === r[score] &&
                  tr.querySelectorAll("i").length === 2 &&
                  tr.textContent.includes(
                    "개인 요청 " +
                      r.requests +
                      "건 · 중복 " +
                      r.repeated +
                      "건",
                  ) &&
                  tr.textContent.includes(
                    r[score] + " / " + (cap === "once" ? 1 : 2) + "건",
                  ),
                mode + " " + scene,
              );
              for (const [j, cell] of Array.from(
                tr.querySelectorAll("i"),
              ).entries()) {
                const times = r.episodes
                  .filter((e) => !e.unknown && e.sale === j + 1)
                  .map((e) => (score === "visible" ? e.visible_ms : e.left_ms));
                check(
                  cell.textContent ===
                    (times.length
                      ? (Math.max(...times) / 1000).toFixed(2) + "초"
                      : "—"),
                  "duration",
                );
              }
              cutoff++;
            }
          }
        }
      }
      for (const anchor of get("cutAnchor").options) {
        set("cutAnchor", anchor.value);
        for (const [mode, rows] of Object.entries(records.cutoff.closing)) {
          const times = rows.map((x) => x[anchor.value]).sort((a, b) => a - b);
          const tr = get("cutClose").querySelector('[data-key="' + mode + '"]');
          check(
            tr.lastElementChild.firstChild.textContent ===
              (times[2] > 0 ? "+" : "") + fmt(times[2]) + " ms",
            "closing " + mode,
          );
        }
      }
      for (const lag of ["0", "100"]) {
        set("cutLag", lag);
        const group = records.cutoff.parallel[lag],
          select = (key) =>
            group[key].map((x) => x.blank).sort((a, b) => a - b)[2];
        check(
          get("cutLagStats").textContent.includes(
            (select("confirmed") / select("saved")).toFixed(1) + "배",
          ),
          "replication",
        );
        check(
          get("cutLagNote").textContent.includes(
            select("confirmed") - select("saved") + "ms",
          ),
          "median gap",
        );
      }
      check(get("cutEvidence").textContent.includes("7,006"), "evidence");
      check(
        !/NaN|undefined|Infinity|Cart-Token|https?:/.test(
          get("cutoff").textContent,
        ),
        "public results",
      );
      return { trials, history, work, sprint, cutoff };
    });
    assert.deepEqual(counts, {
      trials: 40,
      history: 126,
      work: 21,
      sprint: 48,
      cutoff: 90,
    });
    await p.evaluate(() =>
      document.querySelectorAll("details").forEach((n) => (n.open = true)),
    );
    for (const width of [320, 360, 412, 560, 581, 768, 811, 1024, 1440]) {
      await p.setViewportSize({ width, height: 900 });
      const bad = await p.evaluate(() =>
        Array.from(
          document.querySelectorAll(
            "main,header,footer,div,b,section,nav,label,small,strong,pre",
          ),
        )
          .filter((d) => d.clientWidth > 0 && d.scrollWidth > d.clientWidth + 1)
          .slice(0, 3)
          .map((d) => [d.id, d.className, d.clientWidth, d.scrollWidth]),
      );
      assert.deepEqual(
        bad,
        [],
        "overflow at " + width + " " + JSON.stringify(bad),
      );
    }
    for (const [id, expected] of [
      ["#download", "OfferWatch-Stream.zip"],
      ["#sprintDownload", "OfferWatch-Sprint.zip"],
      ["#cutoffDownload", "OfferWatch-Cutoff.zip"],
    ]) {
      const [download] = await Promise.all([
        p.waitForEvent("download"),
        p.click(id),
      ]);
      assert.equal(download.suggestedFilename(), expected);
      const base = path.resolve(path.dirname(here), ".."),
        name = download.suggestedFilename();
      assert.deepEqual(
        fs.readFileSync(await download.path()),
        fs.readFileSync(
          fs.existsSync(path.join(base, name))
            ? path.join(base, name)
            : path.join(base, "artifacts", name),
        ),
      );
      await download.delete();
    }
    assert.deepEqual(noise, []);
    console.log(counts, "9 widths, offline, ZIP matches");
  } finally {
    await browser.close();
  }
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
