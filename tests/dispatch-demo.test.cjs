"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { demo, cli } = require("../tools/dispatch_demo.cjs");
const document = [
  "rung-1",
  "T",
  ["PrivateMarket", "FirstSale", "KRW", "SampleZone"],
  1,
  10,
  20000,
  [
    ["CupHidden", 9700, 10000],
    ["SpoonHidden", 9801, 10500],
    ["OutHidden", null, null],
  ],
  500,
];
const input = JSON.stringify(document);
const allow = ["profile", "--allow-local"];
async function run(args, text = "", expected = 0) {
  const { status, output } = await cli(args, [Buffer.from(text)]);
  assert.equal(status, expected);
  assert.doesNotMatch(
    output,
    /PrivateMarket|FirstSale|SampleZone|Hidden|9700|9801|10500|rung-1/,
  );
  if (expected) assert.match(output, /^실습 보류 [^\n]+$/);
  return output;
}

test("A shared missed edition, withdrawal, two time windows and independent once-only carts", async () => {
  const result = await demo();
  assert.deepEqual(result.serial, {
    totals: [9999],
    checks: 2,
    unavailable: 0,
  });
  assert.deepEqual(result.prioritized, {
    totals: [9999, 12000],
    checks: 3,
    unavailable: 1,
  });
  assert.deepEqual(result.relaxed, result.prioritized);
  assert.match(await run([]), /6초가 남으면 두 방식 모두 9,999원, 12,000원/);
});

test("Profile explicitly opts in and returns only aggregate, historical, local measurements", async () => {
  assert.match(await run(["--help"]), /profile --allow-local/);
  await run(["profile"], input, 1);
  await run(["profile", "--allow-other"], input, 1);
  const output = await run(allow, input + "\n");
  assert.match(output, /상품 3개 · 가상 등록 128개 · 확인 후보 43개/);
  assert.match(
    output,
    /등록 순서 \d+\.\d{2}ms · 예산에 맞는 상품 우선 \d+\.\d{2}ms/,
  );
  assert.match(output, /메모리 저장/);
  assert.match(
    await run([...allow, "5", "9999"], input + "\r\n"),
    /확인 후보 0개/,
  );
  assert.match(
    await run([...allow, "5", "11000"], input.replace("KRW", "USD")),
    /확인 후보 4개/,
  );
});

test("Reject out-of-range counts, malformed caps and unexpected trailing flags", async () => {
  for (const args of [
    ["0"],
    ["2001"],
    ["1.5"],
    ["1", "0"],
    ["1", "1000000000000"],
    ["1", "10000", "extra"],
  ]) {
    await run([...allow, ...args], input, 1);
  }
});

test("Reject bad wire, excluded formats, impossible or missing dates and extra input privately", async () => {
  for (const text of [
    "",
    input + input,
    input.replace('"T"', '"F"'),
    input.replace(/SpoonHidden/, "cuphidden"),
    input.replace(",1,10,", ",1,0,"),
    input.replace("10000", "9999"),
    input + "\n\n",
    input + "x".repeat(400001),
  ])
    await run(allow, text, 1);
});

test("Do not consume stdin before approval or past the size limit", async () => {
  let chunks = 0;
  function* stream() {
    chunks++;
    yield Buffer.alloc(300000);
    chunks++;
    yield Buffer.alloc(100001);
    chunks++;
    yield Buffer.from(input);
  }
  assert.equal((await cli(["profile"], stream())).status, 1);
  assert.equal(chunks, 0);
  assert.equal((await cli(allow, stream())).status, 1);
  assert.equal(chunks, 2);
});
