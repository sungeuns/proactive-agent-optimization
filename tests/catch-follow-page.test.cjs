"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");
const path = join(__dirname, "..", "docs", "catch-follow.ko.html");
const html = readFileSync(path, "utf8");
test("offline exchange binds the exact local scripts and inline hashes", () => {
  assert.match(
    html,
    /default-src 'none'; connect-src 'none'; script-src 'self'/,
  );
  assert.doesNotMatch(
    html,
    /\b(innerHTML|Notification|fetch|localStorage|sessionStorage|indexedDB|eval|WebSocket|sendBeacon|XMLHttpRequest)\b/,
  );
  assert.deepEqual(
    Array.from(html.matchAll(/src="([^"]+)"/g), (m) => m[1]),
    ["catch-reader.js", "catch-carry.js", "catch-pages.js", "catch-follow.js"],
  );
  const blocks = [...html.matchAll(/<(style|script)>([\s\S]*?)<\/\1>/g)];
  assert.equal(blocks.length, 2);
  for (const [, tag, body] of blocks)
    assert.ok(
      html.includes(
        tag +
          "-src " +
          (tag === "script" ? "'self' " : "") +
          "'sha256-" +
          createHash("sha256").update(body).digest("base64") +
          "'",
      ),
    );
});
const { spawnSync } = require("node:child_process");
const { mkdtempSync, writeFileSync, rmSync } = require("node:fs");
const { tmpdir } = require("node:os");
const root = join(__dirname, "..");
function cli(args, input) {
  const r = spawnSync(
    "python3",
    ["-B", "-m", "tools.offerwatch_catch_local", ...args],
    { cwd: root, input },
  );
  assert.equal(r.status, 0, r.stderr.toString());
  return r.stdout;
}
const pageTest = (name, job) =>
  test(
    name,
    { skip: process.env.LANTERN_FEED_BROWSER !== "1", timeout: 50000 },
    async () => {
      const browser = await require("playwright").chromium.launch();
      const errors = [];
      const open = async (width = 1100) => {
        const page = await browser.newPage({
          offline: true,
          serviceWorkers: "block",
          locale: "ko-KR",
          viewport: { width, height: 900 },
        });
        page.on("pageerror", (e) => errors.push(e.message));
        page.on("console", (m) => {
          if (m.type() === "error") errors.push(m.text());
        });
        page.on("request", (r) => {
          if (!r.url().startsWith("file:")) errors.push(r.url());
        });
        await page.goto(pathToFileURL(path).href);
        return page;
      };
      try {
        await job(open);
        assert.deepEqual(errors, []);
      } finally {
        await browser.close();
      }
    },
  );
