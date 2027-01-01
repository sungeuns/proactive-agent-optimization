# What was published together on historical product pages?

In a bounded sample of archived markup, **87,827 of 128,576** direct Product → Offer links (68.3%) declared a SKU, a price with currency and availability. Only **220** of those links declared shipping details. **One** joined those basics to a country, a rate with currency and an expiry field. **Zero** also had a parseable expiry with a UTC offset. A shipping label alone would therefore greatly overstate the available evidence for a delivered price.

These counts describe extracted fields. They establish neither real checkout terms nor whether an agent noticed a discount. No live merchant requests, alerts or user histories were involved.

## Where the evidence thins out

Each column uses **all typed links** in its respective population as the denominator for rates. Host means give every hostname one vote by averaging its fraction of matching links. “Any” counts hosts with at least one match. The largest host supplies 38,723 links (30.1%).

| Requirements | Links of 128,576 | Any of 512 hosts | Mean host % | Links excluding largest host, of 89,853 |
|---|---:|---:|---:|---:|
| Basics | 87,827 | 336 | 58.426 | 49,112 |
| Basics + declared expiry | 60,189 | 228 | 41.670 | 21,474 |
| Basics + date only | 56,689 | 202 | 36.743 | 17,974 |
| Basics + timestamp without offset | 101 | 2 | 0.281 | 101 |
| Basics + timestamp with offset | 2,988 | 16 | 2.965 | 2,988 |
| Basics + unparsed expiry | 411 | 12 | 1.681 | 411 |
| Basics + shippingDetails | 220 | 4 | 0.460 | 220 |
| Basics + shippingDetails + declared expiry | 220 | 4 | 0.460 | 220 |
| Basics + destination and rate + declared expiry | 1 | 1 | 0.033 | 1 |
| Basics + destination and rate + timestamp with offset | 0 | 0 | 0 | 0 |

Across all links, 88,804 had SKU, 123,580 direct price, 123,230 direct currency, 125,490 paired price and currency including price specifications, 118,549 availability, 65,920 expiry and 265 shipping details. Only six linked to a destination country and rate in one detail.

**Implication for a seller pilot.** Fixing expiry alone leaves just one link with all the other fields in this sample. If the seller can independently supply shipping, the 2,988 basic links with a zoned time are a first group to audit. Another 56,689 date-only links motivate testing a seller-specified cutoff and time zone against independent checkout history. These are counts under relaxed field requirements. No modeled gain in notifications follows from them.

Concentration matters. Removing one host changes basic-plus-expiry prevalence from 46.8% to 23.9%. That same host supplies 25,065 USD and 13,650 CAD date-only links. Across all basic date-only links the totals include 28,461 USD on 53 hosts, 14,128 CAD on three, and 8,799 EUR on 79. No such link had a sole plain KRW literal. The [full histogram](../results/market-sample.json) checks 16 selected uppercase codes on price-bearing nodes and groups other, typed or ambiguous currency terms together. Currencies cannot establish time zones or seller policies. Transfer to a Korean checkout remains untested.

## Source and limits

The [WDC 2024-12 Product subset](https://webdatacommons.org/structureddata/2024-12/stats/schema_org_subsets.html) merges October 2024 Microdata and JSON-LD and keeps other extracted annotations on the same pages. The [WDC series](https://webdatacommons.org/structureddata/schemaorg/) restricts publication of its corpora to research purposes. Use these inputs for research only. No right to redistribute merchant material or use it commercially is assumed. Credit Alexander Brinkmann, Anna Primpeli and Christian Bizer, *The Web Data Commons Schema.org Data Set Series*, WWW ’23 Companion, 2023.

We selected the midpoint part number in each of 16 equal intervals of the [1,658 numbered parts](https://data.dws.informatik.uni-mannheim.de/structureddata/2024-12/quads/classspecific/Product/), rounding down. An exploratory part 0 and WDC's small example file were excluded. We read 2 MiB of compressed bytes per part, discarded the trailing partial line and both edge page contexts, and checked for repeated or disjoint page contexts. The remaining 3,343,917 quads cover 47,605 pages, 91,806 typed Product nodes and 135,031 typed Offer nodes. Of these, 70,219 products on 42,586 pages had a direct typed link.

This systematic prefix sample depends on file order and compression. It is unsuitable for population prevalence estimates. Exact repeated edges collapse within page context. Repeated content, dual markup, multiple variants and aliases can still count many times. Hostnames may share a merchant or storefront platform. A missing path can reflect crawl coverage, extraction, references on other pages, another vocabulary, visible text or dynamic rendering. It cannot prove a merchant omission.

## Counting rules

- Match exact HTTP or HTTPS schema.org terms. Follow a direct `offers` edge from Product to Offer in the same page graph. Exclude AggregateOffer-only targets. Accept SKU on either end and availability on Offer. Require price and priceCurrency together on Offer or one linked priceSpecification.
- Read priceValidUntil or validThrough on the Offer or its linked price specifications. Classify links by the most precise parsed value, prioritizing zoned timestamp, local timestamp, valid calendar date in YYYY-MM-DD form, then unparsed. Accept a T or space before time. No time zone is inferred.
- Require shippingDestination → addressCountry and shippingRate → both value and currency under the same shippingDetails node. Skip a detail if any doesNotShip value is outside explicit false or zero. No such predicate occurred in the retained sample.
- Except for the stated parsing checks these are predicate-presence screens. Empty, conflicting, member-only, outdated or mismatched values can pass. There is no guarantee of stock, currency agreement, usable shipping, a real discount or valid timing.

## Reproduce

From the project root with Python 3.11+ and curl supporting range requests and rate limits, fetch 32 MiB into ignored local storage. Respect the archive's rate limits and retry missing files later if needed. These gzip prefixes are intentionally incomplete.

```sh
mkdir -p artifacts/market-sample
curl -fsS --rate 6/m --max-time 60 --range 0-2097151 --max-filesize 2097152 \
  -o 'artifacts/market-sample/part_#1.gz' \
  'https://data.dws.informatik.uni-mannheim.de/structureddata/2024-12/quads/classspecific/Product/part_{51,155,259,362,466,569,673,777,880,984,1088,1191,1295,1398,1502,1606}.gz'
python3 -B -m optional.market_sample --check
python3 -B -m unittest discover -s tests -p test_market_sample.py
```

The optional check compares aggregate results and the SHA-256 of every compressed prefix. The unit tests use invented data and the saved summary offline. Only aggregate counts and source checksums are versioned.
