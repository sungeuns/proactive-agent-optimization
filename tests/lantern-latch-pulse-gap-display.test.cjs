"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  path = require("node:path"),
  os = require("node:os");
const crypto = require("node:crypto");
const { pathToFileURL } = require("node:url");
const { execFileSync } = require("node:child_process");
const grader = require("../tools/lantern_latch_pulse_gap_display.cjs");
const root = path.resolve(__dirname, "..");
const page = path.join(root, "docs/lantern-latch-pulse-gap-display.ko.html");
const html = fs.readFileSync(page, "utf8");
const data = JSON.parse(html.match(/const data = ([^\n]*);/)[1]);
const [bundle, manual] = [
  ...html.matchAll(/decode\("([A-Za-z0-9+/=]+)"\)/g),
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
      path.join(root, "pilot/lantern-latch-pulse-gap-display.ko.md"),
    ),
  );
  for (const folder of ["", "artifacts"]) {
    const p = path.join(root, folder, "OfferWatch-Display.zip");
    if (fs.existsSync(p)) assert.deepEqual(bundle, fs.readFileSync(p));
  }
  assert.equal(Object.keys(data.examples).length, 11);
  assert.equal(grader.compare(...data.examples.guard, 420).pairs.only_B, 1);
  assert.equal(grader.compare(...data.examples.guard, 3000).pairs.neither, 1);
  assert.equal(grader.compare(...data.examples.lost, 420).pairs.neither, 1);
  assert.equal(grader.compare(...data.examples.adaptive, 420).pairs.only_B, 1);
  for (const arm of ["A", "B"])
    assert.equal(
      grader.compare(...data.examples.surprise, 420).arms[arm].primary.stale,
      1,
    );
  assert.equal(grader.compare(...data.examples.long, 3000).pairs.only_B, 2);
  assert.equal(grader.compare(...data.examples.short, 420).pairs.only_A, 1);
  assert.equal(Object.keys(data.timing).length, 4);
  assert.deepEqual(
    grader.compare(...data.examples.current, 420).B_minus_A_count_bounds,
    [2, 2],
  );
  assert.deepEqual(
    grader.compare(...data.examples.partial_current, 420)
      .B_minus_A_count_bounds,
    [-2, 2],
  );
  for (const k of ["format", "history"])
    assert.equal(grader.compare(...data.examples[k], 420).pairs.both, 2);
  assert.equal(grader.compare(...data.examples.current, 3000).pairs.neither, 2);
  assert.deepEqual(
    data.timing.main_100["160"].yes.map((d) => d.paired_hourly),
    [22189, 12174],
  );
  assert.deepEqual(
    data.timing.main_100["150"].yes.map((d) => d.paired_hourly),
    [22192, 22192],
  );
});

