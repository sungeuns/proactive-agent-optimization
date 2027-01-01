# A seller can suggest when to check again

An upcoming offer can help a host choose a time for an already authorized read. The [local reader](../docs/window.js) returns only the start and end of that interval. It cannot grant permission, start a timer, verify stock or publish an alert.

## Seller agreement

Use an explicitly approved merchant source whose operator confirms that the dates belong to a single unconditional public offer for this exact variant, currency and market. The host supplies the source identity, market and observation clock. An arbitrary page can imitate the same JSON and cannot establish that trust. The local convention includes the start and excludes the end.

An illustrative seller record follows. The reader uses the dates only.

~~~json
{
  "@context": "https://schema.org",
  "@type": "Product",
  "sku": "A",
  "offers": {
    "@type": "Offer",
    "priceCurrency": "USD",
    "validFrom": "2030-01-01T09:00:00+09:00",
    "validThrough": "2030-01-01T09:15:00+09:00"
  }
}
~~~

Schema.org describes [validFrom](https://schema.org/validFrom) and [validThrough](https://schema.org/validThrough) for several types. This experiment accepts both timestamps on the same direct Offer only. It excludes [availabilityStarts](https://schema.org/availabilityStarts), which concerns product availability. Google’s [sale duration examples](https://developers.google.com/search/docs/appearance/structured-data/merchant-listing#sale-duration) also show price specifications. Those richer shapes fall outside this experiment. This example provides no assessment of search eligibility.

## Interface

Load `audit-core.js`, `offer.js`, then `window.js` for the browser global `OfferWindow`. Node can use `require("./docs/window.js")`.

- `extract(raw, sku, currency, observed)` accepts the JSON text of one script, limited to 1 MiB. It uses the shared [Product parser](../docs/offer.js) to detect duplicate keys before interpretation.
- `get(blocks, sku, currency, observed)` accepts up to 32 scripts already parsed by that reader. Use a direct Product, flat Product array or flat `@graph` with a schema.org context. At most 1,024 entries are examined. Exactly one Product must match the case-sensitive SKU.
- Both return `{start, end}` in whole Unix seconds when `0 <= observed < start < end`. Both times need explicit offsets or UTC. The currency must match USD or KRW. Missing, ambiguous or unsupported input returns `null`. A missing hint says nothing about the current price.

Price, stock and fixed domestic delivery are optional here. When supplied, the shared reader checks their format and scope. The hint contains no amount or URL. References, member tiers, multiple offers and alternative expiry fields are unsupported. No URL is followed.

## Host responsibilities

Keep a single pending time per grant, bounded by its expiry and read budget. Let only a newer trusted revision replace it. Limit changes per merchant and discard cancelled or expired work. Keep the buyer’s threshold and grant identity local.

At wake-up, recheck consent and spend a permitted read before requesting fresh terms. Require an observation at or after the start and verify the current variant, stock, required charges and revision. Recheck permission and expiry before display. The passage of time cannot make a previously observed price current.

Run the [offline checks](../tests/window.test.cjs) with `node --test tests/window.test.cjs`.
