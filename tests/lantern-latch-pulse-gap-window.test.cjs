"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  path = require("node:path"),
  os = require("node:os");
const crypto = require("node:crypto");
const { pathToFileURL } = require("node:url");
const { execFileSync } = require("node:child_process");
const policy = require("../tools/lantern_latch_pulse_gap_window.cjs");
const grader = require("../tools/lantern_latch_pulse_gap_display.cjs");
const root = path.resolve(__dirname, "..");
const page = path.join(root, "docs/lantern-latch-pulse-gap-window.ko.html");
const html = fs.readFileSync(page, "utf8");
const data = JSON.parse(html.match(/const data = ([^\n]*);/)[1]);
const [bundle, manual] = [
  ...html.matchAll(/bytes\("([A-Za-z0-9+/=]+)"\)/g),
].map((m) => Buffer.from(m[1], "base64"));

test("offline page embeds the Node grader, measured records, kit and walkthrough", () => {
  for (const tag of ["style", "script"]) {
    const body = html.split("<" + tag + ">")[1].split("</" + tag + ">")[0];
    const hash = crypto.createHash("sha256").update(body).digest("base64");
    assert.ok(html.includes(tag + "-src 'sha256-" + hash + "'"));
  }
  assert.ok(html.includes("connect-src 'none'"));
  assert.ok(
    html.includes(
      fs.readFileSync(
        path.join(root, "tools/lantern_latch_pulse_gap_display.cjs"),
        "utf8",
      ),
    ),
  );
  assert.doesNotMatch(
    html,
    /\b(?:fetch|XMLHttpRequest|localStorage|sessionStorage|eval|innerHTML)\b/,
  );
  assert.deepEqual(
    manual,
    fs.readFileSync(
      path.join(root, "pilot/lantern-latch-pulse-gap-window.ko.md"),
    ),
  );
  const records = JSON.parse(
    fs.readFileSync(
      path.join(
        root,
        "results/measured/lantern-latch-pulse-gap-window-packet.json",
      ),
      "utf8",
    ),
  );
  for (const [key, group] of Object.entries(data.transport)) {
    const [cohort, size] = key.split("_");
    const years = Object.keys(group.annual);
    assert.deepEqual(
      years,
      cohort === "main"
        ? ["2019", "2021", "2022", "2023", "2024", "2025"]
        : ["2018", "2020"],
    );
    for (const y of years) {
      const a = group.annual[y],
        panel = records.panels[y][size];
      assert.equal(a.target, panel.target);
      assert.equal(a.base, panel.hourly_reads);
      for (const [d, both] of Object.entries(panel.delays)) {
        for (const f of ["strict", "operations", "with_origin"])
          assert.equal(a.delays[d][f], both.packet[f]);
      }
    }
  }
  for (const folder of ["", "artifacts"]) {
    const p = path.join(root, folder, "OfferWatch-Window.zip");
    if (fs.existsSync(p)) assert.deepEqual(bundle, fs.readFileSync(p));
  }

  assert.ok(
    html.includes(
      fs.readFileSync(
        path.join(root, "tools/lantern_latch_pulse_gap_window.cjs"),
        "utf8",
      ),
    ),
  );
  assert.deepEqual(Object.keys(data.examples), [
    "long",
    "short",
    "hold",
    "breach",
  ]);
  for (const [k, [watch, prices, screen, terms]] of Object.entries(
    data.examples,
  )) {
    const entry = policy.audit(watch, prices, terms);
    assert.equal(entry.episodes, 1);
    for (const ms of [420, 3000]) {
      const obs = grader.compare(watch, prices, screen, ms);
      for (const arm of ["A", "B"]) {
        assert.equal(obs.arms[arm].primary[data.shop[k][arm][ms]], 1);
      }
    }
    assert.equal(entry.arms.B.overrun, Number(k === "breach"));
  }
  const follow = JSON.parse(
    fs.readFileSync(
      path.join(
        root,
        "results/measured/lantern-latch-pulse-gap-window-wait.json",
      ),
      "utf8",
    ),
  );
  for (const [size, panel] of Object.entries(data.intervals)) {
    assert.equal(Object.keys(panel).length, 8);
    for (const [y, r] of Object.entries(panel)) {
      const raw = follow.panels[y][size];
      assert.equal(r.target, raw.target);
      assert.equal(r.base, raw.hourly_reads);
      assert.deepEqual(Object.keys(r.waits), [
        "20",
        "45",
        "60",
        "90",
        "120",
        "150",
      ]);
      for (const [m, v] of Object.entries(r.waits)) {
        for (const k of ["strict", "operations", "with_origin"]) {
          assert.equal(v[k], raw.waits[m][k]);
          if (m === "150")
            assert.equal(v[k], records.panels[y][size].delays["500"].packet[k]);
        }
      }
    }
    assert.deepEqual(
      ["20", "45", "150"].map((m) => panel["2018"].waits[m].strict),
      [41, 40, 35],
    );
  }
  const p = data.panels.main_100;
  assert.equal(p.notice["5"].long_500, 22188);
  assert.equal(p.grid["5"].long_500, 9844);
  assert.equal(p.cap.upper, 11324);
  assert.equal(data.panels.main_500.cap.upper, 9438);
  assert.deepEqual(data.retail, [17394411, 676820, 1]);
});

