# Which WooCommerce reads can find an affordable watched item?

For a watch such as “tell me when this product is in stock at ₩80,000 or less,” use the product IDs already associated with the watch. In the [offline experiment](../results/woo-batch.json), asking for up to 100 IDs per request preserved every candidate. Filtering only by `on_sale=true` answered a narrower question. It found every eligible item that WooCommerce marked as a sale after pagination, while skipping affordable items with ordinary prices.

## What the agent can ask

All six strategies read under `/wc/store/v1/products` with the same `_fields` selection. The [request code](../optional/woo/batch.php) sets `per_page=100` for collections, orders by ascending product ID and follows `X-WP-TotalPages`. The local comparison matches by ID and SKU. A list with 101 watched IDs needs two chunks even if the second returns no candidates.

| Strategy in the data | GET parameters or path | Scope |
|---|---|---|
| `single` | `/{id}` | Each watched product |
| `include` | `include=10,11,…` | Watched products in chunks |
| `sale` | `on_sale=true` | All flagged products in the store |
| `sale_include` | `on_sale=true&include=10,11,…` | Flagged watched products |
| `ceiling` | `max_price=80000&stock_status=instock` | All available products under the shared ceiling, inclusive |
| `ceiling_include` | `max_price=80000&stock_status=instock&include=10,11,…` | Available watched products within the shared ceiling |

## Measurements

The table compares the same 240 watches against two stores. Both had **89 eligible items**. Paired values give the store with 48 flagged products first, followed by the one with 160. Time is the median of three local passes, rounded to milliseconds.

| Strategy | GETs | JSON bytes | Missed out of 89 | Median ms |
|---|---:|---:|---:|---:|
| `single` | 240 | 185,860 | 0 | 1,077 / 1,441 |
| `include` | 3 | 92,443 | 0 | 610 / 673 |
| `sale` | 1 / 2 | 18,488 / 61,628 | 71 / 24 | 227 / 504 |
| `sale_include` | 3 | 18,490 / 61,629 | 71 / 24 | 229 / 530 |
| `ceiling` | 1 | 34,286 | 0 | 292 / 286 |
| `ceiling_include` | 3 | 34,288 | 0 | 287 / 304 |

Grouping 240 IDs cut the number of REST dispatches by a factor of 80. The two measured ratios for median elapsed time were **1.77× and 2.14×**. Request count alone would overstate the effect on processing time. Using the ceiling and inventory filters as well reduced the 240-item response total to 34,288 bytes. That result depends on the fraction meeting the shared ceiling.

**The watch coverage changes the trade-off.** With 12 watches and five eligible items, the targeted ceiling query took one GET and 1,926 bytes in either store. The store-wide ceiling query also took one GET but returned 34,286 bytes, including 84 unrelated items. With 101 watches and 36 eligible items, the targeted query took two GETs and 13,869 bytes. One store-wide GET still returned 89 rows. With full coverage, the store-wide query fit all eligible items on one page because this fixture had fewer than 100 matches.

**The alert wording changes which omissions count.** For a user who specifically requested a sale flag and a qualifying price, the complete sale scans found 18/18 and 65/65 eligible sales. The latter scan required pages of 100 and 60 products. Stopping at page one would have lost 28 of the 65 eligible sales. The remaining 24 affordable items in that shop carried ordinary prices and were outside a sale-only request.

## Design and boundaries

Two disposable WordPress 7.2 stores used WooCommerce 11.4.1. Each contained 240 public, purchasable simple products. The [generator](../optional/woo/batch.py) shuffled four equal price groups (₩79,000, ₩80,000, ₩80,001 and ₩90,000), 180 in-stock products, 30 out of stock and 30 on backorder. It independently shuffled sale flags and watch order. The two shops had identical current prices and inventory. One assigned sale prices to 48 products and the other to 160, using ₩100,000 as their regular price. Other products had just an ordinary current price. No historical discounts were inferred. Nested sets of 12, 101 and 240 watches shared one ceiling.

For each response, the runner checked identity, KRW units, current price, availability, backorder status and sale flag against the seeded records. A miss means a watched, currently available item at or below the ceiling was absent after all requests. The separate `missed_flagged` metric applies the additional requirement that WooCommerce marked it on sale. A row outside the watch list never qualifies. The [offline tests](../tests/test_woo_batch.py) reconstruct every page, including the exact price boundary and stock exclusions.

Each of 36 conditions ran three times in shuffled order, for 2,271 internal GETs. A fresh anonymous PHP process timed each condition from request construction through internal `rest_do_request`, WordPress response filtering, serialization and JSON decoding. Requests within a condition shared the process and its caches. The database persisted across conditions in each store.

Times exclude PHP and WordPress startup, seed creation, network, headers and downstream watch evaluation. Byte counts sum the uncompressed JSON bodies, including the links emitted for single products. Query lengths, transfer compression, concurrency, rate limits and network round trips were outside the measurement. The samples describe these local runs only.

For varied price ceilings, request the watched IDs and evaluate each limit locally. For a shared ceiling, filtering by stock and price can trim the candidate payload. This also reveals the requested ceiling alongside watched IDs to the seller and potentially to URL logs. Consider what the user authorized before sending either. If eligibility depends on a coupon, a price above the ceiling can still qualify at checkout. A filtered-out item can also be needed to detect a stock change or retract an old alert. Use unfiltered reconciliation where needed and separately [verify the cart](woo-cart.md), consent and expiry. This benchmark measures discovery on a static catalog. It covers neither changing inventory during pagination nor delivery of a notification. Neither store created an order.

## Reproduction

Run `python3 -B -m unittest discover -s tests -p test_woo_batch.py` for the saved evidence. With the [optional lab](../optional/woo/runtime.py) and pinned archives available, run `python3 -B -m optional.woo.batch --check` to recreate both stores and compare all non-timing outputs. Use `--save` to replace the report with a fresh measurement.
