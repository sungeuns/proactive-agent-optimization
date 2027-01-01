# Why did the buyer keep seeing yesterday's price?

[Interactive Korean report](../docs/fresh-report.ko.html) · [Protocol](freshness-plan.md) · [WooCommerce scores](../results/woo-fresh.json) · [Offline public price list](woo-list.ko.md) · [Clock sensitivity](cache-phases.md)

A seller can change an offer while a persistent reader keeps using the original response. We warmed a browser before the seller selected an opening, crossed four cache policies with two page formats, confirmed candidate prices with separate carts and observed 24 private virtual displays. We separately tested the installed OpenClaw tool's own cache. No external store, real customer, order or device was involved.

## Three stores, eight readers each

A shopper requested one alert when a particular product cost at most 100,000 KRW after a 10,000 KRW coupon and delivery. A separate process enrolled the watches at a verified 140,000 KRW and exited. A new [decision process](../optional/woo/fresh_buyer.py) restored them from SQLite before the sale was selected. The [Chromium process](../optional/fresh_chrome.cjs) stayed open with its original private HTTP cache. Only the seller and observer knew the schedule.

For each campaign a [local HTTP/1.1 wrapper](../optional/woo/fresh_origin.py) served the same current WooCommerce price fragment at eight stable paths. Each pair received plain HTML or the identical HTML followed by WooCommerce's native Product JSON-LD. The markup reader required the SKU, currency and price to agree with the visible price. The wrapper controlled the HTTP headers. These are experimental policies on a shared rendering, not measurements of a stock CDN or store's HTTP defaults.

| Policy | [Start job after 2 seconds](../results/woo-fresh-prompt.json) | [Job after expiry](../results/woo-fresh-delayed.json) | [Shipping control](../results/woo-fresh-shipping.json) |
|---|---|---|---|
| Reuse for 120 seconds | missed / missed | missed / missed | quiet / quiet |
| Always return a new body, no-store | 1.325 / 1.326 | 1.414 / 1.416 | quiet / quiet |
| Revalidate the full response | 1.327 / 1.328 | 1.418 / 1.419 | quiet / quiet |
| Revalidate the product edit date only | 3.209 / 3.211 | missed / missed | quiet / quiet |

Numbers are seconds from scheduled opening to first observed exact notification on a private Dunst display, HTML first and JSON-LD second. There were 27,352 classified display samples and no unclassified frames. The largest gap was 55 ms. A successful trace required one exact appearance before the exclusive end, complete coverage and no unknown pixels. A buyer receipt had to precede a matching local notification request. These upper bounds include PHP, guest checkout, the shared read group and display handoff. The sequential submission of simultaneous messages makes millisecond ordering unsuitable for ranking readers.

**The markup-only comparison changed zero of 12 paired display outcomes.** For the two eligible sales, either fresh policy caught both offers in both formats. Every warm 120-second entry hid the sale. This deliberately long lifetime is adverse to a 14-second promotion. Both edit-only validators missed the entire delayed sale despite 37 real requests each. The published price changed without an edit to the stored timestamp. On the prompt sale each edit-only path showed the old price for two observations after opening and the discount for four observations after expiration.

