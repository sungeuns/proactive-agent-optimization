# Can a merchant catch a sale that no alert could reach?

**21 of 500 planned sales had no second in common with the saved schedule.** The [staging plugin](../woocommerce/offerwatch/offerwatch.php) lists these SKUs first. Its main table compares both boundaries for every submitted item. It also flags unpublished products, inventory problems, invalid sale prices and some saved prices that have yet to change.

[한국어 설치 및 실험 안내](woo-preflight.ko.md) · [Source and limits](../woocommerce/offerwatch/readme.txt) · [Design](../docs/designs/woo-preflight.md) · [Per-SKU observations](../results/woo-preflight.json) · [Time-only replay](../results/woo-overlap.json)

## Why check the original plan?

[WooCommerce 11.4](https://developer.woocommerce.com/2026/12/17/woocommerce-11-4-release-notes/) checks whether AI assistants can reach a store, interpret product information and shop. Campaign intent is an additional input. A syntactically valid time can be nine hours early. A saved catalog export alone cannot reconstruct what the seller intended.

Preserve the original campaign plan. Use the [offline converter](../docs/woo.ko.html) to make a UTC copy. For local dates or Unix seconds, use the [CLI](../tools/woo_dates.py) with the store timezone instead. Align the dates in a test import separately. Paste up to 100 simple products per check under WooCommerce → OfferWatch. The tool does not edit products. Check unavailable rows and every separate warning before verifying the storefront and the [cart](woo-rest.md).

## What was observed

Five private WordPress 7.2 stores ran WooCommerce 11.4.1 on PHP 8.5.4 and MariaDB 11.8.6. We built the two-file ZIP from source, compared its bytes before extraction, extracted it in each disposable installation and activated it through WordPress. We exercised the real admin menu hook and form callback in PHP CLI. This bypasses browser login, upload, HTTP transport and the admin theme. Offline Chromium separately opened the resulting fragments in a simple test shell with approximated base styles at 390 and 1200 pixels.

The [fixture builder](../optional/woo/preflight.py) uses 15 bounded [previous cases](woo-dates.md) and 85 additional ones per zone. Each additional set combines five dates with 17 pairs of input offsets. These include a leap day, US and European daylight-saving transitions, quarter-hour offsets and different offset formats across the two fields. The schedule oracle comes from fixed UTC instants. The importer uses the original strings. Date pairs were read back through WooCommerce before the plugin ran. The checker is scored on the saved values and signed shifts displayed in the resulting HTML. All 500 are simple drafts with synthetic sale prices. Many formats deliberately go beyond [WooCommerce's recommended store-local dates](https://woocommerce.com/document/product-csv-importer-exporter/). Neither the input mix nor the error rate estimates merchant prevalence.

| Schedule test on the same 500 pairs | Detected out of 333 mismatches | Missed |
| --- | ---: | ---: |
| Duration only | 200 | 133 |
| Start only | 258 | 75 |
| End only | 258 | 75 |
| Both saved boundaries in the plugin | 333 | 0 |

The first three rows are calculations on the paired data. The final row comes from executed checks. The plugin showed **zero date mismatches among 167 unchanged pairs**. It still flagged all drafts as unpublished. Of the 333 changed pairs, 75 shifted only at the start, 75 only at the end, 50 at both boundaries by different amounts and 133 by the same amount. A separate import using full UTC seconds then gave **500/500 exact pairs**. Five 100-row form submissions checked the original panel and five more checked the update. Each SKU still incurs a lookup.

The test compared product IDs, SKUs, names, statuses, prices, stock settings, backorders and both dates before and after each check. These fields did not change during inspection. Caches, other extensions, logs and concurrent modifications remain outside this assertion. The earlier controls appear in this panel again. Do not add totals across experiments.

## What would another agent read buy?

The [replay](../optional/woo/overlap.py) assumes a hypothetical active product, instant execution, an accurate query and no other constraint. It intersects the inclusive planned and persisted intervals. It asks whether an observation time would land inside both. The drafts themselves were never for sale. All retry rows include the initial read and at most one more.

| When the agent checks | Time-compatible cases out of 500 |
| --- | ---: |
| Planned start | 324 |
| Start and 5 minutes later | 324 |
| Start and 15 minutes later | 324 |
| Start and 30 minutes later | 354 |
| Start and 45 minutes later | 479 |
| Start and 60 minutes later | 479 |
| Best possible time with perfect knowledge | 479 |

The 45-minute result reflects the chosen offset errors. It offers no universal retry rule. The 21 disjoint cases were seven each in Seoul, Kolkata and New York. The remaining zones were Paris and UTC. The plugin highlights disjoint windows for review while retaining all rows in input order. A seller can correct the schedule without asking an agent to read more frequently. Price activation, eligibility, permission and on-time display still require [independent observation](discovery.md).

## Failure controls and repeat use

A second ten-row batch per store exercised a normal published product, zero sale price, stale saved price, missing sale price, missing end, managed backorders, a deliberately duplicated lookup entry, a variable product, a missing SKU and a case mismatch. Unavailable rows hide saved values. Separately denying edit rights produced the same outcome. A subscriber could neither open the menu nor use the callback. An invalid form token blocked lookup. The callback verifies [capabilities](https://developer.wordpress.org/reference/functions/add_submenu_page/) and [request tokens](https://developer.wordpress.org/plugins/security/nonces/) separately. All 70 malformed batches were declined before the first tagged SKU query.

The second batch shows that the same installation can handle another input. Voluntary merchant reuse needs a separate [two-campaign test](../pilot/merchant-reuse.ko.md). There is no claim about saved staff time, sales, buyer alerts or tenfold adoption.

## Reproduce

From the repository root, build the staging ZIP or check saved evidence with Python 3.10 or newer.

```sh
python3 -B -m tools.pack_woo
python3 -B -m unittest discover -s tests -p 'test_woo*.py'
python3 -B -m optional.woo.overlap --check
```

The [optional lab](woo.md) supplies the pinned WordPress and WooCommerce archives and the isolated PHP and MariaDB runtime. A normal 64-bit PHP CLI can run the standalone checks. The browser tests need Playwright Chromium. The integration check builds new disposable databases and compares the nonvolatile output with the committed fixture. No staging credentials or store URL are accepted.

```sh
php -n tests/preflight-unit.php
node tests/woo-browser.cjs
python3 -B -m optional.woo.preflight --browser --check
```

Use `--save` in place of `--check` only to regenerate [the integration report](../results/woo-preflight.json). The ZIP digest in that record binds the checked source to the tested bytes. The default Python tests reconstruct the package in memory. They do not require the generated archive or access to a live store.
