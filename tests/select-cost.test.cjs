"use strict";
// Exercise the delivered calculator even on machines without a browser.
const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const vm = require("node:vm");
const page = readFileSync(join(__dirname, "../docs/next.ko.html"), "utf8");
const code = page.split("<script>const evidence=")[1].split("</script>")[0];
const data = JSON.parse(code.split(";\n")[0]);
const ui = code.slice(code.indexOf("function packingTransfer()"));
const refs = new Map();
const element = (tag, textContent) => ({
  tag, textContent, children: [],
  append(...nodes) { this.children.push(...nodes); },
  replaceChildren() { this.children = []; },
});
for (const [, key] of page.matchAll(/id="(packing-[a-z-]+)"/g)) {
  refs.set(key, element("div"));
}
const at = (key) => refs.get(key);
const fmt = (n) => n.toLocaleString("ko-KR");
const location = { hash: "#packing-cost" };
const win = { addEventListener(k, fn) { this[k] = fn; } };
at("packing-unit").value = "http_bytes";
at("packing-use").value = "10";
vm.runInNewContext(ui, { $: at, fmt, evidence: data, el: element, window: win, location }, { timeout: 1500 });

test("three measurements and all 101 adoption counts", () => {
  assert.equal(at("packing-cost").open, true);
  for (const [key, a, b, c, d] of [
    ["fixture", 37323, 40060, 30030, 35935],
    ["body", 37601, 40348, 30308, 36223],
    ["http_bytes", 57933, 61994, 50640, 58925],
  ]) {
    at("packing-unit").value = key;
    at("packing-unit").onchange();
    for (let n = 0; n <= 100; n++) {
      at("packing-use").value = String(n);
      at("packing-use").oninput();
      const before = (100 - n) * a + n * b;
      const after = (100 - n) * c + n * d;
      const rows = at("packing-transfer").children.map(row => row.children[1].textContent);
      assert.deepEqual(rows, [before, after, before - after].map(x => fmt(x) + " B"));
      const note = at("packing-savings").textContent;
      assert.ok(note.includes(fmt(100 + 2 * n) + "건"));
      assert.ok(note.includes((100 * (before - after) / before).toFixed(1) + "%"));
    }
  }
});

test("matching setup commands, deep link and both bundled ZIPs", () => {
  location.hash = "#packing-own";
  win.hashchange();
  assert.equal(at("packing-own").open, true);
  for (const variant of ["select", "packing", "select"]) {
    at("packing-plugin").value = variant;
    at("packing-plugin").onchange();
    const value = at("packing-command").textContent;
    assert.equal(value.includes("--select"), variant === "select");
    assert.ok(value.endsWith("< bouquet-watch.json"));
  }
  for (const name of ["Packing", "Bouquet"]) {
    const filename = "OfferWatch-" + name + ".zip";
    const root = join(__dirname, "..");
    const file = require("node:fs").existsSync(join(root, filename))
      ? join(root, filename) : join(root, "artifacts", filename);
    assert.deepEqual(Buffer.from(data[name.toLowerCase()].zip, "base64"), readFileSync(file));
  }
});
