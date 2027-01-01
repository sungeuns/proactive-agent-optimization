"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { test } = require("node:test");
const vm = require("node:vm");
const { parse } = require("../tools/catch-proof-naver.js");

function item(originProductNo = 123, channelProductNo = 456, overrides = {}) {
  return {
    originProductNo,
    channelProductNo,
    channelServiceType: "STOREFARM",
    statusType: "SALE",
    channelProductDisplayStatusType: "ON",
    salePrice: 30000,
    discountedPrice: 28000,
    stockQuantity: 3,
    deliveryFee: 3000,
    ...overrides,
  };
}

function page(...contents) {
  return {
    page: 1,
    size: 50,
    first: true,
    last: true,
    totalPages: 1,
    totalElements: contents.length,
    contents,
  };
}

function single(overrides = {}, origin = 123) {
  return page({
    originProductNo: origin,
    channelProducts: [item(origin, 456, overrides)],
  });
}

const read = (object) => parse(JSON.stringify(object));
const accepted = ["456", "28000", "STOREFARM/123/456/-/3000"];

test("the published three-observation exercise uses matching channel terms", () => {
  const guide = readFileSync(
    require.resolve("../research/catch-proof-naver.ko.md"),
    "utf8",
  );
  const sample = guide.split("```json")[1].split("```")[0];
  assert.deepEqual(parse(sample).products, [accepted]);
  for (const amount of [30000, 28000, 29000]) {
    const next = JSON.parse(sample);
    next.contents[0].channelProducts[0].discountedPrice = amount;
    assert.deepEqual(read(next).products, [
      ["456", String(amount), accepted[2]],
    ]);
  }
});

test("one observation uses the stated discounted item price, including a non-discounted listing", () => {
  assert.deepEqual(read(single()), { total: 1, products: [accepted] });
  const listed = single({
    salePrice: 21000,
    discountedPrice: 21000,
    mobileDiscountedPrice: 21000,
    deliveryFee: 0,
    deliveryAttributeType: "NORMAL",
    modelId: 567,
    managerPurchasePoint: 5,
    regularCustomerPoint: 10,
    returnFee: 3000,
    name: '임의 상품 \\"salePrice\\":0 [] {}',
    sellerTags: [{ text: "여름" }],
    brandName: "예시",
    manufacturerName: "예시",
    modelName: "예시",
    modifiedDate: "2026-12-10T11:15:00+09:00",
  });
  listed.sort = {
    sorted: true,
    fields: [{ name: "productNo", direction: "DESC" }],
  };
  assert.deepEqual(parse("\uFEFF" + JSON.stringify(listed, null, 2)), {
    total: 1,
    products: [["456", "21000", "STOREFARM/123/456/NORMAL/0/567"]],
  });
});

test("the browser and Node readers agree without storage, console or network access", () => {
  const source = readFileSync(
    require.resolve("../tools/catch-proof-naver.js"),
    "utf8",
  );
  const context = { console: undefined };
  vm.runInNewContext(source, context);
  const input = JSON.stringify(
    single({
      sellerManagementCode: "SECRET",
      name: "SECRET",
      representativeImage: { url: "SECRET" },
    }),
  );
  const browser = context.CatchProofNaver.parse;
  assert.deepEqual(structuredClone(browser(input)), parse(input));
  assert.equal(JSON.stringify(browser(input)).includes("SECRET"), false);
  for (const readText of [parse, browser]) {
    for (const invalid of [
      '{"SECRET": unquoted}',
      '{"SECRET":"x"}',
      input + "SECRET",
    ]) {
      assert.throws(
        () => readText(invalid),
        (error) => error.name === "Error" && !String(error).includes("SECRET"),
      );
    }
  }
});

test("total counts all channels even if some origins have no comparable price", () => {
  const result = read(
    page(
      {
        originProductNo: 123,
        channelProducts: [
          item(),
          item(123, 789, { channelServiceType: "WINDOW" }),
        ],
      },
      {
        originProductNo: 124,
        channelProducts: [item(124, 457, { statusType: "DELETE" })],
      },
      {
        originProductNo: 125,
        groupProductNo: 1,
        channelProducts: [item(125, 458)],
      },
    ),
  );
  assert.deepEqual(result, { total: 4, products: [accepted] });
});

