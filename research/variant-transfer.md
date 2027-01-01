# Can the reader follow shipping references on product variants?

**This experiment selected Korean price terms.** It supplied hypothetical Korean terms for six USD offers while retaining the example structures. With only inline shipping terms available, all six delivered totals were unknown. Resolving the shipping reference in the same JSON-LD block recovered all six totals. Four variants were immediately in stock and triggered one simulated display each. The two backorders stayed silent. A [separate USD experiment](us-transfer.md) preserved the original prices and shipping terms.

## What changed

The [source audit](offer-corpus.md) found three complete JSON-LD blocks in Google's variant guide. Three abbreviated blocks failed JSON parsing and remain excluded. The three complete blocks contain three, two and one offers respectively, with three distinct SKU strings across the six occurrences. One block nests products under `ProductGroup.hasVariant`. The others use sibling products linked by `isVariantOf` and include URL-only stubs. Each offer references delivery terms by a local `@id`. [Google Search Central product variants](https://developers.google.com/search/docs/appearance/structured-data/product-variants)

The [runner](../optional/variant_transfer.py) keeps the sibling order, graph links, product attributes and original availability. It changes shipping and return country fields to KR, currency to KRW and the shipping rate to 20,000 won. Each block starts at a hypothetical 680,000 won item price, increasing by one won per subsequent offered variant. This makes a mistaken sibling selection observable. The amounts are whole-won strings. They have no exchange-rate interpretation. The complete intervention adds `validThrough` at 00:15 UTC on January 1, 2030.

The [offer reader](../docs/offer.js) inspects one whole block and one exact SKU at a time. The original USD blocks enter `inspect` as parsed data. The synthetic interventions also go through the reader's JSON input checks. The [replay engine](../docs/replay-core.js) tests each resolved or unknown-total quote against a one-shot watch at midnight UTC, a 710,000 won ceiling, an immediate-stock requirement and a 15-second display delay. Expected totals are 700,000 won plus the variant's zero-based position. The synthetic ledger assumes availability through the first 900 seconds for each in-stock offer. Backorders have no eligible interval.

| Condition, each on six occurrences | Reader outcome | Valid simulated displays |
| --- | --- | ---: |
| Original USD terms | Six rejected for amount or scope | Unscored |
| Korean terms without expiry | Six unreadable because the end is missing | Unscored |
| Korean terms and expiry, inline shipping only | Six unknown totals | 0 |
| Korean terms and expiry, resolve local references | Six matching totals, two marked backorder | 4 |
| Shipping definition removed, reference retained | Six unsupported references | Unscored |
| Shipping reference points to return policy | Six wrong-type references rejected | Unscored |
| Conflicting shipping definition first | Six duplicate IDs rejected | Unscored |
| Conflicting shipping definition last | Six duplicate IDs rejected | Unscored |

The inline-only condition removes each reference-only shipping property from a copy, preserving the target definitions. This models the information available to a reader that only handles inline rates. The duplicate tests insert a conflicting zero-rate definition with the same ID before or after the complete block's original entries. The [results](../results/variant-transfer.json) contain only counts. Unsupported and unreadable inputs stop before replay. The two replayed conditions produced zero invalid displays and zero backorder displays.

This tests a specific parser and a synthetic price decision on repeated documentation examples. Commercial terms, checkout, permission and display time are invented. These counts cannot establish product coverage, live merchant correctness, real receipt rates or support for arbitrary JSON-LD.

## Reproduce locally

Run the [tests](../tests/test_variant_transfer.py) with Python 3.10+ and Node 20+. They use invented fixtures and the saved counts. The optional full check also needs `artifacts/offer-corpus/product-variants.html` from the [source audit instructions](offer-corpus.md#reproduce). It verifies the extracted snippet digest before using the data. Omit `--check` to regenerate the report from the same source snapshot.

~~~sh
python3 -B -m unittest discover -s tests -p test_variant_transfer.py -v
python3 -B -m optional.variant_transfer --check
~~~

The Google guide identifies CC BY 4.0 for page content and Apache 2.0 for code samples, subject to page exceptions. Source examples and transformed copies stay local. [Google Developers site policies](https://developers.google.com/terms/site-policies)
