"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  os = require("node:os"),
  crypto = require("node:crypto"),
  zlib = require("node:zlib");
const root = path.resolve(__dirname, ".."),
  page = path.join(root, "docs/renew-cartlink.ko.html"),
  html = fs.readFileSync(page, "utf8");
const body = (id) =>
  html
    .split('id="' + id + '"')[1]
    .replace(/^[^>]*>/, "")
    .split("</script>")[0]
    .trim();
const data = JSON.parse(body("data"));
const saved = JSON.parse(
  fs.readFileSync(path.join(root, "results/catch-renew-cartlink.json")),
);
const lead = JSON.parse(
  fs.readFileSync(
    path.join(root, "results/measured/catch-renew-cartlink-lead.json"),
  ),
);
const hash = (b) => crypto.createHash("sha256").update(b).digest("hex");
assert.deepEqual(data.results, {
  ...saved.followup,
  background: saved.hidden.background,
});
for (const [label, encoded] of Object.entries(data.templates)) {
  const raw = zlib.inflateSync(Buffer.from(encoded, "base64"));
  assert.equal(raw.length, 620 * 170 * 4);
  assert.equal(lead.pixels[hash(raw)], label);
}
const files = {
  kit: ["OfferWatch-CartLink.zip", "archive"],
  plugin: ["offerwatch-cartlink-woo.zip", "merchant"],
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
  "CartLink: pinned screen labels, downloads, 18 conditions verified",
);
async function run() {
  const { chromium } = require("playwright");
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "ow-cartlink-test-"));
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
          path: path.join(process.env.OW_PREVIEW, "cartlink-" + width + ".png"),
          fullPage: true,
        });
    }
    const opts = await p
      .locator("option")
      .evaluateAll((xs) => xs.map((x) => x.value));
    const keys = [];
    for (const v of opts) {
      await loc("scene").selectOption(v);
      for (const mode of v.length === 1 ? ["normal", "early"] : [null]) {
        if (mode) await loc(mode).click();
        const key = mode ? (mode === "normal" ? "default" : "early") + v : v;
        keys.push(key);
        const d = data.results[key];
        assert.equal(
          await loc("delay").innerText(),
          d.visible ? d.firstMs + "ms" : "표시 없음",
        );
        assert.equal(await loc("countP").innerText(), d.productReads + "회");
        assert.equal(await loc("countC").innerText(), d.cartReads + "회");
        assert.equal(await loc("light").isVisible(), !!d.visible);
        if (d.visible) {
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
            Buffer.from(data.templates[d.template], "base64"),
          );
          for (let i = 3; i < template.length; i += 4) template[i] = 0;
          assert.equal(hash(Buffer.from(bgr, "base64")), hash(template));
        }
      }
    }
    assert.deepEqual(keys.sort(), Object.keys(data.results).sort());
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
      "9 widths, all 18 states, lossless pixel mapping and both downloads verified",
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