test("incomplete or ambiguous pages never contribute partial observations", () => {
  for (const patch of [
    { page: 2 },
    { page: 0 },
    { page: "1" },
    { page: undefined },
    { totalPages: 2 },
    { totalPages: undefined },
    { first: false },
    { last: false },
    { last: undefined },
    { first: "true" },
    { totalElements: 2 },
    { size: 501 },
    { size: "50" },
    { size: 0 },
    { contents: [] },
    { contents: {} },
    { contents: [null] },
    { contents: [{ originProductNo: 123, channelProducts: [] }] },
    { nextPage: 2 },
    { code: "BAD_REQUEST" },
  ])
    assert.throws(() => read({ ...single(), ...patch }), /네이버/);
  for (const data of [
    page(),
    [],
    null,
    {},
    true,
    1,
    "abc",
    single().contents,
  ]) {
    assert.throws(() => read(data), /네이버/);
  }
  for (const data of [single(), null, "", " ".repeat(8 * 1024 * 1024 + 1)]) {
    assert.throws(() => parse(data), /네이버/);
  }
});

test("origin and channel identity are mandatory and unique even on held rows", () => {
  const origin = single().contents[0];
  for (const bad of [
    single({ originProductNo: 124 }),
    single({ originProductNo: undefined }),
    single({ originProductNo: "123" }),
    single({ channelProductNo: "456" }),
    single({ channelProductNo: 0 }),
    single({ channelProductNo: undefined }),
    single({}, 0),
    single({}, Number.MAX_SAFE_INTEGER + 1),
    page(origin, { originProductNo: 123, channelProducts: [item(123, 457)] }),
    page(origin, { originProductNo: 124, channelProducts: [item(124, 456)] }),
    page({
      originProductNo: 123,
      channelProducts: [item(), item(123, 456, { stockQuantity: 0 })],
    }),
    page({ originProductNo: 123, channelProducts: [null] }),
  ])
    assert.throws(() => read(bad), /네이버/);
  const valid = single({ channelProductNo: Number.MAX_SAFE_INTEGER });
  assert.equal(read(valid).products[0][0], String(Number.MAX_SAFE_INTEGER));
});

test("rounded numbers and duplicate keys, including escaped aliases, fail closed", () => {
  const valid = JSON.stringify(single());
  for (const replacement of [
    '"salePrice":39999,"salePrice":30000',
    '"sale\\u0050rice":39999, "salePrice":30000',
    '"salePrice":30000.00000000000000001',
    '"salePrice":3e4',
    '"salePrice":-0',
    '"salePrice":1e9000',
  ])
    assert.throws(
      () => parse(valid.replace('"salePrice":30000', replacement)),
      /네이버/,
    );
  assert.throws(
    () => parse(valid.replace('"page":1', '"page":2,"page":1')),
    /네이버/,
  );
  assert.throws(
    () =>
      parse(
        valid.replace(
          '"channelProductNo":456',
          '"channelProductNo":456.000000000000001',
        ),
      ),
    /네이버/,
  );
});

test("keep uncertain item, discount and delivery conditions out of comparisons", () => {
  for (const patch of [
    { statusType: "OUTOFSTOCK" },
    { channelProductDisplayStatusType: "WAIT" },
    { channelServiceType: "AFFILIATE" },
    { channelServiceType: undefined },
    { stockQuantity: undefined },
    { stockQuantity: 0 },
    { stockQuantity: 100000000 },
    { discountedPrice: undefined },
    { discountedPrice: null },
    { discountedPrice: 0 },
    { discountedPrice: 30001 },
    { discountedPrice: "28000" },
    { salePrice: undefined },
    { salePrice: 999999991 },
    { mobileDiscountedPrice: 20000 },
    { multiPurchaseDiscount: 1000 },
    { deliveryFee: undefined },
    { deliveryFee: null },
    { deliveryFee: "0" },
    { deliveryFee: 100001 },
    { deliveryAttributeType: "PICKUP" },
    { groupProductNo: 8 },
    { injectProductNo: 1 },
    { modelId: "23" },
    { optionPrice: 500 },
    { membershipRequired: true },
    { currency: "USD" },
  ])
    assert.deepEqual(read(single(patch)), { total: 1, products: [] });
});

test("stable comparison identity ignores price and update time but guards a change in terms", () => {
  const identity = (object) => read(object).products[0][2];
  assert.equal(
    identity(
      single({
        discountedPrice: 19000,
        stockQuantity: 2,
        modifiedDate: "2026-12-15T09:00+09:00",
      }),
    ),
    accepted[2],
  );
  for (const changed of [
    single({}, 124),
    single({ channelProductNo: 999 }),
    single({ modelId: 99 }),
    single({ deliveryFee: 0 }),
    single({ deliveryAttributeType: "NORMAL" }),
  ])
    assert.notEqual(identity(changed), accepted[2]);
});

test("a full 500-origin page is accepted and a truncated page is rejected", () => {
  const data = page(
    ...Array.from({ length: 500 }, (_, i) => ({
      originProductNo: i + 1,
      channelProducts: [item(i + 1, 1000 + i)],
    })),
  );
  data.size = 500;
  assert.equal(read(data).products.length, 500);
  data.contents.pop();
  assert.throws(() => read(data), /네이버/);
});