test(
  "standalone browser exercises coverage, input, public quotes and independent exports",
  { skip: process.env.LANTERN_FEED_BROWSER !== "1", timeout: 90000 },
  async () => {
    const browser = await require("playwright").chromium.launch();
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "ow-window-"));
    try {
      const pageTab = await browser.newPage({
        locale: "ko-KR",
        offline: true,
        serviceWorkers: "block",
      });
      pageTab.setDefaultTimeout(6500);
      const issues = [];
      pageTab.on("pageerror", (e) => issues.push(e.message));
      pageTab.on("request", (r) => {
        if (!r.url().startsWith("file:")) issues.push(r.url());
      });
      pageTab.on("console", (msg) => {
        if (msg.type() === "error") issues.push(msg.text());
      });
      const $ = (key) => pageTab.locator("#" + key);
      const txt = (key) => $(key).textContent();
      const choose = (key, v) => $(key).selectOption(String(v));
      const download = async (key) => {
        const waiting = pageTab.waitForEvent("download");
        await $(key).press("Enter");
        return fs.readFileSync(await (await waiting).path());
      };
      const upload = (key, rows) =>
        $(key).setInputFiles(
          rows.map((s, i) => ({
            name: "TEST" + i + ".csv",
            mimeType: "text/csv",
            buffer: Buffer.from(s),
          })),
        );
      await pageTab.goto(pathToFileURL(page).href);
      await pageTab.evaluate(() =>
        document.querySelectorAll("details").forEach((d) => (d.open = true)),
      );
      for (const width of [
        320, 340, 360, 390, 520, 640, 675, 820, 1120, 1440,
      ]) {
        await pageTab.setViewportSize({ width, height: 840 });
        assert.ok(
          await pageTab.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          String(width),
        );
      }
      for (const name of Object.keys(data.examples)) {
        await choose("case", name);
        const rec = data.shop[name];
        for (const ms of [3000, 420]) {
          await choose("min", ms);
          const s = await txt("lanes");
          assert.ok(
            s.includes((rec.firm_ms / 1000).toLocaleString("ko-KR") + "초"),
          );
          assert.equal(
            s.split("성공").length - 1,
            Number(rec.A[ms] === "hit") + Number(rec.B[ms] === "hit"),
          );
          assert.equal(
            s.split("인상 뒤 남음").length - 1,
            Number(rec.A.stale_ms > 0) + Number(rec.B.stale_ms > 0),
          );
        }
        await choose("source", name);
        for (const margin of [130, 330, 630, 1130]) {
          await choose("margin", margin);
          for (const ms of [3000, 420]) {
            await choose("auditMin", ms);
            const [w, p, , t] = data.examples[name];
            const cmp = policy.audit(w, p, t, margin, ms);
            const cards = await $("auditRows")
              .locator(".box")
              .allTextContents();
            for (const [i, a] of ["A", "B"].entries()) {
              assert.ok(
                cards[i].includes("시간 충족 " + cmp.arms[a].fit + "건"),
              );
              assert.ok(cards[i].includes("보류 " + cmp.arms[a].hold));
            }
          }
        }
      }
      for (const [key, set] of Object.entries(data.transport)) {
        const [year, items] = key.split("_");
        await choose("cohort", year);
        await choose("batch", items);
        for (const [d, arms] of Object.entries(set.delays)) {
          await choose("latency", d);
          for (const cost of ["with_origin", "operations"]) {
            await choose("origin", cost);
            const lines = await $("annual").locator("tr").allTextContents();
            const annual = Object.entries(set.annual);
            assert.equal(lines.length, annual.length);
            let passed = 0;
            for (const [i, [y, r]] of annual.entries()) {
              const v = r.delays[d];
              const ok =
                v.strict * 100 >= r.target * 95 && 10 * v[cost] <= r.base;
              if (ok) passed++;
              assert.ok(
                lines[i].startsWith(
                  y + ((100 * v.strict) / r.target).toFixed(2) + "%",
                ),
              );
              assert.ok(
                lines[i].endsWith(
                  (r.base / v[cost]).toFixed(2) + "배" + (ok ? "통과" : "미달"),
                ),
              );
            }
            assert.ok(
              (await txt("yearSummary")).endsWith(
                annual.length + "개 연도 중 " + passed + "개입니다.",
              ),
            );
            const boxes = await $("methods").locator(".box").allTextContents();
            for (const [i, arm] of ["always", "packet"].entries()) {
              assert.ok(
                boxes[i].includes(
                  arms[arm][cost].toLocaleString("ko-KR") + "회",
                ),
              );
              assert.ok(
                boxes[i].includes(
                  arms[arm].strict.toLocaleString("ko-KR") +
                    " / " +
                    set.target.toLocaleString("ko-KR"),
                ),
              );
            }
          }
        }
      }
      for (const [size, panel] of Object.entries(data.intervals)) {
        await choose("waitSize", size);
        for (const cost of ["with_origin", "operations"]) {
          await choose("waitCharge", cost);
          const lines = await $("waitRows").locator("tr").allTextContents();
          const expected = [];
          assert.equal(lines.length, 6);
          for (const [i, m] of Object.keys(panel["2018"].waits).entries()) {
            const hits = Object.values(panel).map(
              (r) => r.waits[m].strict / r.target,
            );
            const relative = Object.values(panel).map(
              (r) => r.base / r.waits[m][cost],
            );
            const n = hits.filter(
              (h, j) => h >= 0.95 && relative[j] >= 10,
            ).length;
            assert.ok(
              lines[i].startsWith(
                m + "분" + (Math.min(...hits) * 100).toFixed(2) + "%",
              ),
            );
            assert.ok(
              lines[i].includes(Math.min(...relative).toFixed(2) + "배"),
            );
            assert.ok(lines[i].endsWith(n + " / 8"));
            if (n === 8) expected.push(m + "분");
          }
          const result = await txt("waitResult");
          if (size === "100" && cost === "operations") {
            assert.ok((await txt("waitFair")).includes("24.91배"));
            assert.ok((await txt("waitFair")).includes("5.27배"));
          }
          if (expected.length) assert.ok(result.includes(expected.join(", ")));
          else assert.ok(result.endsWith("없습니다."));
        }
      }
      for (const [key, row] of Object.entries(data.panels)) {
        const [y, n] = key.split("_");
        await choose("years", y);
        await choose("size", n);
        assert.ok(
          (await txt("ceiling")).includes(
            row.cap.upper.toLocaleString("ko-KR"),
          ),
        );
        for (const [mode, id, field] of [
          ["grid", "grid", "gridResult"],
          ["notice", "delay", "noticeResult"],
        ]) {
          for (const k of Object.keys(row[mode])) {
            await choose(id, k);
            for (const length of ["long", "short"]) {
              await choose("length", length);
              for (const prep of ["", "_500"]) {
                await choose("prep", prep);
                assert.ok(
                  (await txt(field)).includes(
                    row[mode][k][length + prep].toLocaleString("ko-KR") + " /",
                  ),
                );
              }
            }
          }
        }
      }
      assert.deepEqual(
        JSON.parse(await download("quote")),
        policy.project(data.requests, 6000, 5, 20000),
      );
      await $("at").press("ArrowRight");
      assert.equal(await txt("atLabel"), "6.1초");
      await choose("lead", 4);
      assert.match(await txt("firm"), /8초까지/);
      const request = data.requests.replaceAll("BOOK", "PRIVATE");
      await upload("requests", [request]);
      await $("privateResult").waitFor({ state: "visible" });
      assert.deepEqual(
        JSON.parse(await download("exportSheet")),
        policy.project(request, 6000, 5, 20000),
      );
      await $("when").fill("20000");
      assert.ok(await $("privateProblem").isVisible());
      assert.ok(await $("exportSheet").isDisabled());
      await $("when").fill("3000");
      assert.ok(await $("privateResult").isVisible());
      await upload("requests", [request + "bad\n"]);
      await $("privateProblem").waitFor({ state: "visible" });
      assert.ok(await $("exportSheet").isDisabled());
      await $("clearRequests").click();
      await $("clear").click();
      const [a, b, , c] = data.examples.short.map((s) =>
        s.replaceAll("SKU0000", "PRIVATE"),
      );
      const chooser = pageTab.waitForEvent("filechooser");
      await $("choose").press("Enter");
      await chooser;
      assert.ok(await $("save").isDisabled());
      await upload("upload", ["\uFEFF" + c.replaceAll("\n", "\r\n"), b, a]);
      await $("results").waitFor({ state: "visible" });
      const raw = await download("save");
      assert.doesNotMatch(raw.toString(), /PRIVATE|99000|SKU0001/);
      assert.deepEqual(JSON.parse(raw), {
        source: "local",
        ...policy.audit(a, b, c),
      });
      for (const rows of [
        [a, a, b],
        [a, b],
        [a, b, c + "bad\n"],
        [a, b, Buffer.from([255])],
      ]) {
        await upload("upload", rows);
        await $("message").waitFor({ state: "visible" });
        assert.ok(await $("results").isHidden());
        assert.ok(await $("save").isDisabled());
        assert.equal(await txt("claims"), "");
        assert.doesNotMatch(await txt("message"), /PRIVATE/);
      }
      await choose("source", "long");
      assert.ok(await $("results").isVisible());
      assert.deepEqual(await download("guide"), manual);
      const zip = await download("bundle");
      assert.deepEqual(zip, bundle);
      fs.writeFileSync(path.join(tmp, "kit.zip"), zip);
      execFileSync(
        "python3",
        ["-I", "-B", "-m", "zipfile", "-e", "kit.zip", "."],
        { cwd: tmp },
      );
      const result = JSON.parse(
        execFileSync(
          process.execPath,
          [
            "OfferWatch-Window.cjs",
            "audit",
            "short/watch.csv",
            "short/prices.csv",
            "short/terms.csv",
          ],
          { cwd: path.join(tmp, "OfferWatch-Window") },
        ),
      );
      assert.deepEqual(result, policy.audit(a, b, c));
      assert.deepEqual(issues, []);
    } finally {
      await browser.close();
      fs.rmSync(tmp, { recursive: true, force: true });
    }
  },
);
