# Can a documented offer support a timed price watch?

**One of 19 direct Product → Offer occurrences supplied a SKU, price currency, shipping rate for a named destination and an expiry.** That one gave a calendar date. Requiring a time with an explicit UTC offset left zero. This is a field-presence check on published teaching examples. Examples often isolate one feature, and several repeat products. The counts cannot estimate storefront adoption or predict alert accuracy.

## What was present

| Example source | Direct offers | SKU | Currency | Availability | Country and rate | Expiry | Expiry with offset |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Schema.org, three files | 3 | 0 | 3 | 2 | 0 | 0 | 0 |
| Google merchant listings | 10 | 6 | 10 | 6 | 1 | 4 | 2 |
| Google product variants | 6 | 6 | 6 | 6 | 6 | 0 | 0 |
| Google product snippets | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **Missing across all 19** | | **7** | **0** | **5** | **12** | **15** | **17** |

The [saved results](../results/offer-corpus.json) cover 241 candidate snippets. Six Google examples contained ellipses and failed JSON parsing. Of 235 parsed snippets, 16 contained qualifying offers. The six SKU-bearing occurrences in each of the merchant listing and variant guides used just three distinct SKU strings per guide. Counting occurrences preserves alternative encodings. The shared shipping policy in the variant guide supplies six matches that a reader ignoring local references would miss.

For the [paired replay](replay.md), map the exact SKU to the requested variant and check the actual destination, mandatory charges and eligibility before quoting a delivered total. Missing shipping leaves the total unknown. An expiry without a clock or zone needs a merchant rule before scoring a short sale. Even complete example fields cannot establish live inventory, agreement with checkout or permission to notify.

## Scope and counting

On December 25, 2026 we sampled the Schema.org main example file and the two top-level example files beginning with `sdo-offer` at a fixed revision. We also sampled the English Google Search Central guides for merchant listings, product variants and product snippets. The [reader](../optional/offer_corpus.py) selects JSON-LD scripts from Schema.org's JSON sections and Google's displayed code blocks, plus standalone JSON objects or arrays with `@context` in those blocks. It excludes isolated property fragments and the documentation site's own metadata. [Schema.org revision](https://github.com/schemaorg/schemaorg/tree/c302e440e62f159efed38987b74f716de77ec078/data) · [Merchant listings](https://developers.google.com/search/docs/appearance/structured-data/merchant-listing) · [Product variants](https://developers.google.com/search/docs/appearance/structured-data/product-variants) · [Product snippets](https://developers.google.com/search/docs/appearance/structured-data/product-snippet)

- Count an explicit `Product` containing a direct `Offer` in `offers`, including list entries. Standalone offers, aggregate offers, subtype inference and external links are outside this reader. Accept a SKU on the product or offer.
- Prefer a direct price. Otherwise use one unambiguous price specification without a price type or member tier. Count a three-letter uppercase currency. Count availability as a declaration even when sold out.
- Resolve an unambiguous `OfferShippingDetails` reference by ID within the same snippet. Require a country and a shipping amount, including explicit zero, in the offer currency on the same shipping detail. This omits rate tables, organization-level rules and other ways to publish shipping. [Schema.org shipping terms](https://schema.org/OfferShippingDetails)
- Count a stated `priceValidUntil` or `validThrough` on the offer, or `validThrough` on the selected price specification. Check for a parseable timestamp with offset separately. Historical dates count as examples of representation. [Offer vocabulary](https://schema.org/Offer)

## Reproduce

The [offline tests](../tests/test_offer_corpus.py) use invented snippets and the aggregate file. To repeat the full comparison, use Python 3.10+ and curl from the repository root. These two download commands access only public documentation. The Python commands work offline.

~~~sh
python3 -B -m unittest discover -s tests -p test_offer_corpus.py -v
curl -fLsS --create-dirs -o 'artifacts/offer-corpus/#1' 'https://raw.githubusercontent.com/schemaorg/schemaorg/c302e440e62f159efed38987b74f716de77ec078/data/{examples.txt,sdo-offer-shipping-details-examples.txt,sdo-offeredby-examples.txt}'
curl -fLsS -o 'artifacts/offer-corpus/#1.html' 'https://developers.google.com/search/docs/appearance/structured-data/{merchant-listing,product-variants,product-snippet}?hl=en'
python3 -B -m optional.offer_corpus --check
~~~

The report records SHA-256 digests over each file's ordered extracted snippets, one JSON-encoded string per line. Google's pages can change. A different digest requires inspecting the new examples before interpreting a change in counts. Running without `--check` replaces the report. Only aggregates and digests enter version control.

Schema.org identifies a CC BY-SA 3.0 license for its documentation and markup examples and Apache 2.0 for its software. Google Search Central identifies CC BY 4.0 for page content and Apache 2.0 for code samples, subject to any exceptions on each page. Follow the source terms when reusing example content. [Schema.org FAQ](https://schema.org/docs/faq.html) · [Google Developers site policies](https://developers.google.com/terms/site-policies)
