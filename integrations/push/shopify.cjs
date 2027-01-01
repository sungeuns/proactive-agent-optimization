"use strict";

// A single merchant-owned app. Only the Admin API supplies price and availability.
const { createHash, createHmac, timingSafeEqual } = require("node:crypto");

const VERSION = "2026-10";
const query = `query OfferWatch($id: ID!) {
  shop { myshopifyDomain currencyCode taxesIncluded }
  productVariant(id: $id) {
    id price availableForSale inventoryPolicy
    product { id status updatedAt }
  }
}`;
const decimalId = (s) => typeof s === "string" && /^[1-9][0-9]{0,19}$/.test(s);
const credential = (s) => typeof s === "string" && /^[!-~]{1,4096}$/.test(s);

function seconds(value) {
  if (
    typeof value !== "string" ||
    !/^\d{4}-\d\d-\d\dT(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,9})?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/.test(
      value,
    )
  )
    return NaN;
  const day = value.slice(0, 10);
  if (
    !Number.isFinite(Date.parse(day)) ||
    !new Date(day).toISOString().startsWith(day)
  )
    return NaN;
  return Math.floor(Date.parse(value) / 1000);
}

async function readJson(response) {
  if (response.status !== 200 || response.redirected || !response.body) {
    await response.body?.cancel();
    throw new Error();
  }
  const chunks = [];
  let size = 0;
  for await (const bytes of response.body) {
    size += bytes.length;
    if (size > 65536) throw new Error();
    chunks.push(bytes);
  }
  return JSON.parse(
    new TextDecoder("utf-8", { fatal: true }).decode(Buffer.concat(chunks)),
  );
}

function shopify(env, fetchImpl = globalThis.fetch) {
  const {
    SHOPIFY_SHOP: shop,
    SHOPIFY_PRODUCT_ID: product,
    SHOPIFY_VARIANT_ID: variant,
    SHOPIFY_CLIENT_SECRET: secret,
    SHOPIFY_ACCESS_TOKEN: fixedToken,
    SHOPIFY_CLIENT_ID: clientId,
  } = env;
  if (
    typeof shop !== "string" ||
    !/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.myshopify\.com$/.test(shop) ||
    !decimalId(product) ||
    !decimalId(variant) ||
    !credential(secret) ||
    secret.length < 16 ||
    !!fixedToken === !!clientId ||
    !credential(fixedToken || clientId)
  )
    throw new Error("Invalid Shopify configuration");

  const origin = "https://" + shop;
  const productGid = "gid://shopify/Product/" + product;
  const variantGid = "gid://shopify/ProductVariant/" + variant;
  const identity = ["shopify", shop, product, variant].join(":");
  let latest = 0;

  function accept(headers, raw, now) {
    try {
      const signature = headers["x-shopify-hmac-sha256"];
      if (
        !Buffer.isBuffer(raw) ||
        raw.length > 16384 ||
        typeof signature !== "string" ||
        !/^[a-zA-Z0-9+/]{43}=$/.test(signature)
      )
        throw new Error();
      const expected = createHmac("sha256", secret)
        .update(raw)
        .digest("base64");
      if (
        !timingSafeEqual(Buffer.from(signature), Buffer.from(expected)) ||
        headers["x-shopify-shop-domain"] !== shop ||
        headers["x-shopify-topic"] !== "products/update"
      )
        throw new Error();
      // Keep large numeric IDs intact. Shopify signs the payload, not delivery headers.
      const body = JSON.parse(
        new TextDecoder("utf-8", { fatal: true }).decode(raw),
        (key, value, ctx) =>
          key === "id" && typeof value === "number" ? ctx.source : value,
      );
      const at = seconds(body.updated_at);
      if (
        !decimalId(body.id) ||
        !Number.isSafeInteger(now) ||
        !Number.isFinite(at) ||
        at > now ||
        now - at >= 300 ||
        (Object.hasOwn(body, "admin_graphql_api_id") &&
          body.admin_graphql_api_id !== "gid://shopify/Product/" + body.id)
      )
        throw new Error();
      if (body.id !== product) return null;
      latest = Math.max(latest, at);
      return createHash("sha256").update(raw).digest("hex");
    } catch {
      throw new Error("Shopify event rejected");
    }
  }

  let token;
  let until = 0;
  async function post(path, headers, body) {
    const response = await fetchImpl(origin + path, {
      method: "POST",
      redirect: "error",
      cache: "no-store",
      signal: AbortSignal.timeout(4000),
      headers,
      body,
    });
    if (response.status === 401) until = 0;
    return readJson(response);
  }
  async function accessToken() {
    if (fixedToken) return fixedToken;
    const start = Date.now();
    if (until > start) return token;
    const auth = await post(
      "/admin/oauth/access_token",
      { "Content-Type": "application/x-www-form-urlencoded" },
      new URLSearchParams({
        grant_type: "client_credentials",
        client_id: clientId,
        client_secret: secret,
      }).toString(),
    );
    if (
      !credential(auth.access_token) ||
      !Number.isSafeInteger(auth.expires_in) ||
      auth.expires_in <= 60 ||
      !auth.scope.split(",").includes("read_products")
    )
      throw new Error();
    until = start + (Math.min(auth.expires_in, 86400) - 60) * 1000;
    token = auth.access_token;
    return token;
  }

  async function read(minimum = 0) {
    try {
      if (!Number.isSafeInteger(minimum) || minimum < 0) throw new Error();
      const payload = await post(
        `/admin/api/${VERSION}/graphql.json`,
        {
          "Content-Type": "application/json",
          "X-Shopify-Access-Token": await accessToken(),
        },
        JSON.stringify({ query, variables: { id: variantGid } }),
      );
      if (Object.hasOwn(payload, "errors")) throw new Error();
      const { shop: source, productVariant: item } = payload.data;
      const at = seconds(item.product.updatedAt);
      if (
        source.myshopifyDomain !== shop ||
        source.currencyCode !== "KRW" ||
        source.taxesIncluded !== true ||
        item.id !== variantGid ||
        item.product.id !== productGid ||
        item.product.status !== "ACTIVE" ||
        item.inventoryPolicy !== "DENY" ||
        !Number.isFinite(at) ||
        at < Math.max(latest, minimum) ||
        typeof item.availableForSale !== "boolean" ||
        typeof item.price !== "string" ||
        !/^[1-9][0-9]{0,15}(?:\.0+)?$/.test(item.price) ||
        !Number.isSafeInteger(Number(item.price))
      )
        throw new Error();
      return { price: Number(item.price), stock: item.availableForSale };
    } catch {
      // Never propagate request headers, upstream data or tokens to MCP or logs.
      throw new Error("Shopify quote unavailable");
    }
  }
  return { identity, accept, read, latest: () => latest };
}

module.exports = { shopify };
