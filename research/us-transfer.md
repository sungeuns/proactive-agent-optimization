# What changes when a USD offer gets an expiry?

**Adding only `validThrough` made all six example offers readable.** Four were in stock. With matching hypothetical checkout totals, each of those four produced a valid simulated alert. Raising the checkout total by one cent made all four alerts incorrect, even though every price still fit the budget. The two backorders stayed silent throughout.

## What the examples establish

The [source audit](offer-corpus.md) pinned six snippets from [Google Search Central’s product variants guide](https://developers.google.com/search/docs/appearance/structured-data/product-variants). Three abbreviated snippets failed JSON parsing. The other three contained six offers across **three distinct SKUs**. Repeated examples count as separate observations. These are related documentation examples from one guide, with no sampling of live stores or shopper transactions.

The [runner](../optional/us_transfer.py) verifies the extracted snippets against the audit digest. It passes the original text of each snippet directly to the [Product reader](../docs/offer.js), preserving numeric decimal digits. The reader inspects the exact SKU in USD and resolves its local shipping reference. A separate Python calculation uses decimal inputs and integer arithmetic to check item cents, shipping cents, delivered total and stock. The two calculations share the same source. This agreement checks the implementation and cannot verify an actual checkout.

Every original offer lacked an expiry. The reader could extract its price and shipping but withheld a usable quote. The intervention adds just one field to each offered variant in a copy of the parsed data. The hypothetical expiry is 00:15 UTC on January 1, 2030. Original prices, availability, currency, US delivery rates, return terms and links are unchanged. The earlier [Korean transfer experiment](variant-transfer.md) changed several commercial terms.

## Replay results

Each offer gets an independent, simulated 24-hour watch with a $60 ceiling. The only check is at midnight UTC. Assume one fixed US shipping destination and no additional tax or mandatory charges in the matching case. The hypothetical checkout ledger makes in-stock items purchasable from second 0 up to, and excluding, second 900. Backorders have no opening. The one-cent control changes only the ledger. No SKU crosses the budget limit.

| Hypothetical checkout | Display second | Valid alerts after edit | Incorrect alerts after edit | In-stock offers missed |
| --- | ---: | ---: | ---: | ---: |
| Matches delivered total | 15 | 4 | 0 | 0 |
| One cent higher | 15 | 0 | 4 | 4 |
| Matches delivered total | 899 | 4 | 0 | 0 |
| Matches delivered total | 900 | 0 | 0 | 4 |

The [Replay scorer](../docs/replay-core.js) recorded four misses and no displays from the original terms in every scenario. An incorrect alert also counts as a missed opportunity here. At second 900, the edited quotes expired in the queue while watch permission was still active. The [saved results](../results/us-transfer.json) contain aggregate counts only.

These trials isolate the reader’s expiry requirement and the consequences of an incorrect price. They give no evidence that an actual seller could guarantee that deadline, that a fixed US delivery rate covers taxes for every buyer, or that adding a timestamp improves real device delivery.

## Reproduce locally

The [tests](../tests/test_us_transfer.py) use invented snippets and saved counts. The second command also requires the pinned local `artifacts/offer-corpus/product-variants.html` described in the [source audit instructions](offer-corpus.md#reproduce). Omit `--check` to regenerate the report.

~~~sh
python3 -B -m unittest discover -s tests -p test_us_transfer.py -v
python3 -B -m optional.us_transfer --check
~~~
