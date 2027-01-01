# Does a seller's change reach an already running reader?

This lab plan precedes the first complete WooCommerce run. The first [format comparison](slots.md) handed each announcement directly to the reader. The [unannounced sale comparison](discovery.md) used fresh reads. Here the buyer has an old cached price before the seller even chooses a sale. The protected decision is still one explicitly authorized alert for SKU UTC costing at most 100,000 KRW, including a specific 10,000 KRW coupon and delivery.

## Matched seller changes

Each trial uses one disposable WooCommerce installation, one buyer setup process which exits and one restarted decision process. The browser remains open. We populate its cache while the product costs 150,000 KRW. Only then does the seller choose an undisclosed opening 9 to 13 seconds after the replay origin and an exclusive end 14 seconds later. Eight paths get a shared price rendering at each observation. No agent has the future schedule. Poll once per second for 36 seconds on a loopback origin, regardless of whether the watch has already fired. The extra reads after commitment are only for studying recovery and cost. Make no extra buyer cart calls once the watch is fulfilled.

Cross plain WooCommerce price HTML and the same fragment plus native Product JSON-LD with four experimental seller policies. The server is a local test wrapper. None of these four behaviors is a claim about a stock WooCommerce installation.

* Reuse for 120 seconds. The same warm entry can outlive the campaign.
* Do not store. The reference for retrieval with a new body every time.
* Require HTTP validation. Use an ETag of the actual outgoing bytes.
* Require HTTP validation. Use only the product edit timestamp as an intentionally incomplete validator. Check whether a scheduled price can change between edits.

Use unmodified browser HTTP caching. Archive observed HTTP responses, bytes of response bodies excluding headers, browser prices, fresh guest carts, decision receipts and time-stamped virtual screen observations. Record byte savings against the same no-store format. Include the pre-sale warm read. Treat request counts, transferred body bytes, computation at the store and correctly displayed alerts separately. The paired HTML comparison changes only markup under each cache policy. The cache policy comparisons change only headers and validation logic within each format.

## Merchant conditions and scoring

* Process a start action two seconds into an eligible sale.
* Delay the start action until two seconds after expiration. Test whether the price view and the stored modification date move together.
* Use a 99,999 KRW item price that loses free shipping. Its guest total should exceed the approved ceiling.

Check separate guest carts before opening, twice during the sale and after it ends. Use a three-second verification horizon in the local decision engine and a new cart for each candidate. No external accounts, messages, orders or customer data. A case earns display credit only for one calibrated exact screen appearance during the eligible interval, with full coverage under the 100 ms gap rule. Keep ambiguous traces. Do not extrapolate from three campaigns to a population or count paired readers as customers.

An independent OpenClaw fixture will test whether HTTP policies even reach an agent's application-level cache. It is separate from Chromium. No provider or live store is required.

## Follow-up on bounded reader responses

In a separate installed OpenClaw test, a single 240-item compact list fit the default tool output and exceeded an explicit 4,096-character cap. Six responses with 40 products each fit in the capped reader. The first split representation did not identify partial or mixed batches with identical timestamps. Add a page number, total and common content checksum. Rerun every panel with that overhead included. A missing page, mixed batch, stale timestamp or truncated output cannot earn a complete shortlist. These are offline fixture controls with simulated observation clocks. A checksum cannot establish seller identity.
