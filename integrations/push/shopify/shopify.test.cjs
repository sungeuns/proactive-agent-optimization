"use strict";

const assert = require("node:assert/strict");
const { createHmac } = require("node:crypto");
const { test } = require("node:test");
const { shopify } = require("../shopify.cjs");

const env = {
  SHOPIFY_SHOP: "fixture.myshopify.com",
  SHOPIFY_PRODUCT_ID: "123",
  SHOPIFY_VARIANT_ID: "456",
  SHOPIFY_CLIENT_SECRET: "test_secret_only_".repeat(2),
  SHOPIFY_ACCESS_TOKEN: "test_admin_token",
};
const at = "2030-01-01T00:00:00Z";
const now = 1893456000;
const body = {
  id: 123,
  admin_graphql_api_id: "gid://shopify/Product/123",
  updated_at: at,
};
function signed(payload = body) {
  const raw = Buffer.isBuffer(payload)
    ? payload
    : Buffer.from(JSON.stringify(payload));
  return [
    {
      "x-shopify-hmac-sha256": createHmac("sha256", env.SHOPIFY_CLIENT_SECRET)
        .update(raw)
        .digest("base64"),
      "x-shopify-topic": "products/update",
      "x-shopify-shop-domain": env.SHOPIFY_SHOP,
    },
    raw,
    now,
  ];
}
function response() {
  return {
    data: {
      shop: {
        myshopifyDomain: env.SHOPIFY_SHOP,
        currencyCode: "KRW",
        taxesIncluded: true,
      },
      productVariant: {
        id: "gid://shopify/ProductVariant/456",
        price: "700000.00",
        inventoryPolicy: "DENY",
        availableForSale: true,
        product: {
          id: body.admin_graphql_api_id,
          status: "ACTIVE",
          updatedAt: at,
        },
      },
    },
  };
}

test("Shopify invalidations require the signed original body and fixed shop", () => {
  const { accept, identity } = shopify(env);
  assert.equal(identity, "shopify:fixture.myshopify.com:123:456");
  const [h, b] = signed();
  const key = accept(h, b, now);
  assert.match(key, /^[0-9a-f]{64}$/);
  assert.equal(
    accept({ ...h, "x-shopify-webhook-id": "replacement" }, b, now + 299),
    key,
  );
  for (const bad of [
    { ...h, "x-shopify-topic": "products/delete" },
    { ...h, "x-shopify-shop-domain": "other.myshopify.com" },
    { ...h, "x-shopify-hmac-sha256": "broken" },
    { ...h, "x-shopify-hmac-sha256": Buffer.alloc(32).toString("base64") },
    {},
  ])
    assert.throws(() => accept(bad, b, now), /event rejected/);
  assert.throws(() => accept(h, Buffer.concat([b, Buffer.from(" ")]), now));
  assert.throws(() =>
    accept({ ...h, "x-shopify-triggered-at": at }, b, now + 300),
  );
  assert.throws(() => accept(h, b, now - 1));
  assert.equal(accept(...signed({ id: 321, updated_at: at })), null);
  assert.ok(
    accept(...signed({ ...body, updated_at: "2030-01-01T09:00:00+09:00" })),
  );
  for (const bad of [
    { ...body, admin_graphql_api_id: "gid://shopify/Product/999" },
    { ...body, updated_at: "2030-02-30T00:00:00Z" },
    { ...body, updated_at: "invalid" },
    { ...body, updated_at: undefined },
    Buffer.from("{"),
    Buffer.alloc(16385),
    Buffer.from([0xc3]),
  ])
    assert.throws(() => accept(...signed(bad)));
});

test("Shopify preserves numeric IDs beyond JS safe integer precision", () => {
  const { accept } = shopify({
    ...env,
    SHOPIFY_PRODUCT_ID: "999999999999999999",
  });
  const raw = Buffer.from(
    '{"id":999999999999999999,"updated_at":"2030-01-01T00:00:00Z"}',
  );
  assert.ok(accept(...signed(raw)));
  assert.equal(
    accept(...signed({ id: "999999999999999998", updated_at: at })),
    null,
  );
});

