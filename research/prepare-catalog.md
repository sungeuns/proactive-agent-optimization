# Prepare an offer catalog with explicit merchant policies

The [compiler](../tools/prepare_catalog.py) turns a public Product JSON-LD file into one [local catalog](catalog-stdio.md). Supply the observation time, positive revision and market scope. Optional flags declare specific commercial terms. Use them only when the merchant has confirmed those terms for the entire input.

## Try an offline example

For a file with mixed or missing terms, run the [read-only catalog audit](catalog-audit.md) first. It identifies overlapping gaps, newly readable products and losses due to conflicting declarations. The [Korean fixture](../examples/catalog-policy.json) has five variants, including a sold-out item and a price that has already expired at the test observation.

Run from the repository root with Python 3.10+, the system IANA timezone database and Node.js 20+. This frozen example tests conversion. The resulting snapshot is too old for a live lookup.

~~~sh
python3 -B tools/prepare_catalog.py - \
  --version 1 --observed-at 2025-03-09T12:00:00Z --scope USD-US-all-in \
  --through-zone America/New_York --fixed-shipping 2.99 <<'JSON'
{
  "@context": "https://schema.org",
  "@type": "Product",
  "sku": "Q",
  "offers": {
    "@type": "Offer",
    "price": 39.99,
    "priceCurrency": "USD",
    "availability": "https://schema.org/InStock",
    "priceValidUntil": "2025-03-09"
  }
}
JSON
~~~

The output includes a USD shipping rate of 2.99 and an exclusive `validThrough` of `2025-03-10T00:00:00-04:00`. That New York calendar day lasted 23 hours. At the specified observation, the [snapshot reader](../tools/snapshot.cjs) returns **4,298 cents**. Its freshness limit makes the quote stale at 12:01:00 UTC even though the published promotion runs longer.

## Choose only the rules that apply

| Declaration | Effect |
| --- | --- |
| `--scope KRW-KR-all-in` or `--scope USD-US-all-in` | One country and one currency. The operator asserts that item price plus fixed domestic shipping already covers tax and every mandatory fee. |
| `--through-zone America/New_York` | An exact `YYYY-MM-DD` in `priceValidUntil` includes that whole local date. Convert to the next local midnight. Reject an ambiguous or nonexistent midnight. The zone comes only from this option. |
| `--price-instant` | A timestamp in `priceValidUntil` already denotes the exclusive end. Keep its time and offset unchanged when mapping to `validThrough`. Require a valid date, time and Z or explicit numeric offset. |
| `--fixed-shipping 2.99` | Supply this unconditional rate in major currency units only where `shippingDetails` is absent. Zero must be explicit for free shipping. Preserve matching terms. Reject a conflicting rate or an explicit broken policy. |

An existing `validThrough` is already exclusive. Two expiry fields conflict, even if their values look equivalent. Date-only and timestamp policies are independent. A mixed catalog needs both flags. No flag can supply an absent deadline. For a Korean catalog with confirmed timestamp semantics and already published shipping, the invocation can be as short as the following.

~~~sh
python3 -B tools/prepare_catalog.py source.json --version 7 \
  --observed-at 2030-01-01T09:00:00+09:00 --scope KRW-KR-all-in --price-instant
~~~

## Input and output boundaries

- Supply one Product, one ProductGroup with inline `hasVariant` products, or a flat array of these objects. Each product needs a distinct SKU and one direct Offer. Supply public data only. Source metadata stays in the output file. The tool reads UTF-8 JSON, with a 1 MiB limit on input and output and at most 32 top-level blocks.
- Both JSON numbers and decimal strings can represent `price` and shipping `value`. The tool preserves the original digits as strings. Duplicate decoded keys, exponents, more than two decimal places, fractional won, unsafe totals and ambiguous terms fail the whole conversion. The [JavaScript reader](../docs/offer.js) validates every SKU in the exact output. Sold-out and expired offers remain unavailable. Backorders and conditional pricing are outside this profile.
- A successful run writes only the envelope containing `version`, `observedAt`, `scope` and `blocks` to stdout. A rejected conversion exits 2 without emitting a partial catalog. Stage output separately, verify success and atomically replace the operator-selected file. Redirecting straight to the live filename can truncate the last good snapshot before validation.
- Use the true observation time with an explicit offset, increment the version on every change and preserve chronological order. A timestamp supplied for a frozen example does not establish freshness. This compiler never polls a store, establishes buyer eligibility, verifies checkout or sends an alert.

Run the [tests](../tests/test_prepare_catalog.py) with `python3 -B -m unittest discover -s tests -p test_prepare_catalog.py -v`. They cover the 23-hour and 25-hour New York days, half-open boundaries, offset changes, missing and repeated midnights, mixed expiry forms, duplicate keys, policy conflicts and the actual Node snapshot reader.
