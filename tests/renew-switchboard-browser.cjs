"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  os = require("node:os"),
  crypto = require("node:crypto"),
  zlib = require("node:zlib");
const root = path.resolve(__dirname, ".."),
  page = path.join(root, "docs/renew-switchboard.ko.html"),
  html = fs.readFileSync(page, "utf8");
const body = (id) =>
  html
    .split('id="' + id + '"')[1]
    .replace(/^[^>]*>/, "")
    .split("</script>")[0]
    .trim();
const data = JSON.parse(body("data"));
const saved = JSON.parse(
  fs.readFileSync(path.join(root, "results/catch-renew-switchboard.json")),
);
const lead = JSON.parse(
  fs.readFileSync(
    path.join(root, "results/measured/catch-renew-switchboard-guard.json"),
  ),
);
const hash = (b) => crypto.createHash("sha256").update(b).digest("hex");
assert.deepEqual(data.results, saved);
assert.deepEqual(
  data.cost,
  JSON.parse(
    fs.readFileSync(
      path.join(root, "results/catch-renew-switchboard-history.json"),
    ),
  ).comparison.cosmetics,
);
for (const [label, encoded] of Object.entries(data.templates)) {
  const raw = zlib.inflateSync(Buffer.from(encoded, "base64"));
  assert.equal(raw.length, 620 * 170 * 4);
  assert.equal(lead.pixels[hash(raw)], label);
}
const files = {
  kit: ["OfferWatch-Switchboard.zip", "archive"],
  plugin: ["offerwatch-switchboard-woo.zip", "merchant"],
};
for (const [file, id] of Object.values(files)) {
  const zip = Buffer.from(body(id), "base64");
  assert.equal(zip.readUInt32LE(), 0x04034b50);
  assert(html.includes(hash(zip)));
  for (const dir of ["", "artifacts"]) {
    const p = path.join(root, dir, file);
    if (fs.existsSync(p)) assert.deepEqual(fs.readFileSync(p), zip);
  }
}
assert.match(html, /connect-src 'none'/);
console.log(
  "Switchboard: pinned screen labels, downloads, 180 conditions verified",
);
async function run() {
  const { chromium } = require("playwright");
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "ow-switchboard-test-"));
  try {
    const p = await browser.newPage({ locale: "ko-KR" });
    const errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("console", (e) => {
      if (e.type() === "error") errors.push(e.text());
    });
    await p.route(/^https?:/, (r) => {
      errors.push("unexpected request");
      return r.abort();
    });
    await p.goto(require("node:url").pathToFileURL(page).href);
    p.setDefaultTimeout(2600);
    const loc = (k) => p.locator("#" + k);
    for (const width of [320, 360, 390, 490, 768, 791, 882, 1120, 1440]) {
      await p.setViewportSize({ width, height: 900 });
      const bad = await p.evaluate(() =>
        [...document.querySelectorAll("body,section,button,nav")]
          .filter((x) => x.scrollWidth > x.clientWidth + 1)
          .map((x) => x.tagName),
      );
      assert.deepEqual(bad, [], String(width));
      if (process.env.OW_PREVIEW && [390, 1120].includes(width))
        await p.screenshot({
          path: path.join(
            process.env.OW_PREVIEW,
            "switchboard-" + width + ".png",
          ),
          fullPage: true,
        });
    }
    const opts = await p
      .locator("#scene option")
      .evaluateAll((xs) => xs.map((x) => x.value));
    const keys = [];
    for (const edition of ["base", "repeat", "guard"]) {
      await loc(edition).click();
      for (const v of opts) {
        await loc("scene").selectOption(v);
        for (const mode of ["plain", "timed", "shared", "fast", "signal"]) {
          await loc(mode).click();
          keys.push(edition + mode + v);
          const d = data.results[edition].cases[v][mode];
          assert.equal(
            await loc("delay").innerText(),
            d.visible.length ? d.visible[0] + "ms" : "없음",
          );
          assert.equal(await loc("countP").innerText(), d.reads + "회");
          assert.equal(
            await loc("size").innerText(),
            d.bytes.toLocaleString("ko-KR") + " B",
          );
          assert.equal(
            await loc(mode).locator("b").innerText(),
            data.results[edition].main[mode].timely + " / 7",
          );
          assert.equal(await loc("light").isVisible(), !!d.visible.length);
          if (d.visible.length) {
            await p.waitForFunction(
              () =>
                document
                  .querySelector("#screen")
                  .getContext("2d")
                  .getImageData(0, 0, 1, 1).data[3] === 255,
            );
            const bgr = await p.evaluate(() => {
              const src = document
                .getElementById("screen")
                .getContext("2d")
                .getImageData(0, 0, 620, 170).data;
              let raw = "";
              for (let i = 0; i < src.length; i += 4)
                raw += String.fromCharCode(src[i + 2], src[i + 1], src[i], 0);
              return btoa(raw);
            });
            const template = zlib.inflateSync(
              Buffer.from(data.templates[d.label], "base64"),
            );
            for (let i = 3; i < template.length; i += 4) template[i] = 0;
            assert.equal(hash(Buffer.from(bgr, "base64")), hash(template));
          }
        }
      }
    }
    assert.equal(new Set(keys).size, 180);
    let costs = 0;
    for (const span of ["load", "peak"])
      for (const n of ["1", "10", "100"])
        for (const cadence of ["5", "60", "300"])
          for (const profile of ["normal25", "normal", "hourly", "hourly25"]) {
            await p.evaluate(
              (values) => {
                for (const [k, v] of Object.entries(values))
                  document.getElementById(k).value = v;
                document
                  .getElementById("profile")
                  .dispatchEvent(new Event("change"));
              },
              { span, crowd: n, cadence, profile },
            );
            const rows = data.cost[span][n],
              reg = rows[cadence],
              shared = rows[profile];
            const fmt = (v) => v.toLocaleString("ko-KR");
            assert.equal(
              await loc("requests").innerText(),
              fmt(reg.origin) + " → " + fmt(shared.origin) + "회",
            );
            const unit = (v) =>
              v >= 1e9
                ? (v / 1e9).toFixed(2) + " GB"
                : (v / 1e6).toFixed(2) + " MB";
            assert.equal(
              await loc("traffic").innerText(),
              unit(reg.bytes) + " → " + unit(shared.totalBytes),
            );
            costs++;
          }
    assert.equal(costs, 72);
    for (const [key, [file, id]] of Object.entries(files)) {
      const [request] = await Promise.all([
        p.waitForEvent("download"),
        loc(key).click(),
      ]);
      assert.equal(request.suggestedFilename(), file);
      const dest = path.join(dir, file);
      await request.saveAs(dest);
      assert.deepEqual(fs.readFileSync(dest), Buffer.from(body(id), "base64"));
    }
    assert.deepEqual(errors, []);
    console.log(
      "9 widths, all 180 states and 72 cost cases, lossless pixel mapping and both downloads verified",
    );
  } finally {
    await browser.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
}
if (!process.argv.includes("--data-only"))
  run().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
