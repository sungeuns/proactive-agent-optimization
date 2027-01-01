"use strict";
// Offline request bodies and a conservative correlation check for variant IDs.
// No transport, authentication, metadata validation, cart or subscription.
const ok = (v) => {
  if (!v) throw Error("상품 코드, 상점, 옵션 ID와 묶음 한도를 확인하세요.");
};
const text = (v) =>
  typeof v === "string" &&
  v.length > 0 &&
  v.length <= 256 &&
  v.trim() === v &&
  !/[\x00-\x1f\x7f]/.test(v);
function prepare(groups, catalog, issuer, maxIds) {
  ok(
    Array.isArray(groups) &&
      groups.length <= 10000 &&
      text(issuer) &&
      catalog &&
      catalog.issuer === issuer &&
      Array.isArray(catalog.links) &&
      catalog.links.length <= 10000 &&
      Number.isInteger(maxIds) &&
      maxIds >= 1 &&
      maxIds <= 10000,
  );
  const bySku = new Map(),
    byId = new Set(),
    used = new Set(),
    bodies = [];
  for (const link of catalog.links) {
    ok(
      link &&
        text(link.sku) &&
        text(link.variant) &&
        !bySku.has(link.sku) &&
        !byId.has(link.variant),
    );
    bySku.set(link.sku, link.variant);
    byId.add(link.variant);
  }
  for (const group of groups) {
    ok(Array.isArray(group) && group.length > 0 && group.length <= 10000);
    let ids = [];
    for (const sku of group) {
      ok(text(sku) && bySku.has(sku) && !used.has(sku));
      used.add(sku);
      ids.push(bySku.get(sku));
      if (ids.length === maxIds) {
        bodies.push({ ids });
        ids = [];
      }
    }
    if (ids.length) bodies.push({ ids });
  }
  return bodies;
}
function correlate(request, products) {
  ok(
    request &&
      Array.isArray(request.ids) &&
      request.ids.length > 0 &&
      request.ids.length <= 10000 &&
      new Set(request.ids).size === request.ids.length &&
      Array.from(request.ids).every(text) &&
      Array.isArray(products),
  );
  const mentions = new Map(request.ids.map((id) => [id, []]));
  const seen = new Map();
  for (const p of products) {
    ok(p && Array.isArray(p.variants));
    for (const v of p.variants) {
      ok(v && text(v.id) && (v.inputs === undefined || Array.isArray(v.inputs)));
      seen.set(v.id, 1 + (seen.get(v.id) || 0));
      for (const input of v.inputs || []) {
        ok(input && text(input.id));
        if (mentions.has(input.id))
          mentions.get(input.id).push(v.id === input.id && input.match === "exact");
      }
    }
  }
  const matched = [],
    unresolved = [];
  for (const [id, values] of mentions) {
    (values.length === 1 && values[0] && seen.get(id) === 1 ? matched : unresolved).push(id);
  }
  return { matched, unresolved };
}
module.exports = { prepare, correlate };
if (require.main === module) {
  const sample = require("../examples/stow/variants.json");
  const bodies = prepare([["X00", "X01", "X02"]], sample, "lab", 2);
  console.log(JSON.stringify(bodies));
}
