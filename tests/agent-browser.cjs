"use strict";
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { resolve } = require("node:path");
const { pathToFileURL } = require("node:url");
const { execFileSync } = require("node:child_process");
const { chromium } = require("playwright");
const root = resolve(__dirname, "..");
const url = pathToFileURL(
  resolve(process.argv[2] || resolve(root, "docs/agent.ko.html")),
).href;
const json = (name) => JSON.parse(readFileSync(resolve(root, "results", name)));
const rows = json("skill-woo.json").rows,
  windows = json("skill-window.json").virtual;
const zip = execFileSync(
  "python3",
  [
    "-B",
    "-c",
    "from tools.skill_kit import package;import sys;sys.stdout.buffer.write(package())",
  ],
  { cwd: root },
);
async function main() {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({
      acceptDownloads: true,
      offline: true,
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => {
      if (r.url() !== url && !r.url().startsWith("blob:")) errors.push(r.url());
    });
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    await page.goto(url);
    assert.equal(
      await page.locator("#steps article.hit code").textContent(),
      "candidate",
    );
    assert.match(
      await page.locator("#outcome").textContent(),
      /90,000원.*2번째/,
    );
    for (const width of [320, 390, 768, 1280]) {
      await page.setViewportSize({ width, height: 900 });
      for (const [host, description] of [
        ["direct", "압축|ZIP"],
        ["Codex", "agents/skills"],
        ["OpenClaw", "/skill offerwatch"],
        ["Hermes", "skill_view"],
      ]) {
        await page.selectOption("#host", host);
        assert.match(await page.textContent("#scope"), new RegExp(description));
        assert.equal(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          true,
        );
      }
      const evidence = json("receipt-woo.json").rows;
      const seen = new Set();
      const choices = await page.locator("#comparison option").count();
      assert.equal(choices, 10);
      for (let choice = 0; choice < choices; choice++) {
        await page.selectOption("#comparison", String(choice));
        const keys = await page
          .locator("#lanes article")
          .evaluateAll((nodes) => nodes.map((n) => n.dataset.lane));
        assert.equal(keys.length, 2);
        for (const k of keys) seen.add(k);
        const primary = evidence.filter((r) =>
          ["clean", "ack", "later", "pipe", "transfer"].includes(r.case),
        );
        assert.equal(primary.length, 12);
        for (const [side, key] of [
          ["A", keys[0]],
          ["B", keys[1]],
        ]) {
          const good = primary.filter(
            (r) =>
              r.screens[key].score.outcome === "hit" &&
              r.screens[key].score.flags.length === 0,
          );
          assert.equal(
            await page.textContent("#score" + side),
            good.length + " / 12건",
          );
        }
        const details = await page.evaluate(() => {
          const rows = [];
          const select = document.getElementById("event");
          for (const opt of select.options) {
            select.value = opt.value;
            select.dispatchEvent(new Event("change"));
            rows.push(
              Array.from(document.querySelectorAll("#lanes article")).map(
                (node) => ({
                  key: node.dataset.lane,
                  line: node.querySelector("span").textContent,
                  label: node.querySelector("strong").textContent,
                  fits: document.documentElement.scrollWidth <= innerWidth,
                }),
              ),
            );
          }
          return rows;
        });
        assert.equal(details.length, 16);
        for (const [i, pair] of details.entries())
          for (const item of pair) {
            const row = evidence[i],
              score = row.screens[item.key].score;
            const spans =
              score.brackets
                .map((x) => x.by + "–" + x.last + "ms")
                .join(", ") || "표시 표본 없음";
            assert.equal(
              item.line,
              row.calls.map((c) => c[item.key].check).join(" → ") +
                " · " +
                spans,
            );
            assert.equal(item.label.includes("미확정"), !score.coverage);
            assert.ok(item.fits);
          }
        if (width === 390) {
          const [download] = await Promise.all([
            page.waitForEvent("download", { timeout: 6000 }),
            page.click("#export"),
          ]);
          const name = keys.join("-");
          assert.equal(download.suggestedFilename(), name + ".json");
          const content = readFileSync(await download.path());
          const expected = execFileSync(
            "python3",
            ["-B", "-m", "tools.receipt_pairs", "--export", name],
            { cwd: root },
          );
          assert.deepEqual(JSON.parse(content), JSON.parse(expected));
          const audit = JSON.parse(
            execFileSync("python3", ["-B", "-m", "pilot.display_cli", "-"], {
              cwd: root,
              input: content,
            }),
          );
          const [low, high] = audit.B_minus_A_bounds_pp;
          assert.equal(
            await page.textContent("#difference"),
            (low === high ? String(low) : low + " ~ " + high) + "%p",
          );
        }
      }
      assert.equal(seen.size, 8);
      for (const r of rows) {
        await page.selectOption("#amount", String(r.amount));
        await page.selectOption("#rule", r.change ? "change" : "same");
        for (const [arm, log] of Object.entries(r.traces)) {
          await page.selectOption("#arm", arm);
          assert.deepEqual(
            await page.locator("#steps code").allTextContents(),
            log.map((e) => e.status),
          );
          assert.deepEqual(
            await page.locator("#steps b").allTextContents(),
            log.map((e, i) =>
              e.status === "stopped"
                ? "확인 중지"
                : r.carts[Math.min(i, 1)].raw.total.toLocaleString("ko-KR") +
                  "원",
            ),
          );
          assert.equal(
            await page.locator("#steps .hit").count(),
            log.filter((e) => e.status === "candidate").length,
          );
          assert.equal(
            await page.evaluate(
              () => document.documentElement.scrollWidth <= innerWidth,
            ),
            true,
          );
        }
      }
      for (const w of windows.filter(
        (v) => v.size === 100 && v.case === "match",
      )) {
        await page.selectOption("#round", String(w.steps));
        assert.equal(await page.textContent("#calls"), w.steps + "회 → 1회");
        assert.equal(
          await page.textContent("#volume"),
          w.separate_bytes.toLocaleString("ko-KR") + " → " + w.window_bytes,
        );
      }
    }
    const download = page.waitForEvent("download", { timeout: 6000 });
    await page.click("#download");
    const result = await download;
    assert.equal(result.suggestedFilename(), "OfferWatch-Agent.zip");
    assert.deepEqual(readFileSync(await result.path()), zip);
    assert.deepEqual(errors, []);
    if (process.env.OW_PREVIEW) {
      await page.setViewportSize({ width: 1060, height: 1340 });
      await page.reload();
      await page
        .locator("#recovery")
        .screenshot({ path: process.env.OW_PREVIEW });
    }
    console.log(
      "4 widths, 128 screens per width, 10 paired exports, 192 watch traces, 12 window views and byte-equivalent skill archive",
    );
  } finally {
    await browser.close();
  }
}
main().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
