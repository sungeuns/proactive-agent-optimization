"use strict";
// Invoked with the merchant panel open in the host's offline Playwright page.
async function check(page, assert) {
  const part = (id) => page.locator("#merchant #desk-" + id);
  const text = (id) => part(id).textContent();
  const fits = async () =>
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  const wait = (label) => part("status").filter({ hasText: label }).waitFor();
  const cells = () =>
    part("money")
      .locator("tr")
      .evaluateAll((rows) => rows.map((r) => Array.from(r.cells, (c) => c.textContent)));
  const upload = (id, value) =>
    part(id).setInputFiles({
      name: id + ".json",
      mimeType: "application/json",
      buffer: Buffer.isBuffer(value)
        ? value
        : Buffer.from(typeof value === "string" ? value : JSON.stringify(value)),
    });
  await part("reset").click();
  await wait("예시");
  await fits();
  assert.equal(await part("sku").locator("option").count(), 100);
  assert.equal(await part("sku").inputValue(), "X38");
  assert.equal(await text("gain"), "X38");
  assert.equal(await text("loss"), "X37");
  assert.deepEqual((await cells()).slice(1, 4), [
    ["상품가", "9,738원", "9,738원"],
    ["배송비", "301원", "0원"],
    ["총액", "10,039원", "9,738원"],
  ]);
  await part("loss").locator("button").click();
  assert.equal(await part("sku").inputValue(), "X37");
  assert.deepEqual((await cells())[3], ["총액", "9,737원", "10,038원"]);
  assert.match(await text("why"), /배송 등급/);
  await part("area").selectOption("default");
  assert.equal(await text("summary"), "변경 전 0개 → 변경 후 0개");
  assert.equal(await text("gain"), "없음");
  await part("total").fill("10100");
  assert.equal(await text("summary"), "변경 전 100개 → 변경 후 100개");
  await part("fee").fill("300");
  assert.equal(await text("summary"), "변경 전 0개 → 변경 후 0개");
  await part("fee").fill("301");
  await part("unit").fill("9700");
  assert.equal(await text("summary"), "변경 전 1개 → 변경 후 1개");
  for (const invalid of ["", "1e4", "0", "10000.1", "-1", "10,000", "012", "1000000000000"]) {
    await part("total").fill(invalid);
    assert(await part("comparison").isHidden());
    assert.equal(await part("total").getAttribute("aria-invalid"), "true");
  }
  await part("reset").click();
  const zones = { default: [301, 301, 20000], "04524": [301, 10, 9700] };
  const one = { items: [["ALPHA", "9699", "11000", false]], zones };
  const changed = { items: [["ALPHA", "9700", "11000", false]], zones };
  await upload("before", one);
  await wait("모두 선택");
  assert(await part("work").isHidden());
  await upload("after", changed);
  await wait("선택한 파일");
  assert.equal(await part("area").inputValue(), "04524");
  assert.equal(await part("sku").locator("option").count(), 1);
  assert.deepEqual((await cells())[3], ["총액", "10,000원", "9,700원"]);
  assert.match(await text("why"), /무료배송 기준/);
  await part("total").fill("9999");
  assert.equal(await text("gain"), "ALPHA");
  await upload("after", { items: [["ALPHA", null, null, false]], zones });
  await part("money").filter({ hasText: "대상 아님" }).waitFor();
  assert.deepEqual((await cells())[3], ["총액", "10,000원", "—"]);
  assert.match(await text("why"), /재고/);
  const same = JSON.stringify(one);
  for (const invalid of [
    same.replace("04524", "63122"),
    same.replace("ALPHA", "OTHER"),
    same.replace('"items"', '"items":[],"items"'),
    same.replace('"9699"', "null"),
    { ...one, customer: "private" },
    Buffer.from([255]),
    Buffer.alloc(65537, 32),
  ]) {
    await upload("after", invalid);
    await wait("중단");
    assert(await part("work").isHidden());
    assert.equal(await part("money").locator("tr").count(), 0);
  }
  const items = [
    ["A", "9700", "11000", true],
    ["B", null, null, false],
  ];
  await upload("before", { items, zones });
  await upload("after", { items: items.toReversed(), zones });
  await wait("중단");
  await upload("after", { items, zones });
  await wait("선택한 파일");
  assert.equal(await text("gain"), "없음");
  assert.equal(await text("loss"), "없음");
  const full = Array.from({ length: 100 }, (_, i) => [
    "S" + String(i).padStart(2, "0") + "a".repeat(47),
    "9700",
    "11000",
    true,
  ]);
  await upload("before", { items: full.map(([sku]) => [sku, null, null, false]), zones });
  await upload("after", { items: full, zones });
  await wait("선택한 파일");
  await part("gain").locator("button").nth(99).waitFor();
  assert.equal(await part("gain").locator("button").count(), 100);
  await fits();
  await part("reset").click();
  assert.equal(await part("before").inputValue(), "");
  assert.equal(await part("after").inputValue(), "");
  assert.equal(await part("total").inputValue(), "10000");
  assert.equal(await text("gain"), "X38");
}
module.exports = { check };
