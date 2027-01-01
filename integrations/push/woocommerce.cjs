"use strict";
const { createHmac, timingSafeEqual } = require("node:crypto");
const { requireValue, number, token } = require("./state.cjs");

function woocommerce(env, fetchImpl = fetch) {
  const url = new URL(env.OW_WOO_QUOTE_URL);
  const product = env.OW_WOO_PRODUCT_ID;
  const key = env.OW_WOO_SECRET,
    auth = env.OW_WOO_READ_TOKEN;
  requireValue(
    url.protocol === "https:" &&
      !url.username &&
      !url.password &&
      !url.search &&
      !url.hash &&
      url.pathname.endsWith("/wp-json/offerwatch/v1/quote"),
  );
  number(product);
  for (const value of [key, auth])
    requireValue(typeof value === "string" && /^[!-~]{32,256}$/.test(value));
  requireValue(key !== auth);
  return {
    identity: url.href + "#" + product,
    accept(headers, raw, clock) {
      const signature = headers["x-offerwatch-signature"];
      requireValue(
        typeof signature === "string" &&
          /^[a-f0-9]{64}$/.test(signature) &&
          timingSafeEqual(
            createHmac("sha256", key).update(raw).digest(),
            Buffer.from(signature, "hex"),
          ),
      );
      const event = JSON.parse(
        new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(raw),
      );
      requireValue(
        Object.keys(event).sort().join(",") ===
          "event_id,product_id,timestamp" &&
          Number.isSafeInteger(event.timestamp) &&
          event.timestamp <= clock &&
          clock - event.timestamp < 300,
      );
      const id = token(event.event_id);
      return event.product_id === product ? id : null;
    },
    async read() {
      const response = await fetchImpl(url.href, {
        headers: { "X-OfferWatch-Token": auth, "Cache-Control": "no-cache" },
        signal: AbortSignal.timeout(8000),
        redirect: "error",
      });
      requireValue(
        response.status === 200 &&
          /^application\/json\b/i.test(
            response.headers.get("content-type") || "",
          ),
      );
      const parts = [];
      let size = 0;
      for await (const chunk of response.body) {
        size += chunk.length;
        requireValue(size <= 16384);
        parts.push(chunk);
      }
      const q = JSON.parse(Buffer.concat(parts).toString("utf8"));
      requireValue(
        q.product_id === product &&
          q.currency === "KRW" &&
          typeof q.stock === "boolean" &&
          Number.isSafeInteger(q.price) &&
          q.price > 0,
      );
      return { price: q.price, stock: q.stock };
    },
  };
}
module.exports = { woocommerce };
