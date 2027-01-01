"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  path = require("node:path"),
  os = require("node:os");
const { pathToFileURL } = require("node:url"),
  crypto = require("node:crypto"),
  { execFileSync } = require("node:child_process");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/lantern-latch-pulse-gap-window-topics.ko.html");
const js = require("../tools/lantern_latch_pulse_gap_window_topics.js");
const html = fs.readFileSync(file, "utf8"),
  data = JSON.parse(html.match(/const data = ([^\n]+);/)[1]);
const [zip, guide, resume, manual] = [
  ...html.matchAll(/bytes\("([A-Za-z0-9+/=]+)"\)/g),
].map((m) => Buffer.from(m[1], "base64"));
const samples = Object.values(data.sample);
test("sealed page includes actual offline calculator and standalone archive", () => {
  for (const tag of ["style", "script"]) {
    const content = html.split("<" + tag + ">")[1].split("</" + tag + ">")[0];
    assert.ok(
      html.includes(
        tag +
          "-src 'sha256-" +
          crypto.createHash("sha256").update(content).digest("base64") +
          "'",
      ),
    );
  }
  assert.match(html, /connect-src 'none'/);
  assert.doesNotMatch(
    html,
    /\b(?:eval|fetch|localStorage|sessionStorage|XMLHttpRequest|innerHTML)\b/,
  );
  assert.ok(
    html.includes(
      fs.readFileSync(
        path.join(root, "tools/lantern_latch_pulse_gap_window_topics.js"),
        "utf8",
      ),
    ),
  );
  assert.deepEqual(
    guide,
    fs.readFileSync(
      path.join(root, "pilot/lantern-latch-pulse-gap-window-topics.ko.md"),
    ),
  );
  for (const folder of ["", "artifacts"]) {
    const f = path.join(root, folder, "OfferWatch-Topics.zip");
    if (fs.existsSync(f)) assert.deepEqual(zip, fs.readFileSync(f));
  }
  assert.deepEqual(
    manual,
    fs.readFileSync(
      path.join(root, "pilot/lantern-latch-pulse-gap-window-resume.ko.md"),
    ),
  );
  for (const dir of ["", "artifacts"]) {
    const filename = path.join(root, dir, "OfferWatch-Resume.zip");
    if (fs.existsSync(filename))
      assert.deepEqual(resume, fs.readFileSync(filename));
  }
  assert.equal(data.panels.length, 2);
  assert.equal(data.panels[0].html, 2);
  assert.equal(data.panels[0].resume, 3);
  assert.equal(data.outages.diesel.all[120].fresh, 40335);
  assert.equal(data.outages.diesel.all[120].hits, 24956);
  assert.equal(data.outages.sp95.all[360].lost, 1363);
  assert.equal(data.datasets.diesel.all.widths[10].full, 663415);
  assert.equal(data.datasets.sp95.all.widths[10].full, 236320);
  assert.equal(data.datasets.sp95[2018].strict, 34);
  assert.equal(data.audience.all.view[45].groups, 6780449);
  assert.equal(data.five.sparse.useful_deliveries, 22286);
  assert.equal(data.transport[100].history_json.fan.hits, 20400);
});
test("CSV parity including boundaries and controls", () => {
  const x = js.costs(...samples);
  assert.equal(x.publications, 3);
  assert.deepEqual(x.widths[5], {
    smallest: 6,
    largest: 6,
    deliveries: 24,
    filtered: 24,
    full: 40,
    selective: 205,
  });
  assert.deepEqual(
    js.costs(
      ...samples.map((s) => "\uFEFF" + s.replaceAll("\n", "\r\n")).reverse(),
    ),
    x,
  );
  for (const [a, b] of [
    [samples[0], samples[0]],
    [samples[0], samples[1].replace("99000,1", "99000,0")],
    [samples[0], samples[1].replace("BOOK,2", "BOOK,3")],
    [samples[0].replace("BOOK", "A A"), samples[1]],
    [samples[0], samples[1] + "BOOK,9,604800001,1,1\n"],
    [samples[0], samples[1].replace("BOOK,1,0", "BOOK,1,1")],
    [samples[0], samples[1].replace("100001", "0100001")],
  ])
    assert.throws(() => js.costs(a, b), /hold/);
  const catalog = "item,low_krw,high_krw\nB,10,10\n";
  const request = "item,rev,at_ms,total_krw,in_stock\nB,1,0,11,1\n";
  const end = js.costs(catalog, request + "B,2,604795001,10,1\n");
  assert.equal(end.publications, 0);
  assert.equal(end.widths[1].filtered, 0);
  const r = js.costs(
    catalog,
    request + "B,2,1800000,10,1\nB,3,1800001,11,1\nB,4,4500000,10,1\n",
  );
  assert.equal(r.publications, 1);
  assert.equal(r.widths[1].filtered, 2);
});
test(
  "offline browser toggles aggregate, annual, HTTP and retail evidence and clears invalid input",
  { skip: process.env.LANTERN_FEED_BROWSER !== "1", timeout: 90000 },
  async () => {
    const browser = await require("playwright").chromium.launch();
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "ow-topics-"));
    try {
      const p = await browser.newPage({
        locale: "ko-KR",
        offline: true,
        serviceWorkers: "block",
      });
      p.setDefaultTimeout(6000);
      const errors = [];
      p.on("pageerror", (e) => errors.push(e.message));
      p.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      p.on("request", (r) => {
        if (!r.url().startsWith("file:")) errors.push(r.url());
      });
      const $ = (k) => p.locator("#" + k),
        txt = (k) => $(k).textContent(),
        select = (k, v) => $(k).selectOption(String(v));
      const get = async (k) => {
        const save = p.waitForEvent("download");
        await $(k).press("Enter");
        return fs.readFileSync(await (await save).path());
      };
      await p.goto(pathToFileURL(file).href);
      await p.evaluate(() =>
        document.querySelectorAll("details").forEach((d) => (d.open = true)),
      );
      for (const width of [
        320, 340, 360, 390, 520, 640, 675, 820, 1120, 1440,
      ]) {
        await p.setViewportSize({ width, height: 820 });
        assert.ok(
          await p.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          String(width),
        );
      }
      assert.match(await txt("returnMisses"), /2,156건.*127건.*16\.98배/);
      assert.match(await txt("returnHits"), /24,955/);
      assert.match(await txt("screenEvidence"), /3\/3건/);
      for (const [f, panel] of Object.entries(data.datasets)) {
        await select("fuel", f);
        for (const [y, r] of Object.entries(panel)) {
          await select("year", y);
          for (const [duration, result] of Object.entries(data.outages[f][y])) {
            await select("gap", duration);
            assert.equal(await $("returnCeiling").isHidden(), !result.limit);
            if (result.limit) {
              assert.ok(result.limit.possible >= result.hits);
              const ceilingText = await txt("returnCeiling");
              assert.ok(
                ceilingText.includes(
                  ((100 * result.limit.possible) / r.target).toFixed(2) + "%",
                ),
              );
              assert.equal(
                ceilingText.includes("다른 경로로"),
                result.limit.outside_needed > 0,
              );
            }
            const fmt = (x) => x.toLocaleString("ko-KR");
            assert.equal(
              await txt("returnHits"),
              fmt(result.hits) + " / " + fmt(r.target) + "건",
            );
            assert.equal(
              await txt("returnReads"),
              fmt(result.checks) + " → " + fmt(result.fresh) + "회",
            );
            assert.equal(result.hits, r.strict - result.lost + result.new);
            for (const choice of ["hourly", "three", "selective"]) {
              await select("basis", choice);
              const base =
                choice === "selective" ? r.widths[10].selective : r[choice];
              const count = result.shared ?? result.individual;
              const line = await $("returnRows").locator(".here").textContent();
              assert.ok(
                line.endsWith(fmt(count) + (base / count).toFixed(2) + "배"),
              );
              assert.equal(
                (await txt("returnVerdict")).includes("유지율 목표"),
                100 * result.hits < 95 * r.target,
              );
            }
          }
          const rows = await $("arms").locator("tr").allTextContents();
          for (const [j, key] of ["A", "B", "C"].entries()) {
            const line = r.ab.arms[key];
            assert.ok(
              rows[j].endsWith(
                [line.strict, line.repeated, line.irrelevant]
                  .map((x) => x.toLocaleString("ko-KR"))
                  .join(""),
              ),
            );
          }
          assert.equal(r.ab.arms.B.strict, r.strict);
          assert.equal(r.ab.both + r.ab.only_B, r.strict);
          assert.equal(r.ab.both + r.ab.only_A, r.ab.arms.A.strict);
          const line = await txt("missed");
          assert.ok(
            line.includes(
              (r.target - r.ab.arms.A.strict).toLocaleString("ko-KR") + "건",
            ),
          );
          assert.ok(
            line.includes(
              (r.target - r.ab.arms.B.strict).toLocaleString("ko-KR") + "건",
            ),
          );
          for (const [w, d] of Object.entries(r.widths)) {
            await select("width", w);
            for (const k of ["full", "with_origin"]) {
              await select("extra", k);
              assert.equal(
                await txt("speed"),
                (r.hourly / d[k]).toFixed(2) + "배",
              );
              assert.equal(
                await txt("strong"),
                (d.selective / d[k]).toFixed(2) + "배",
              );
              assert.equal(
                await txt("recall"),
                ((100 * r.strict) / r.target).toFixed(2) + "%",
              );
            }
          }
        }
        for (const key of ["hourly", "three", "selective"]) {
          await select("width", 10);
          await select("extra", "full");
          await select("control", key);
          const rows = await $("years").locator("tr").allTextContents();
          assert.equal(rows.length, 8);
          let count = 0;
          for (const [i, s] of rows.entries()) {
            const q = panel[2018 + i],
              v = q.widths[10];
            const base = key === "selective" ? v.selective : q[key];
            assert.ok(s.endsWith((base / v.full).toFixed(2) + "배"));
            if (q.strict * 100 >= 95 * q.target && base >= 100 * v.full)
              count++;
          }
          assert.ok(
            (await txt("annualText")).includes("8개 중 " + count + "개"),
          );
        }
      }
      for (const [n, m] of Object.entries(data.transport)) {
        await select("n", n);
        for (const [kind, arms] of Object.entries(m)) {
          await select("kind", kind);
          assert.equal(
            await txt("matched"),
            arms.fan.hits / arms.fan.runs / n + " / 68건",
          );
          assert.equal(
            await txt("traffic"),
            (arms.fan.total_bytes / arms.fan.runs).toLocaleString("ko-KR") +
              " B",
          );
        }
      }
      for (const [market, events] of Object.entries(data.audience)) {
        await select("market", market);
        for (const [type, times] of Object.entries(events)) {
          await select("event", type);
          for (const [delay, v] of Object.entries(times)) {
            await select("minutes", delay);
            assert.equal(
              await txt("average"),
              (v.interests / v.groups).toFixed(2) + "건",
            );
            assert.equal(
              await txt("popular"),
              (v.top_interests / v.top_groups).toFixed(2) + "건",
            );
          }
        }
      }
      const send = async (files) =>
        await $("files").setInputFiles(
          files.map((v, i) => ({
            name: "data" + i + ".csv",
            buffer: Buffer.from(v),
            mimeType: "text/csv",
          })),
        );
      const custom = samples.map((s) => s.replaceAll("BOOK", "PRIVATE_SKU"));
      await send(custom.reverse());
      await p.waitForFunction(() =>
        document.querySelector("#ownTitle").textContent.includes("내 자료"),
      );
      const out = await get("save");
      assert.ok(!out.toString().includes("PRIVATE_SKU"));
      assert.deepEqual(JSON.parse(out), js.costs(...custom));
      await send([samples[0], samples[1].replace("99000,1", "99000,0")]);
      await $("problem").waitFor({ state: "visible" });
      assert.ok(await $("save").isHidden());
      assert.equal(await txt("ownRows"), "");
      await $("reset").press("Enter");
      assert.deepEqual(JSON.parse(await get("save")), js.costs(...samples));
      assert.deepEqual(await get("manual"), guide);
      const raw = await get("bundle");
      assert.deepEqual(raw, zip);
      fs.writeFileSync(path.join(tmp, "test.zip"), raw);
      execFileSync(
        "python3",
        ["-I", "-B", "-m", "zipfile", "-e", "test.zip", "."],
        { cwd: tmp },
      );
      const cost = JSON.parse(
        execFileSync(
          "python3",
          [
            "-I",
            "-S",
            "-B",
            "OfferWatch-Topics.pyz",
            "cost",
            "catalog.csv",
            "requests.csv",
          ],
          { cwd: path.join(tmp, "OfferWatch-Topics") },
        ),
      );
      assert.deepEqual(cost, js.costs(...samples));
      const downloaded = await get("resumeZip");
      assert.deepEqual(downloaded, resume);
      assert.deepEqual(await get("resumeGuide"), manual);
      fs.writeFileSync(path.join(tmp, "resume.zip"), downloaded);
      execFileSync(
        "python3",
        ["-I", "-S", "-B", "-m", "zipfile", "-e", "resume.zip", "."],
        { cwd: tmp },
      );
      const example = JSON.parse(
        execFileSync(
          "python3",
          ["-I", "-S", "-B", "OfferWatch-Resume.pyz", "demo"],
          { cwd: path.join(tmp, "OfferWatch-Resume") },
        ),
      );
      assert.equal(example.sent, false);
      assert.equal(example.local_records, 1);
      assert.equal(example.retry, "empty");
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
      fs.rmSync(tmp, { recursive: true, force: true });
    }
  },
);
