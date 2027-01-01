# Check one public offer before a promotion

[Open the inspector](../docs/replay.html#offer) · [한국어로 검사](../docs/replay.html?lang=ko#offer) · [Full replay rules](replay.md)

A store advertises a KRW 680,000 queen mattress. Its page says delivery is free. Checkout charges KRW 30,000. An agent with a KRW 700,000 ceiling could show a discount that the shopper cannot buy. Try the first example. The corrected offer makes the agent stay quiet. In the second example, an omitted fee hides a valid offer. Adding KRW 20,000 brings the delivered total exactly to the ceiling.

## Use a page you control

1. Run `python3 -B tools/pack_replay.py` to create three portable files. Open `artifacts/OfferWatch-Check.ko.html` for the Korean inspector or `artifacts/OfferWatch-Replay.html` for the full replay. Choose **Start with my data**. Use `artifacts/OfferWatch-Timing.ko.html` separately for [future dates](opening.md).
2. Paste saved public HTML, an inline script or a raw JSON-LD block. Strip identifiers unrelated to the public product, tracking data, keys and personal information first. Enter the exact SKU and when the page was observed, including a time zone. Use **Inspect current offer** to check the extracted terms. If needed, use **Fill proposal from page**, then update the proposed values from the seller's planned catalog.
3. Enter all mandatory charges in the price and fixed shipping, and a synthetic test ceiling. Use a separate source to establish whether this offer can be bought at one total from the observation until the stated end, then is unavailable through hour 24. A higher price after a sale counts as a different total. When the history is more complex, use [multiple checkout windows](replay.md). Unknown is the default. Confirmed unavailable throughout is a separate answer.
4. Compare the two readings. The same simulated watch, check time and delay apply to both. A valid display requires the exact checkout total at the display instant. A blind spot is a customer-specific rule that was never recorded. No software can establish independence if checkout labels were copied from the page.
5. Download only the **proposed JSON-LD** or explicitly replace the input of the replay below. The public fragment carries the SKU, item amount, rate, currency, country, stock and expiry. Incorporate the verified terms into your existing product. Preserve names, eligibility, descriptions, links, returns and every other merchant obligation. Appending a second conflicting offer would make the next inspection ambiguous. The local replay input includes the test ceiling, SKU and checkout terms. Keep it private.

The inspector runs a single deterministic structured-data reader twice on current and proposed terms. No visible price is inferred from unstructured HTML. This comparison can change the information content. For an experiment that holds visible terms constant and varies only the presence of the script, see the [72 browser trials](markup-browser.md) and [paired HTML study](markup.md).

## Reader boundaries

- The source reader accepts inline `application/ld+json` data or raw JSON. A separate document owns an inert template. Its nodes never enter the live page. The browser does not retrieve remote data, execute the merchant's JavaScript, persist input to browser storage or render source as part of the report. A client-side product may be absent from saved HTML. Raw JSON must preserve the same lexical restrictions as the CLI. Input limit is 1 MiB. At most 32 script blocks, 1,024 visited containers and a JSON nesting depth of 16.
- Select one exact Product SKU and one Offer at that SKU. Support root Product, lists, @graph, ProductGroup.hasVariant and isVariantOf links. Follow only unambiguous fragment references such as #shipping within the **same block**. Missing definitions, a wrong target type, duplicate definitions or a second price at the selected SKU are rejected. [Observed example patterns](offer-corpus.md) · [Variant transfer test](variant-transfer.md)
- Use a public fixed domestic quote for one new item with known buyer eligibility and a single unconditional shipping rate. Choose Korea and KRW or the United States and USD. The price plus shipping must include all taxes and mandatory charges. For USD the operator must explicitly confirm this. Never apply an unresolved state tax, member price or regional charge by guesswork. The reader does not interpret arbitrary linked data, vouchers, quantity tiers, return terms or delivery times. Non-price metadata can be ignored. Unsupported conditional fields stop the comparison. [Offer vocabulary](https://schema.org/Offer) · [Shipping structure](https://schema.org/OfferShippingDetails)
- Enter a positive item price. Write zero for free shipping. Amounts in the inspector and conversion jobs use **whole won or dollars with up to two decimal places**. Use decimal strings or raw JSON numbers. A whole-won amount may have one or two zero fractional digits. Preserve the source digits before parsing. Exponents, fractional won, excess digits, duplicate decoded keys and unsafe totals are rejected. The normalized replay uses integer won or **cents**. InStock qualifies, OutOfStock and BackOrder stay quiet. Missing shipping remains unknown. A missing required field produces a diagnostic. A missing script in an inspected page is a failed extraction. An unobserved page is unknown.
- This test interprets [validThrough](https://schema.org/validThrough) as an exclusive end. Provide a complete date and time with Z or a numeric offset, e.g. `2030-01-01T09:30:00+09:00`. No midnight assumption for a date-only priceValidUntil. A current offer may already have expired. A proposed price must remain valid past the check. A 24-hour permission starts at observation, with no further reads. For independent revocation, conflicting prices, multiple sales or other schedules use Replay.
- The output is an experimental projection. It does not validate every Schema.org term or promise search eligibility, synchronization, alert delivery or conversion. See [Google's merchant listing requirements](https://developers.google.com/search/docs/appearance/structured-data/merchant-listing).

## Run on a catalog change in CI

For a US job set `"scope":"USD-US-all-in"` after confirming the fee assumptions. The default is `KRW-KR-all-in`. The first US sample recovers a missing expiry. The second corrects a one-cent shipping discrepancy. The [USD transfer](us-transfer.md) tests six published examples. For raw seller dates and declared flat fees, see the [catalog compiler](prepare-catalog.md).

~~~sh
node tools/offer.cjs --sample-us | node tools/offer.cjs --replay - | node tools/replay.cjs --require-clean -
node tools/offer.cjs --inspect-us A1 2030-01-01T09:00:00-05:00 product.json
~~~

From the repository root on Node 20+, the first pipeline passes with one recovered alert and one prevented wrong price. The second fails the release gate because the price expires exactly at display.

~~~sh
node tools/offer.cjs --sample | node tools/offer.cjs --replay - | node tools/replay.cjs --require-clean -
node tools/offer.cjs --sample | node tools/offer.cjs --replay - | node tools/replay.cjs --require-clean --delay 1800 -
~~~

Use `node tools/offer.cjs --sample` for the complete two-job input. Supply 1–1,000 jobs as a JSON array. Each job has sku, at, ceiling, current, proposed and checkout. Current is an array of parsed JSON-LD blocks. One array-valued script inside that list remains an array. Use an empty list only for a page with no observed script and null for no capture. Proposed has price, shipping, boolean stock and until. Checkout is null for unknown, false for unavailable throughout, or an object with total and until. Keep the input and normalized replay output private. The CLI accepts a filename or standard input via `-`. Use raw JSON-LD for the CLI. HTML extraction is browser-only.

~~~sh
node tools/offer.cjs --inspect Q2 2030-01-01T09:00+09:00 product.json
node tools/offer.cjs --product one-job.json
node tools/offer.cjs --replay jobs.json | node tools/replay.cjs --require-clean -
~~~

Inspection returns zero when all required terms are readable, one for a diagnostic including backorders and expired prices, and two for rejected input. Readable offers may still be unavailable or disagree with checkout. A proposal takes exactly one job. Conversion rejects the entire batch on an unsupported job. The final replay gate requires both positive and negative observations. A single example can never establish full coverage.