test(
  "offline browser compares trials, clears stale input, exports aggregates and runs downloaded kit",
  { skip: process.env.LANTERN_FEED_BROWSER !== "1", timeout: 90000 },
  async () => {
    const b = await require("playwright").chromium.launch();
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "ow-display-"));
    try {
      const tab = await b.newPage({
        offline: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      tab.setDefaultTimeout(6500);
      const errors = [];
      tab.on("pageerror", (e) => errors.push(e.message));
      tab.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      tab.on("request", (r) => {
        if (!r.url().startsWith("file:")) errors.push(r.url());
      });
      await tab.goto(pathToFileURL(page).href);
      const txt = (id) => tab.locator("#" + id).textContent();
      const choose = (id, value) => tab.selectOption("#" + id, String(value));
      const click = async (id) => {
        const wait = tab.waitForEvent("download");
        await tab.locator("#" + id).press("Enter");
        const d = await wait;
        return fs.readFileSync(await d.path());
      };
      for (const w of [320, 360, 375, 390, 620, 646, 768, 821, 1120, 1440]) {
        await tab.setViewportSize({ width: w, height: 880 });
        assert.ok(
          await tab.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          String(w),
        );
      }
      for (const [name, group] of Object.entries({
        ...data.examples,
        sample: grader.sample(),
      })) {
        await choose("source", name);
        for (const ms of [3000, 1, 420]) {
          await choose("dwell", ms);
          const report = grader.compare(...group, ms);
          for (const arm of ["A", "B"]) {
            const s = await txt(arm);
            assert.ok(s.includes("성공 " + report.arms[arm].hits));
            assert.ok(s.includes("확인 불가 " + report.arms[arm].unknown));
          }
          if (
            ms === 420 &&
            ["sample", "current", "partial_current"].includes(name)
          )
            assert.deepEqual(JSON.parse(await click("save")), {
              source: name,
              ...report,
            });
        }
      }
      for (const [key, panel] of Object.entries(data.timing)) {
        const [years, size] = key.split("_");
        await choose("years", years);
        await choose("size", size);
        for (const wait of [60, 150, 160, 169, 170]) {
          await choose("wait", wait);
          for (const mode of ["yes", "no"]) {
            await choose("refresh", mode);
            const cards = await tab.locator("#delays .tile").allTextContents();
            panel[wait][mode].forEach((row, i) => {
              assert.ok(
                cards[i].includes(
                  row.paired_hourly.toLocaleString("ko-KR") +
                    " / " +
                    panel.timely.toLocaleString("ko-KR"),
                ),
              );
              assert.ok(
                cards[i].includes(
                  row.operations.toLocaleString("ko-KR") + "회",
                ),
              );
            });
          }
        }
      }
      const upload = (rows) =>
        tab.setInputFiles(
          "#upload",
          rows.map((body, i) => ({
            name: "PRIVATE" + i + ".csv",
            mimeType: "text/csv",
            buffer: Buffer.from(body),
          })),
        );
      const files = grader
        .sample()
        .map((s) => s.replaceAll("BOOK", "PRIVATE").replaceAll("\n", "\r\n"));
      files[1] = "\uFEFF" + files[1];
      const chooser = tab.waitForEvent("filechooser");
      await tab.locator("#choose").press("Enter");
      await chooser;
      assert.ok(await tab.isHidden("#result"));
      await upload([...files].reverse());
      await tab.waitForSelector("#result");
      const counts = await click("save");
      assert.doesNotMatch(counts.toString(), /PRIVATE|95000|120000/);
      assert.deepEqual(JSON.parse(counts), {
        source: "local",
        ...grader.compare(...files, 420),
      });
      await choose("dwell", 3000);
      assert.deepEqual(JSON.parse(await click("save")), {
        source: "local",
        ...grader.compare(...files, 3000),
      });
      for (const bad of [
        files.slice(1),
        [files[0], files[0], files[2]],
        [files[0], files[1], files[2] + "<PRIVATE>\n"],
        [files[0], files[1], Buffer.from([255])],
      ]) {
        await upload(bad);
        await tab.waitForSelector("#notice");
        assert.ok(await tab.isHidden("#result"));
        assert.ok(await tab.isDisabled("#save"));
        assert.equal(await txt("A"), "");
        assert.doesNotMatch(await txt("notice"), /PRIVATE/);
      }
      await tab.locator("#cancel").press("Enter");
      assert.equal(await tab.inputValue("#dwell"), "420");
      assert.equal(await tab.inputValue("#source"), "current");
      const disk = await click("bundle");
      assert.deepEqual(disk, bundle);
      assert.deepEqual(await click("manual"), manual);
      fs.writeFileSync(path.join(tmp, "kit.zip"), disk);
      execFileSync(
        "python3",
        ["-I", "-B", "-m", "zipfile", "-e", "kit.zip", "."],
        { cwd: tmp },
      );
      for (const [folder, key] of Object.entries({
        full: "current",
        partial: "partial_current",
        sample: "sample",
        long: "long",
        short: "short",
        adaptive: "adaptive",
        surprise: "surprise",
        guard: "guard",
        lost: "lost",
      })) {
        const content = grader.names.map((name) =>
          fs.readFileSync(
            path.join(tmp, "OfferWatch-Display", folder, name + ".csv"),
            "utf8",
          ),
        );
        assert.deepEqual(
          content,
          key === "sample" ? grader.sample() : data.examples[key],
        );
      }
      const example = JSON.parse(
        execFileSync(
          process.execPath,
          [
            "OfferWatch-Display.cjs",
            "compare",
            ...grader.names.map((k) => "full/" + k + ".csv"),
            "420",
          ],
          { cwd: path.join(tmp, "OfferWatch-Display") },
        ),
      );
      assert.deepEqual(example, {
        source: "local",
        ...grader.compare(...data.examples.current, 420),
      });
      assert.deepEqual(errors, []);
    } finally {
      await b.close();
      fs.rmSync(tmp, { recursive: true, force: true });
    }
  },
);
