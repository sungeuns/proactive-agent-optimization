# How many historical deadlines could a declared cutoff clarify?

A seller who actually honors an inclusive last day can publish the **following local midnight**, with an explicit offset, as the exclusive end. We tested how many archived deadline strings could be expressed this way. The historical data supplies dates. The seller rule, time zone, shipping, price and audit fixtures are hypothetical.

On the [historical sample](market-sample.md), **56,648** basic Product → Offer links carried one eligible date in `priceValidUntil`. Only **53 different dates** occurred and the most common appeared 12,066 times. All 53 dates converted under the specified New York convention. The experiment cannot establish that any original seller authorized that convention.

## Two explicit assumptions, one field

We kept links with a SKU on the Product or Offer, price and currency together on one price node, and availability on the Offer, using the [original graph rules](market-sample.md). Each arm requires exactly one direct expiry term. Multiple values, both expiry predicates together, or another expiry on a linked price specification disqualify a link. Duplicate identical edges collapse.

1. **Exact timestamp.** Accept the original time string only if the shared reader's `instant()` accepts its calendar, clock and offset. Treat a `priceValidUntil` timestamp as an exclusive instant **only under an explicit seller declaration**. Of 2,988 broadly zoned links, 42 failed the stricter time syntax. All 2,946 passing timestamps were `priceValidUntil`. Zero used the reader's native `validThrough` field.
2. **Add a declared last-day rule.** Also accept a sole direct `priceValidUntil` containing a calendar-valid YYYY-MM-DD literal. This selected 56,648 of 56,689 broadly dated links. Assume every eligible seller declares the entire date valid in America/New_York. Use `exclusive_end` and check the resulting instant with both Python and Node.

The sum is a mechanical ceiling for these two rules on these archived fields. With neither declaration, the strict native deadline count is zero, so a multiplicative comparison against that baseline is undefined.

| Population | Basic links | Exact timestamp | Additional dates | Conditional total | Total / basic | Hosts with dates / basic hosts |
|---|---:|---:|---:|---:|---:|---:|
| All currencies | 87,827 | 2,946 | 56,648 | 59,594 | 67.85% | 201 / 336 |
| Excluding largest host | 49,112 | 2,946 | 17,933 | 20,879 | 42.51% | 200 / 335 |
| USD subset | 39,973 | 74 | 28,461 | 28,535 | 71.39% | 53 / 86 |
| USD excluding same host | 14,908 | 74 | 3,396 | 3,470 | 23.28% | 52 / 85 |

The **20.23×** ratio of conditional to exact-only deadline counts falls to **7.09×** after removing one hostname. Weighting basic hosts equally gives mean within-host coverage of 4.46% for timestamps and 63.18% with dates. All 74 USD timestamps came from one hostname. USD means a single distinct plain USD currency literal across price-bearing nodes. It establishes neither market nor local time. The all-currency calculation deliberately applies the same hypothetical convention even outside this subset.

## What could go wrong?

- UTC next midnight would be **four hours early** on 47,027 links and **five hours early** on 9,621 links under this convention. In USD the counts were 26,747 and 1,714. Conversely, a seller actually using UTC would face late cutoffs under a guessed New York rule.
- All 53 observed dates had 24-hour local days. Invented spring and autumn transition controls verify 23- and 25-hour days separately. The compiler also rejects unrepresentable calendar boundaries.
- 624 links had dates before October 2024, the corpus month, and ten had dates in 2035 or later. Format checks intentionally retain expired inputs. Counting valid syntax says nothing about a real promotion or current inventory.
- The sample is clustered and historical. The [shipping analysis](market-sample.md) found only one basic link with the required rate and country structure. Even a perfectly specified deadline leaves shipping, stock, timing, user permission and independent checkout evidence unresolved. No alert was sent or measured.

The practical next test is to obtain each participating seller's explicit policy, compare compiled ends with authorized checkout observations on both sides of midnight and on transition days, and keep unknown or conflicting policies unresolved.

## Reproduce

Use the [research-only WDC inputs and acquisition instructions](market-sample.md#reproduce) from the [2024-12 release](https://webdatacommons.org/structureddata/2024-12/stats/schema_org_subsets.html). This follows the [WDC research terms](https://webdatacommons.org/structureddata/schemaorg/) and uses no new network requests. Run from the project root with Python 3.11+, an IANA time zone database and Node 20+.

```sh
python3 -B -m optional.market_sample --check
python3 -B -m optional.market_dates --check
python3 -B -m unittest discover -s tests -p 'test_market*.py'
```

The [report](../results/market-dates.json) records only aggregates. Each prefix checksum and the original denominators are checked. For a separate conversion control we inserted each distinct eligible date and each accepted timestamp into invented one-dollar, in-stock USD products with zero shipping and an October 1 observation. [prepare()](../tools/prepare_catalog.py) handled batches of at most 32 products. The date arm enabled only the declared zone for expiry, the timestamp arm only the exclusive-instant option. Every corresponding synthetic deadline passed compilation and matched its expected output. The original merchant products were never compiled or scored.
