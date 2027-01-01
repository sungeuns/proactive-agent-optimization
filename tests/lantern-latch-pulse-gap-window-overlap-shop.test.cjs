"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { execFileSync } = require("node:child_process");
const root = path.resolve(__dirname, "..");
const file = path.join(
  root,
  "docs/lantern-latch-pulse-gap-window-priority.ko.html",
);
const cases = {
  lower: "ready",
  middle: "ready",
  tie: "ready",
  steady: "empty",
  edge: "empty",
  peer: "empty",
  shipping: "cart",
  cheaper: "cart",
  stock: "cart",
  withdrawn: "withdrawn",
  stale: "stale",
  late: "late",
};
const labels = {
  empty: "후보 없음",
  cart: "금액·재고 보류",
  withdrawn: "동의 철회",
  stale: "시간 초과",
  late: "마감 보류",
};

test("checkout navigation exposes every paired shop case and a live result", () => {
  const html = fs.readFileSync(file, "utf8");
  assert.match(html, /href="#checkout"/);
  const section = html.match(
    /<section id="checkout"[^>]*>([\s\S]*?)<\/section>/,
  )[1];
  assert.deepEqual(
    Array.from(section.matchAll(/<option value="([^"]+)"/g), (m) => m[1]),
    Object.keys(cases),
  );
  assert.match(section, /aria-live="polite"[\s\S]*id="checkoutResult"/);
  assert.match(section, /<button id="checkoutKit">[^<]*24/);
});

test(
  "offline checkout compares all five screens and downloads the audited challenge",
  { skip: process.env.LANTERN_FEED_BROWSER !== "1", timeout: 60000 },
  async () => {
    const [kit, examples] = JSON.parse(
      execFileSync(
        "python3",
        [
          "-B",
          "-c",
          [
            "import base64, json",
            "from optional.lantern_latch_pulse_gap_window_overlap_shop_kit import build",
            "raw, examples = build()",
            "print(json.dumps([base64.b64encode(raw).decode(), examples]))",
          ].join("\n"),
        ],
        { cwd: root, timeout: 15000, encoding: "utf8" },
      ),
    );
    const browser = await require("playwright").chromium.launch();
    try {
      const p = await browser.newPage({
        offline: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      p.setDefaultTimeout(4500);
      const errors = [];
      p.on("pageerror", (e) => errors.push(e.message));
      p.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      p.on("request", (req) => {
        if (!req.url().startsWith("file:")) errors.push(req.url());
      });
      await p.goto(pathToFileURL(file).href);
      await p.locator('nav a[href="#checkout"]').press("Enter");
      await p.waitForURL((url) => url.hash === "#checkout");
      const select = p.getByRole("combobox", { name: "매장에서 일어난 일" });
      const get = (id) => p.locator("#checkout" + id);
      const fmt = (n) => n.toLocaleString("ko-KR");
      const reasons = new Set();
      const widths = [320, 375, 540, 670, 671, 1280];
      let i = 0;
      for (const [key, status] of Object.entries(cases)) {
        const width = widths[i % widths.length];
        await p.setViewportSize({ width, height: 950 });
        await select.press(i++ ? "ArrowDown" : "Home");
        assert.equal(await select.inputValue(), key);
        const r = examples[key];
        assert.deepEqual(
          await get("Path > *").allTextContents(),
          r.path.map((v, j) => (j ? "→ " : "") + fmt(v)),
        );
        assert.equal(await get("Path mark").innerText(), "→ " + fmt(r.path[3]));
        assert.equal(
          await get("Cart").innerText(),
          r.cart === null
            ? "장바구니에 담기 실패 · 품절"
            : `장바구니 ${fmt(r.cart)}원 · 배송비 ${fmt(r.fee)}원 포함`,
        );
        assert.equal(
          await get("Time").innerText(),
          `MCP 검토 시 견적 나이 ${fmt(r.age)}ms · 행사 종료까지 ${fmt(r.left)}ms`,
        );
        assert.equal(
          await get("Result").innerText(),
          status === "ready"
            ? "재할인을 한 번 더 표시했습니다"
            : status === "empty"
              ? "새 할인이 없어 조용했습니다"
              : "후보를 찾고 표시를 보류했습니다",
        );
        const reason = await get("Why").innerText();
        assert.ok(reason && !reasons.has(reason));
        reasons.add(reason);
        const methods = [
          "current_html",
          "current_json",
          "high_json",
          "trail_html",
          "trail_mcp",
        ];
        const expected = [
          "empty",
          "empty",
          key === "tie" ? "ready" : "empty",
          status,
          status,
        ];
        const displayed = methods.map((method, j) => {
          const entry = r.methods[method][1];
          assert.equal(entry.status, expected[j]);
          if (entry.status !== "ready") return labels[entry.status];
          assert.ok(entry.timely && entry.ms >= 3000);
          return fmt(entry.ms) + "ms";
        });
        assert.deepEqual(await get("Methods b").allInnerTexts(), displayed);
        assert.ok(
          await get("").evaluate(
            (s) =>
              document.documentElement.scrollWidth <= innerWidth &&
              Array.from(s.querySelectorAll("select, mark, b, button")).every(
                (n) => {
                  const box = n.getBoundingClientRect();
                  return (
                    box.width > 0 && box.left >= 0 && box.right <= innerWidth
                  );
                },
              ),
          ),
        );
      }
      await select.press("Tab");
      assert.equal(
        await p.evaluate(() => document.activeElement.id),
        "checkoutKit",
      );
      const download = p.waitForEvent("download");
      await p.keyboard.press("Enter");
      const save = await download;
      assert.equal(save.suggestedFilename(), "OfferWatch-Trail-Check.zip");
      assert.deepEqual(
        fs.readFileSync(await save.path()),
        Buffer.from(kit, "base64"),
      );
      await save.delete();
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  },
);