The [HTTP cache specification](https://www.rfc-editor.org/rfc/rfc9111.html#section-5.2.2.4) describes response revalidation. For a matching representation [If-None-Match](https://www.rfc-editor.org/rfc/rfc9110.html#section-13.1.2) lets a server return 304 without the body. The byte validator hashes the complete outgoing public response. The edit-only validator is intentionally inadequate. A 304 can preserve incorrect information if its validator omits a relevant change. A merchant should also test currency, region, inventory, personalization and shipping separately. A product validator does not establish a buyer's current cart.

### When did the data savings occur?

Each pair below made the same number of product requests under the two compared policies. Counts include the warm request. We measured only uncompressed product response bodies. All readers share one PHP rendering per round and the conditional path still computes the body. The result cannot be used as a CPU, network bill, latency or screen improvement ratio.

| Store and format | GETs through first qualifying cart | No-store bytes | Revalidated bytes | Ratio | Ratio across all 37 reads |
|---|---:|---:|---:|---:|---:|
| Prompt HTML | 12 | 2,527 | 727 | 3.48× | 13.01× |
| Prompt with JSON-LD | 12 | 17,416 | 3,426 | 5.08× | 12.55× |
| Delayed HTML | 13 | 2,707 | 727 | 3.72× | 13.01× |
| Delayed with JSON-LD | 13 | 18,815 | 3,426 | 5.49× | 12.55× |

The longer result describes a continuing catalog monitor. In each eligible store its validator returned 34 responses with status 304, plus the warm body, the sale and the reversal. Only the first qualifying cart produced a receipt. The monitor continued to sample prices after that receipt specifically to detect stale reversals.

The [runner](../optional/woo/fresh.py) targeted one group per second for 36 rounds, plus the warm read. Rounds waited for their cart checks. In the shipping control a 99,999 KRW item had a 104,999 KRW total after losing free shipping. All 8 screens stayed quiet, including two paths that never saw the sale. The six other paths actually checked carts. Some of these rounds overran the target cadence by several seconds. Six cart checks crossed the cutoff and saw the restored 140,000 KRW. Four independent audit carts per store confirmed amounts before, during and after each sale. They cannot establish continuous price availability.

## What if the agent caches extracted results?

The [OpenClaw web fetch guide](https://docs.openclaw.ai/tools/web-fetch) documents a default 15-minute result cache and a separate provider cache possibility. We invoked the installed 2026.12.12 web_fetch tool in a loopback-only network namespace, without a Gateway, assistant conversation, provider, real account or personal settings. The [fixture](../optional/fetch_freshness.cjs) allows only its local seller. Chromium's HTTP cache was absent from this test.

Each [five-read panel](../results/fetch-freshness.json) uses two product URLs. One starts at 900,000 KRW, falls to 700,000, then reverts. The other first appears at 700,000 and then reverts. The default reader, a newly constructed tool in the same process, seller no-store and seller no-cache with ETag each made two requests and missed both the opening and the withdrawal on the respective paths. Fresh tool reads, a new URL supplied for each revision and a short 0.01-minute TTL with 850 ms waits produced five accurate reads each. These tests measured returned values, not the complete default expiration time. On a stable unchanged product either ordinary or revision-specific URLs took one GET for 21 reads with caching, versus 21 GETs with the tool cache disabled.

### Count the work needed to find a new version

We [tested an explicit discovery step](../optional/fetch_index.cjs) against a direct list of current prices and availability. Every approach covered the same 12 public SKUs. The catalog state stayed fixed until a whole round completed. There was no privileged notification telling the reader which products had changed. Version IDs here name immutable content, including reversions. The [raw evidence](../results/fetch-index.json) contains every observed price and stock state, tool cache flag and HTTP body length.

| 20 checkpoints, sparse changes | Tool calls | Real GETs | Response bytes | Stale SKU readings | Missed / false candidate states |
|---|---:|---:|---:|---:|---:|
| Default repeated detail reads | 240 | 12 | 6,324 | 32 | 8 / 7 |
| Fresh detail reads | 240 | 240 | 126,480 | 0 | 0 / 0 |
| Fresh revision list and reusable details | 260 | 42 | 13,534 | 0 | 0 / 0 |
| Fresh list of current prices and stock | 20 | 20 | 4,700 | 0 | 0 |

The current list needed **12× fewer requests and 26.91× fewer response bytes** than fresh individual detail reads. It also avoided outdated prices. Its advantage depends on the same small catalog being relevant to every reader. Existing native batch APIs are a stronger comparator than individual item pages. On a fully changing six-round panel the index made 78 GETs versus 72 fresh detail GETs. A deliberately lagging index on two sparse rounds produced one missed and one false candidate. These are snapshot eligibility states, including repeats. They do not count delivered alerts, unseen changes between rounds, orders or conversion. The synthetic index panel uses delivered prices for one fixed region. The [WooCommerce tool](woo-list.ko.md) instead uses public item prices to select carts for separate confirmation.

### Where to try this

Use a merchant's existing batched lookup first. For example, [Shopify Catalog's usage guidelines](https://shopify.dev/docs/agents/catalog#usage-guidelines) describe pricing and availability cache limits. A permitted maximum of ten minutes is not a guarantee that a two-minute promotion survives. An explicit price list is most promising for a shared public assortment where the agent would otherwise repeatedly read separate pages. A reader that already sees all price changes may save little. The [timing analysis](cache-phases.md) contrasts synthetic short campaigns with longer archived quote intervals.

## Reproduce

The first commands verify the recorded evidence offline. The browser check also requires Node, Playwright and its Chromium. A new run requires the [disposable store](woo.md#reproduce), [virtual displays](native.md#reproduce-or-audit), Node 24 with Playwright and Chromium. Use a separate checkout for regenerated evidence. Set NODE_PATH if needed. The two tool fixtures require Linux bubblewrap, the pinned OpenClaw CLI package and its version-specific bundle. A newer bundle may require an adapter update. Keep default network protections on the actual host.

```sh
python3 -B -m optional.woo.fresh_scores --check
python3 -B -m tools.fresh_report --check
python3 -B -m unittest discover -s tests -p 'test_woo_fresh.py'
python3 -B -m unittest discover -s tests -p 'test_fetch*.py'
node tests/fresh-report-browser.cjs
node optional/fetch_freshness.cjs "$(command -v openclaw)" | cmp - results/fetch-freshness.json
node optional/fetch_index.cjs "$(command -v openclaw)" | cmp - results/fetch-index.json
/usr/bin/python3 -B -m optional.woo.fresh artifacts/woo/new-run
```

The last command requires a new directory name. Each store selects an opening independently, so timings, bytes and frame samples can differ. Use the new JSON files with the [scorer](../optional/woo/fresh_scores.py) to compare runs.
