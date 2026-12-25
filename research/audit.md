# Check what a personal agent can learn from your store

A queen mattress costs KRW 680,000 on the product page and KRW 710,000 with shipping. A shopper asked for one alert at KRW 700,000 or less. The product page would prompt a false alert. The audit identifies the mismatch and also checks whether fixing it breaks another offer.

**[Open the merchant audit](../docs/audit.html)** in a browser, or run the same [decision code](../docs/audit-core.js) under Node 20+. It works offline. The page uses no upload, storage or tracking service. The tool never visits merchant URLs. No package installation is required.

## Ten-minute evaluation

1. Pick one test region, shipping class, variant and buyer entitlement. Use a synthetic price ceiling. Capture a checkout reference from an independently maintained source. A second copy of the same stale page cannot detect a shared error.
2. Compare your current and proposed quote readers against the same frozen offer. Hold the shopper, inventory and checkout fixed. Repeat with an affordable quote, a high price, a sold-out item, an exact expiry and a price correction. Use the real transaction time of each observation. Do not pair a price from yesterday with a live checkout today.
3. Remove customer and merchant identifiers, locations, account details, text, tracking parameters and credentials. Give each row a local opaque alias. Never use a real user's private budget. Keep actual retailer inputs in protected local storage away from the public site and Git.
4. Open the sample to see the file format. Load your JSON or paste it in the editor. Inspect **incorrect alerts** first, then missing evidence and any previously correct decisions lost after the change. Select an issue to find affected row numbers. Match each number back to the local source.
5. Change one thing at a time. Start by disclosing the amount including delivery and required fees. Run the same rows again. Measure actual notification and purchase outcomes separately with consent. The [reader comparison](audit-bridge.md) demonstrates why two agreeing APIs alone are insufficient.

~~~sh
node tools/audit.cjs --sample | node tools/audit.cjs -
node tools/audit.cjs --require-clean examples/audit-clean.json
node --test tests/audit.test.cjs
~~~

The first command produces a 12-row example with four gains, one regression and one unobserved pair. The second uses a [small clean control](../examples/audit-clean.json). Supply your own local path or pipe JSON to the [command](../tools/audit.cjs) with a single dash. The exit status is 0 for valid input in normal mode. Invalid input or a failed read returns 2. With `--require-clean`, a valid audit returns 1 if any pair is unobserved, if either eligible or negative controls are absent, or if any proposed snapshot differs from checkout. Strict mode writes the diagnostic report even when the gate fails. This gate can be used as a CI step on a synthetic regression corpus. It checks only the tested cases.

## Compact interchange format

A UTF-8 JSON array holds 1–1,000 rows and occupies at most 1 MiB. Use positive integer literals up to 9,007,199,254,740,991. Decimal points, exponents, duplicate keys and additional fields are rejected. Use the text parser before the scorer to avoid losing the spelling of a number. All times are Unix seconds. The comparison treats the stated observation instant as the proposed display time.

~~~json
[{
  "id":"offer-1", "at":1800000000, "sku":"Q", "currency":"KRW", "ceiling":700000,
  "checkout":{"sku":"Q","currency":"KRW","total":710000,"stock":true,"version":4,"valid_until":1800000600},
  "before":{"sku":"Q","currency":"KRW","total":680000,"stock":true,"version":4,"valid_until":1800000600},
  "after":{"sku":"Q","currency":"KRW","total":710000,"stock":true,"version":4,"valid_until":1800000600}
}]
~~~

| Field | Contract |
| --- | --- |
| id, sku | Unique row alias and expected exact variant. Use 1–64 ASCII letters, digits, dot, underscore or hyphen. Exclude single and double dot aliases. |
| at, ceiling, currency | Frozen display second, maximum delivered amount in currency minor units, three uppercase currency letters. No exchange conversion. |
| checkout | Independent current offer at this instant. Unknown total, absent evidence, wrong scope and expired truth exclude the entire pair. |
| before, after | Original and proposed quotes. Use null for a completely unavailable observation. A null total within an observed quote means mandatory costs were undisclosed. These two situations are counted separately. |
| total, stock, version, valid_until | Amount including all required charges, literal boolean availability, monotonic revision and exclusive expiry. Validate merchant identity and regional scope before projecting a public response to these six quote fields. The other two are sku and currency. |

## Reading a report

The imagined shopper already authorized one price alert. A proposed alert needs the requested SKU and currency, a current positive total at or below the limit and stock. A hit also requires a checkout match on actual payable total and availability. The scorer counts an unavailable candidate as unknown if either snapshot is missing. It suppresses a disclosed snapshot with an unknown total. A version mismatch remains diagnostic even if terms match. A real signed hint imposes the [stronger minimum revision check](../PROFILE.md). This one-instant test has no hint history.

An incorrect price on an otherwise eligible offer counts as both an invalid alert and a missed opportunity. A miss is every eligible row without a hit. A negative case with no proposal counts as quiet. Unknown pairs are excluded from both sides and every denominator. Coverage is hits divided by eligible rows. An empty denominator gives no estimate. Exact quotes match all six fields on comparable rows. There is no composite quality score that lets extra hits cancel out a wrong price.

The output includes counts, paired gains and losses, row numbers, eligibility, proposal outcomes and issue codes. It omits raw input identifiers, prices and timestamps. The per-row outcomes may still reveal commercial information, so review exports before sharing. Browser file access and local CLI files remain under the operator's control. Use synthetic evidence for public issues.

The [independent bridge test](audit-bridge.md) and [merchant-side experiment](merchant-changes.md) are separate studies. Neither verifies the identity of a data source supplied by the audit user, consent, transport security, consumer delivery, uptime or financial returns.
