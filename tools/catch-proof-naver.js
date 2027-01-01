// Local snapshot reader for Naver Commerce POST /v1/products/search.
(() => {
  "use strict";

  const pageFields = new Set([
    "contents",
    "page",
    "size",
    "totalElements",
    "totalPages",
    "sort",
    "first",
    "last",
  ]);
  const originFields = new Set([
    "originProductNo",
    "groupProductNo",
    "channelProducts",
  ]);
  // Unknown channel fields might describe a new condition on the price.
  const channelFields = new Set([
    "groupProductNo",
    "originProductNo",
    "channelProductNo",
    "channelServiceType",
    "injectProductNo",
    "categoryId",
    "name",
    "sellerManagementCode",
    "statusType",
    "channelProductDisplayStatusType",
    "salePrice",
    "discountedPrice",
    "mobileDiscountedPrice",
    "stockQuantity",
    "knowledgeShoppingProductRegistration",
    "deliveryAttributeType",
    "deliveryFee",
    "returnFee",
    "exchangeFee",
    "multiPurchaseDiscount",
    "multiPurchaseDiscountUnitType",
    "sellerPurchasePoint",
    "sellerPurchasePointUnitType",
    "managerPurchasePoint",
    "textReviewPoint",
    "photoVideoReviewPoint",
    "regularCustomerPoint",
    "superDangolYn",
    "freeInterest",
    "gift",
    "saleStartDate",
    "saleEndDate",
    "wholeCategoryName",
    "wholeCategoryId",
    "representativeImage",
    "modelId",
    "modelName",
    "brandName",
    "manufacturerName",
    "sellerTags",
    "regDate",
    "modifiedDate",
  ]);

  function reject() {
    throw new Error(
      "네이버 상품 목록의 완전한 한 페이지와 중복 없는 상품번호를 확인하세요.",
    );
  }

  function decode(text) {
    if (typeof text !== "string" || text.length > 8 * 1024 * 1024) reject();
    let page;
    try {
      page = JSON.parse(text.replace(/^\uFEFF/, ""));
    } catch {
      // Native syntax errors can quote source data.
      reject();
    }
    // JSON.parse accepts repeated keys and can round prices and int64 IDs.
    // Scan the already validated JSON, skipping strings unless they are keys.
    const scopes = [];
    const tokens = /("(?:[^"\\]|\\.)*")(\s*:)?|[{}[\]]|-?\d[\d.eE+-]*/g;
    for (const [token, string, colon] of text.matchAll(tokens)) {
      if (colon) {
        const keys = scopes.at(-1);
        const key = JSON.parse(string);
        if (keys.has(key)) reject();
        keys.add(key);
      } else if (token === "{") {
        if (scopes.length >= 16) reject();
        scopes.push(new Set());
      } else if (token === "}") {
        scopes.pop();
      } else if (!string && token !== "[" && token !== "]") {
        if (
          !/^(0|[1-9]\d*)$/.test(token) ||
          !Number.isSafeInteger(Number(token))
        )
          reject();
      }
    }
    return page;
  }

  function record(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
  }

  function positive(value, max = Number.MAX_SAFE_INTEGER) {
    return Number.isSafeInteger(value) && value >= 1 && value <= max;
  }

  function eligible(origin, item) {
    return (
      Object.keys(item).every((key) => channelFields.has(key)) &&
      origin.groupProductNo === undefined &&
      item.groupProductNo === undefined &&
      item.injectProductNo === undefined &&
      (item.modelId === undefined || positive(item.modelId)) &&
      item.channelServiceType === "STOREFARM" &&
      item.statusType === "SALE" &&
      item.channelProductDisplayStatusType === "ON" &&
      positive(item.stockQuantity, 99999999) &&
      positive(item.salePrice, 999999990) &&
      positive(item.discountedPrice, item.salePrice) &&
      (item.mobileDiscountedPrice === undefined ||
        item.mobileDiscountedPrice === item.discountedPrice) &&
      (item.multiPurchaseDiscount === undefined ||
        item.multiPurchaseDiscount === 0) &&
      (item.deliveryAttributeType === undefined ||
        item.deliveryAttributeType === "NORMAL") &&
      (item.deliveryFee === 0 || positive(item.deliveryFee, 100000))
    );
  }

  function parse(text) {
    const page = decode(text);
    if (
      !record(page) ||
      !Object.keys(page).every((key) => pageFields.has(key)) ||
      page.page !== 1 ||
      page.totalPages !== 1 ||
      page.first !== true ||
      page.last !== true ||
      !positive(page.size, 500) ||
      !positive(page.totalElements, page.size) ||
      !Array.isArray(page.contents) ||
      page.contents.length !== page.totalElements
    )
      reject();

    const origins = new Set();
    const channels = new Set();
    const products = [];
    for (const origin of page.contents) {
      if (
        !record(origin) ||
        !Object.keys(origin).every((key) => originFields.has(key)) ||
        !positive(origin.originProductNo) ||
        origins.has(origin.originProductNo) ||
        !Array.isArray(origin.channelProducts) ||
        !origin.channelProducts.length
      )
        reject();
      origins.add(origin.originProductNo);
      for (const item of origin.channelProducts) {
        if (
          !record(item) ||
          item.originProductNo !== origin.originProductNo ||
          !positive(item.channelProductNo) ||
          channels.has(item.channelProductNo)
        )
          reject();
        channels.add(item.channelProductNo);
        if (!eligible(origin, item)) continue;
        const id = String(item.channelProductNo);
        // The base fee is a comparison guard, never a checkout quote.
        const identity = [
          "STOREFARM",
          origin.originProductNo,
          id,
          item.deliveryAttributeType ?? "-",
          item.deliveryFee,
          ...(item.modelId === undefined ? [] : [item.modelId]),
        ].join("/");
        products.push([id, String(item.discountedPrice), identity]);
      }
    }
    return { total: channels.size, products };
  }

  const api = { parse };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else globalThis.CatchProofNaver = api;
})();