test("A verified product update only invalidates. Scoped GraphQL supplies the price.", async () => {
  const calls = [];
  const data = response();
  const adapter = shopify(env, async (url, init) => {
    calls.push({ url, init });
    return Response.json(data);
  });
  adapter.accept(
    ...signed({
      ...body,
      variants: [{ id: 456, price: "1" }],
      url: "https://ignored.invalid",
    }),
  );
  assert.equal(calls.length, 0);
  assert.deepEqual(await adapter.read(), { price: 700000, stock: true });
  const [{ url, init }] = calls;
  assert.equal(
    url,
    "https://fixture.myshopify.com/admin/api/2026-10/graphql.json",
  );
  assert.equal(init.redirect, "error");
  assert.equal(init.cache, "no-store");
  assert.equal(init.method, "POST");
  assert.ok(init.signal instanceof AbortSignal);
  assert.equal(
    init.headers["X-Shopify-Access-Token"],
    env.SHOPIFY_ACCESS_TOKEN,
  );
  assert.deepEqual(JSON.parse(init.body).variables, {
    id: data.data.productVariant.id,
  });
  data.data.productVariant.availableForSale = false;
  assert.deepEqual(await adapter.read(), { price: 700000, stock: false });
  adapter.accept(
    ...signed({ ...body, updated_at: "2030-01-01T00:00:01Z" }).slice(0, 2),
    now + 1,
  );
  adapter.accept(...signed(body));
  await assert.rejects(adapter.read(), /quote unavailable/);
  const afterRestart = shopify(env, async () => Response.json(data));
  assert.equal(adapter.latest(), now + 1);
  assert.equal(afterRestart.latest(), 0);
  await assert.rejects(
    afterRestart.read(adapter.latest()),
    /quote unavailable/,
  );
  data.data.productVariant.product.updatedAt = "2030-01-01T00:00:01Z";
  assert.deepEqual(await afterRestart.read(adapter.latest()), {
    price: 700000,
    stock: false,
  });
});

test("Unknown terms, price precision, stale scope and errors cannot yield a quote", async () => {
  const bad = [];
  for (const change of [
    { id: "gid://shopify/ProductVariant/789" },
    { inventoryPolicy: "CONTINUE" },
    { availableForSale: null },
    { product: { ...response().data.productVariant.product, id: "wrong" } },
    { product: { ...response().data.productVariant.product, status: "DRAFT" } },
    ...["0", "700000.5", "1e4", "-100", "9007199254740992", 700000, null].map(
      (price) => ({ price }),
    ),
  ]) {
    const r = response();
    Object.assign(r.data.productVariant, change);
    bad.push(r);
  }
  for (const change of [
    { currencyCode: "USD" },
    { myshopifyDomain: "other.myshopify.com" },
    { taxesIncluded: false },
  ]) {
    const r = response();
    Object.assign(r.data.shop, change);
    bad.push(r);
  }
  bad.push(
    { data: null },
    { ...response(), errors: [{ message: "private detail" }] },
  );
  for (const fetch of [
    ...bad.map((payload) => async () => Response.json(payload)),
    async () => new Response("x".repeat(65537)),
    async () => Response.json(response(), { status: 429 }),
    async () => {
      throw new Error(env.SHOPIFY_ACCESS_TOKEN);
    },
  ])
    await assert.rejects(shopify(env, fetch).read(), {
      message: "Shopify quote unavailable",
    });
});

test("Credential exchange on demand for a store in the app owner's organization", async () => {
  const conf = {
    ...env,
    SHOPIFY_ACCESS_TOKEN: undefined,
    SHOPIFY_CLIENT_ID: "client",
  };
  let grants = 0;
  const adapter = shopify(conf, async (url, init) => {
    if (url === "https://fixture.myshopify.com/admin/oauth/access_token") {
      grants++;
      assert.deepEqual(Object.fromEntries(new URLSearchParams(init.body)), {
        grant_type: "client_credentials",
        client_id: "client",
        client_secret: conf.SHOPIFY_CLIENT_SECRET,
      });
      return Response.json({
        access_token: "temporary",
        expires_in: 86399,
        scope: "read_products",
      });
    }
    assert.equal(init.headers["X-Shopify-Access-Token"], "temporary");
    return Response.json(response());
  });
  assert.equal(grants, 0);
  await adapter.read();
  await adapter.read();
  assert.equal(grants, 1);
  await assert.rejects(
    shopify(conf, async () =>
      Response.json({
        access_token: "bad",
        expires_in: 86399,
        scope: "read_orders",
      }),
    ).read(),
  );
});

test("Only a pinned single-store domain and explicit credentials are accepted", () => {
  for (const edit of [
    { SHOPIFY_ACCESS_TOKEN: "" },
    { SHOPIFY_CLIENT_ID: "also-set" },
    { SHOPIFY_CLIENT_SECRET: "" },
    { SHOPIFY_PRODUCT_ID: "0123" },
    { SHOPIFY_VARIANT_ID: "456?x=1" },
    ...[
      "https://shop.myshopify.com",
      "shop.myshopify.com/path",
      "shop.myshopify.com.test",
      "localhost",
      "a@b.myshopify.com",
      "shop.myshopify.com:443",
    ].map((SHOPIFY_SHOP) => ({ SHOPIFY_SHOP })),
  ])
    assert.throws(() => shopify({ ...env, ...edit }), /configuration/);
});