function ledger(n) {
  return Buffer.from(
    "hour,sku,total\n" +
      Array.from(
        { length: n },
        (_, i) =>
          i +
          ",BOOK," +
          (i === 166 ? 120000 : 99000) +
          "\n" +
          i +
          ",PEN,1000\n",
      ).join(""),
  );
}
const file = (buffer, name = "private-name.jsonl") => ({
  name,
  mimeType: "application/octet-stream",
  buffer,
});
async function download(p, button) {
  const [out] = await Promise.all([
    p.waitForEvent("download"),
    p.click(button),
  ]);
  return readFileSync(await out.path());
}
async function give(p, body, end, now = end) {
  await p.setInputFiles("#journal", file(body));
  await p.fill("#at", String(end));
  await p.fill("#now", String(now));
  await p.check("#consent");
  await p.click("#read");
  await p.waitForFunction(
    () =>
      document.querySelector("#status").textContent !== "다시 확인 필요" &&
      document.querySelector("#status").textContent !== "등록 전",
  );
  return p.textContent("#status");
}
pageTest(
  "seller downloads transfer to two isolated browser buyers and an independent SQLite watch",
  async (open) => {
    const shop = await open();
    async function publish(n) {
      const data = ledger(n);
      await shop.setInputFiles("#csv", file(data, "shop-private.csv"));
      await shop.click("#publish");
      const raw = await download(shop, "#save");
      assert.deepEqual(raw, cli(["pages", "export", "Store", "100"], data));
      assert.deepEqual(
        raw,
        await download(shop, n === 4 ? "#firstFile" : "#lastFile"),
      );
      assert.doesNotMatch(raw.toString(), /100000|700000|private|cap|stop/);
      assert.match(
        await shop.textContent("#info"),
        new RegExp(String(100 + 3600 * (n - 1)) + "초"),
      );
      return raw;
    }
    const a = await publish(4),
      b = await publish(168);
    await shop.setInputFiles("#csv", file(Buffer.from([0xff]), "bad.csv"));
    await shop.click("#publish");
    await shop.waitForFunction(() =>
      document.querySelector("#info").textContent.includes("보류"),
    );
    assert.equal(await shop.getAttribute("#save", "href"), null);
    await shop.close();
    for (const cap of ["100000", "98000"]) {
      const p = await open();
      await p.fill("#cap", cap);
      assert.equal(await give(p, a, 10900), "등록 완료");
      assert.equal(
        await give(p, b, 601300),
        cap === "100000" ? "검토 후보 · 99,000원" : "복귀 완료",
      );
      assert.ok(await p.isDisabled("#cap"));
      if (cap === "100000") {
        for (const bad of [
          a,
          Buffer.from(b.toString().replace("1000]", "1001]")),
          Buffer.from(
            b
              .toString()
              .split("\n")
              .filter((_, i) => i !== 42)
              .join("\n"),
          ),
        ]) {
          assert.equal(await give(p, bad, 601300), "확인 보류");
          assert.ok(await p.isDisabled("#take"));
          assert.equal(await give(p, b, 601300), "이미 받은 기록 · 99,000원");
        }
        assert.equal(await give(p, b, 601301), "확인 보류");
        assert.equal(await give(p, b, 601300), "이미 받은 기록 · 99,000원");
      }
      await p.click("#take");
      assert.equal(
        await p.textContent("#status"),
        cap === "100000" ? "꺼낸 후보 · 99,000원" : "후보 없음",
      );
      assert.equal(await give(p, b, 601300), "이미 받은 기록");
      await p.click("#take");
      assert.equal(await p.textContent("#status"), "후보 없음");
      await p.uncheck("#consent");
      assert.equal(await p.textContent("#status"), "철회 완료");
      assert.equal(await p.inputValue("#cap"), "");
      assert.ok(await p.isDisabled("#read"));
      await p.close();
    }
    const dir = mkdtempSync(join(tmpdir(), "ow-follow-"));
    try {
      const cfg = join(dir, "owner.json"),
        db = join(dir, "local.db");
      writeFileSync(
        cfg,
        JSON.stringify({
          series: "Store",
          sku: "BOOK",
          cap: 100000,
          stop: 700000,
        }),
        { mode: 0o600 },
      );
      function invoke(op, input = Buffer.alloc(0)) {
        const extra =
          op === "init" ? [cfg, "10900", "10900"] : ["601300", "601300"];
        return JSON.parse(cli(["follow", op, db, ...extra], input));
      }
      assert.equal(invoke("init", a).status, "stored");
      assert.equal(invoke("sync", b).status, "stored");
      assert.deepEqual(invoke("status"), {
        status: "review",
        sent: false,
        scheduled: false,
        may_display: false,
      });
      assert.equal(invoke("take").total, 99000);
      assert.equal(invoke("take").status, "empty");
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  },
);
pageTest(
  "first contact, uncertain clocks, expired evidence, sample keyboard and mobile",
  async (open) => {
    const p = await open(320);
    const fits = async () =>
      assert.ok(
        await p.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
    await fits();
    await p.focus("#enrol");
    await p.keyboard.press("Enter");
    assert.equal(await p.textContent("#status"), "등록 완료");
    await p.focus("#return");
    await p.keyboard.press("Space");
    assert.equal(await p.textContent("#status"), "검토 후보 · 99,000원");
    await fits();
    await p.click("#take");
    await p.click("#take");
    assert.equal(await p.textContent("#status"), "후보 없음");
    await p.click("#withdraw");
    await p.click("#reset");
    const a = await download(p, "#firstFile"),
      b = await download(p, "#lastFile");
    assert.equal(await give(p, b, 601300), "등록 완료");
    await p.click("#take");
    assert.equal(await p.textContent("#status"), "후보 없음");
    await p.click("#reset");
    assert.equal(await give(p, a, 10900), "등록 완료");
    assert.equal(await give(p, b, 601300, 601299), "확인 보류");
    assert.ok(await p.isDisabled("#take"));
    assert.equal(await give(p, b, 601300, 608501), "복귀 완료");
    assert.equal(await give(p, b, 601300, 700000), "감시 종료");
    assert.ok(await p.isDisabled("#take"));
    assert.equal(
      await p.evaluate(() => localStorage.length + sessionStorage.length),
      0,
    );
    await fits();
  },
);
pageTest(
  "append only verified lines, retry and reject wrong base without a stale review",
  async (open) => {
    const shop = await open(),
      p = await open(360);
    await shop.locator("details summary").first().click();
    await shop.setInputFiles("#csv", file(ledger(168), "public.csv"));
    await shop.fill("#skip", "4");
    await shop.click("#publish");
    const delta = await download(shop, "#save");
    const sha = await shop.inputValue("#sha");
    const full = await download(shop, "#lastFile");
    const first = await download(shop, "#firstFile");
    assert.deepEqual(Buffer.concat([first, delta]), full);
    assert.equal(sha, createHash("sha256").update(full).digest("hex"));
    assert.match(await shop.textContent("#quota"), /바이트/);
    await p.check("#consent");
    await p.fill("#cap", "99999");
    assert.equal(await p.isChecked("#consent"), false);
    assert.equal(await give(p, first, 10900), "등록 완료");
    await p.locator("#buyer summary").click();
    assert.equal(await give(p, delta, 601300), "확인 보류");
    await p.fill("#expected", "a".repeat(64));
    assert.equal(await give(p, delta, 601300), "확인 보류");
    await p.fill("#expected", sha);
    assert.equal(await give(p, delta, 601300), "검토 후보 · 99,000원");
    assert.equal(await give(p, Buffer.from("\n"), 601300), "확인 보류");
    assert.ok(await p.isDisabled("#take"));
    assert.equal(await give(p, delta, 601300), "이미 받은 기록 · 99,000원");
    await p.click("#take");
    assert.equal(await give(p, delta, 601300), "이미 받은 기록");
    assert.ok(
      await p.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    await p.click("#reset");
    const other = Buffer.from(first.toString().replace("1000]", "1001]"));
    assert.equal(await give(p, other, 10900), "등록 완료");
    await p.fill("#expected", sha);
    assert.equal(await give(p, delta, 601300), "확인 보류");
    assert.ok(await p.isDisabled("#take"));
  },
);
