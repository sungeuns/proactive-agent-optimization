"use strict";
const assert = require("node:assert/strict");
const { createHmac, randomBytes } = require("node:crypto");
const { once } = require("node:events");
const { createServer } = require("node:http");
const { mkdtempSync, rmSync } = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const { setTimeout: sleep } = require("node:timers/promises");
const { run, local } = require("./agent.cjs");
const { now } = require("./state.cjs");

async function bind(server) {
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  return server.address().port;
}
const secret = () => randomBytes(24).toString("hex");
async function demo({
  source = "woocommerce",
  rule = source === "resource" ? "state" : "price",
  store,
  host,
  quiet = 1200,
  log = () => {},
} = {}) {
  const node = source === "shopify";
  const resource = source === "resource",
    restock = rule === "restock";
  const controller = new AbortController();
  let monitor;
  const key = secret(),
    token = secret();
  const portServer = createServer();
  const port = await bind(portServer);
  const url = "http://127.0.0.1:" + port + "/webhooks/" + source;
  const state = mkdtempSync(path.join(os.tmpdir(), "ow-"));
  let price = 800000,
    reads = 0,
    stock = !restock,
    revision = 1;
  const history = [];
  let idleReads;
  let real;
  const reader = createServer(async (req, res) => {
    try {
      const headers = JSON.stringify(req.headers);
      assert(!headers.includes("700000") && !headers.includes("ceiling"));
      reads++;
      const chunks = [];
      for await (const chunk of req) chunks.push(chunk);
      res.setHeader("Content-Type", "application/json");
      if (resource) {
        assert.equal(req.method, "GET");
        assert.equal(req.url, "/jobs/build-42");
        assert.equal(req.headers.authorization, "Bearer " + token);
        res.end(
          JSON.stringify({
            subject: "build-42",
            revision,
            status: ["", "queued", "running", "succeeded"][revision],
          }),
        );
      } else if (node) {
        assert.equal(req.method, "POST");
        assert.equal(req.headers["x-shopify-access-token"], token);
        assert.equal(req.url, "/admin/api/2026-10/graphql.json");
        assert.deepEqual(JSON.parse(Buffer.concat(chunks)).variables, {
          id: "gid://shopify/ProductVariant/456",
        });
        res.end(
          JSON.stringify({
            data: {
              shop: {
                myshopifyDomain: "demo.myshopify.com",
                currencyCode: "KRW",
                taxesIncluded: true,
              },
              productVariant: {
                id: "gid://shopify/ProductVariant/456",
                inventoryPolicy: "DENY",
                product: {
                  status: "ACTIVE",
                  id: "gid://shopify/Product/123",
                  updatedAt: new Date().toISOString(),
                },
                price: price + ".00",
                availableForSale: true,
              },
            },
          }),
        );
      } else {
        assert.equal(req.method, "GET");
        assert.equal(req.url, "/wp-json/offerwatch/v1/quote");
        assert.equal(req.headers["x-offerwatch-token"], token);
        if (real) {
          const reply = await fetch(real.url, {
            headers: { "X-OfferWatch-Token": token },
            redirect: "error",
            signal: AbortSignal.timeout(7000),
          });
          assert.equal(reply.status, 200);
          return res.end(Buffer.from(await reply.arrayBuffer()));
        }
        res.end(
          JSON.stringify({ product_id: "123", currency: "KRW", price, stock }),
        );
      }
    } catch {
      res.writeHead(502).end();
    }
  });
  try {
    if (store) {
      real = await store.start({ url, secret: key, token, stock });
      assert.match(
        real.url,
        /^http:\/\/127\.0\.0\.1:\d+\/wp-json\/offerwatch\/v1\/quote$/,
      );
    }
    const env = {
      OW_SOURCE: source,
      OW_RULE: rule,
      OW_STATE_DIR: state,
      OW_PORT: String(port),
      OW_WATCH_ID: "once",
      OW_EXPIRES: String(now() + 120),
      ...(resource
        ? {
            OW_SUBJECT: "build-42",
            OW_TARGET: "succeeded",
            OW_RESOURCE_SECRET: key,
            OW_RESOURCE_READ_TOKEN: token,
            OW_RESOURCE_URL: "https://jobs.invalid/jobs/build-42",
          }
        : {
            OW_MERCHANT: "demo",
            OW_SKU: "Q",
            OW_DELIVERY_KRW: "0",
            ...(restock ? {} : { OW_CEILING: "700000" }),
            ...(node
              ? {
                  SHOPIFY_SHOP: "demo.myshopify.com",
                  SHOPIFY_PRODUCT_ID: "123",
                  SHOPIFY_VARIANT_ID: "456",
                  SHOPIFY_CLIENT_SECRET: key,
                  SHOPIFY_ACCESS_TOKEN: token,
                }
              : {
                  OW_WOO_PRODUCT_ID: real?.product_id ?? "123",
                  OW_WOO_QUOTE_URL:
                    "https://shop.invalid/wp-json/offerwatch/v1/quote",
                  OW_WOO_SECRET: key,
                  OW_WOO_READ_TOKEN: token,
                }),
          }),
      ...host?.env,
    };
    const readerPort = await bind(reader);
    async function change(n) {
      revision++;
      if (restock && revision === 3) stock = true;
      else price = n;
      if (real) return store.update(restock && stock ? { stock } : { price });
      const index = n === 700001 ? 1 : 2;
      const raw = JSON.stringify(
        resource
          ? { subject: "build-42", revision, timestamp: now() }
          : node
            ? {
                id: 123,
                updated_at: new Date(
                  Date.now() - 2000 + index * 500,
                ).toISOString(),
              }
            : {
                product_id: "123",
                event_id: "post-" + index,
                timestamp: now(),
              },
      );
      const mac = createHmac("sha256", key)
        .update(raw)
        .digest(node ? "base64" : "hex");
      const signature = resource
        ? { "X-Agent-Signature": mac }
        : node
          ? {
              "X-Shopify-Shop-Domain": "demo.myshopify.com",
              "X-Shopify-Topic": "products/update",
              "X-Shopify-Hmac-Sha256": mac,
            }
          : { "X-OfferWatch-Signature": mac };
      const post = async (body) =>
        (
          await fetch(url, {
            method: "POST",
            headers: { "Content-Type": "application/json", ...signature },
            body,
            signal: AbortSignal.timeout(4000),
          })
        ).status;
      assert.equal(await post(raw + " "), 401);
      assert.equal(await post(raw), 202);
      if (index === 1) assert.equal(await post(raw), 202);
    }
    let ready, high;
    const waiting = new Promise((resolve) => (ready = resolve));
    const observed = new Promise((resolve) => (high = resolve));
    await new Promise((resolve) => portServer.close(resolve));
    monitor = run(env, {
      signal: controller.signal,
      entry: path.join(__dirname, "lab-server.cjs"),
      labEnv: { OW_LAB_PORT: String(readerPort) },
      report(m) {
        history.push(m);
        log(m);
        if (m.kind === "ready") ready();
        if (m.kind === "observation") high();
      },
    });
    async function until(expected) {
      let timer;
      try {
        await Promise.race([
          expected,
          monitor.then(() => {
            throw Error("Early disconnect");
          }),
          new Promise(
            (_, reject) =>
              (timer = setTimeout(
                () => reject(Error("Push timed out")),
                20000,
              )),
          ),
        ]);
      } finally {
        clearTimeout(timer);
      }
    }
    await until(waiting);
    const initial = reads;
    assert.equal(initial, 1);
    await sleep(quiet);
    idleReads = reads - initial;
    assert.equal(idleReads, 0);
    await change(700001);
    await until(observed);
    assert.equal(
      history.find((m) => m.kind === "observation").reason,
      resource ? "other-state" : restock ? "sold-out" : "over-budget",
    );
    assert.equal(reads, 2);
    await change(700000);
    const stats = await Promise.race([
      monitor,
      sleep(20000, null, { signal: controller.signal, ref: false }).then(() => {
        throw Error("Final alert timed out");
      }),
    ]);
    assert.deepEqual(stats, { streams: 1, polls: 0, reads: 3 });
    assert.equal(reads, 3);
    const alerts = history.filter((m) => m.kind === "alert");
    assert.equal(alerts.length, 1);
    const inbox = local("inbox", env);
    assert.equal(inbox.status, "completed");
    if (resource) {
      assert.equal(inbox.receipt.status, "succeeded");
      assert.equal(alerts[0].subject, "build-42");
    } else {
      assert.equal(alerts[0].total, restock ? 700001 : 700000);
      assert.equal(inbox.receipt.total, alerts[0].total);
    }
    assert.equal(alerts[0].rule ?? "price", rule);
    if (host)
      assert.equal(history.find((m) => m.kind === "host")?.admitted, true);
    return {
      source,
      rule,
      fixture: !real,
      delivery: "push",
      idle_ms: quiet,
      idle_reads: idleReads,
      baseline_reads: initial,
      change_reads: reads - initial,
      ...stats,
      alerts: alerts.length,
      alert: alerts[0],
    };
  } finally {
    controller.abort();
    await monitor?.catch(() => {});
    reader.close();
    reader.closeAllConnections();
    if (portServer.listening) portServer.close();
    rmSync(state, { recursive: true, force: true });
  }
}
if (require.main === module)
  (async () => {
    for (const [source, rule] of [
      ["resource", "state"],
      ["woocommerce", "price"],
      ["woocommerce", "restock"],
      ["shopify", "price"],
    ])
      console.log(
        JSON.stringify(
          await demo({
            source,
            rule,
            log: (m) => console.log(JSON.stringify(m)),
          }),
        ),
      );
  })().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
module.exports = { demo };
