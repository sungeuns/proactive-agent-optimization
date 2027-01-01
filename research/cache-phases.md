# When can a short offer survive two caches?

[Model](../optional/cache_phases.py) · [Counts for each condition](../results/cache-phases.json) · [Independent replay tests](../tests/test_cache_phases.py)

An agent can ask for a price every minute yet learn about a sale only after the price has gone back up. In one constructed example, two ten-minute caches yielded **630 timely displays out of 3,600 possible opening seconds**. Moving the shared cache refresh one second after a common poll reduced that to **zero**, with exactly the same request counts. This is a test of clock alignment. The frequencies of these configurations in deployed systems are unknown.

## Fixed user polling budget

Assume a standing public catalog monitor, a previously approved watch and a single drop from 900,000 to 700,000 KRW for the requested in-stock variant. Each trial has one opening. The announcement contains no future times. The monitor nominates a price only when it first sees the lower amount. The agent confirms that candidate against a separate ideal current source once. If rejected it stays quiet. If accepted, the notification appears after an assumed delay. The scorer requires an exact current quote at display, strictly before expiry.

The following comparison holds the user polling period at 60 seconds, the sale at 120 seconds, and the delay at 15 seconds. All time columns use seconds. The three middle outcome columns and the last column count starts out of 3,600. An opening with no observed low price never triggers confirmation.

| Agent TTL | Seller TTL and fill | GETs / hour | Origin reads / hour | Confirmations | Withdrawn at check | Expired in transit | Timely |
|---:|---|---:|---:|---:|---:|---:|---:|
| 0 | 0 | 60 | 60 | 3,600 | 0 | 0 | 3,600 |
| 900 | 0 | 4 | 4 | 480 | 0 | 60 | 420 |
| 600 | 900 on demand | 6 | 3 | 360 | 0 | 45 | 315 |
| 600 | 600 aligned | 6 | 6 | 720 | 0 | 90 | 630 |
| 600 | 600 one second after | 6 | 6 | 720 | 720 | 0 | 0 |
| 0 | 600 one second after | 60 | 6 | 720 | 354 | 90 | 276 |

For example, a shared cache refreshes at seconds 1 and 601. An agent makes GETs at 0 and 600. A two-minute sale starting at second 0 is visible to the shared cache at second 1. At second 600 the agent finally sees that old price. All 720 checks triggered in that row are too late. A live confirmation prevents those stale notifications. The table also shows the separate risk of a quote expiring **after** confirmation.

Reducing the agent TTL alone can increase network traffic without any extra origin reads. A direct poll every 900 seconds has the same sample times and opportunities as a poll every minute with a 900-second agent cache and no seller cache. The extra 56 local polls in the latter case learn nothing. For a one-hour sale every policy in this grid succeeds at every phase. There is no pooled estimate of lift.

## What the model assumes

- Each policy gets every integer opening phase over one hour. Polling continues past the hour if needed. The 120 configurations combine polling every 30, 60 or 300 seconds with independent agent and seller lifetimes of 0, 60, 600 or 900 seconds. Each positive seller lifetime has three fill policies. Sale lengths are 30, 60, 120, 300, 900 or 3,600 seconds. Confirmation and device delivery together take 2 or 15 seconds from candidate observation. Confirmation samples the current value at the start of that delay. All requests succeed. These parameters are stress cases.
- An application cache miss makes one HTTP GET. The time between GETs is the smallest positive multiple of the poll period at least as long as the agent lifetime. A dedicated seller cache refills on demand at the first GET at or after expiry. Its period rounds the seller lifetime up to a positive multiple of the GET period. A shared snapshot instead refreshes independently every seller lifetime, starting at second 0 or 1. Shared reads are system costs and may serve many monitors. Both caches are warm from previous activity. Simultaneous changes precede refresh and then polling.
- Only the offline scorer sees the opening and cutoff. It finds the first origin sample at or after the opening, then the first GET at or after that sample. A newer sample may already have replaced it. The observed sample must still lie within the sale to count as a candidate. Sampling repeats over the least common multiple of both periods, which divides 3,600 exactly in this grid. The reported change lags describe a persistent step, measured to discovery, with nearest-rank percentiles.
- In a separate negative control the low price ends and a new watch starts at the same second. The existing catalog monitor continues. With 60-second polls and a 900-second agent cache alone, 3,360 of 3,600 possible withdrawals leave the next poll reporting the old low price. A fresh direct check rejects every one by assumption. This control measures exposure to stale suggestions. It cannot estimate a real checkout's own failure rate.

[OpenClaw](https://docs.openclaw.ai/tools/web-fetch) documents a 15-minute result cache and a zero setting to disable it, plus potentially independent provider caches. [Shopify Catalog](https://shopify.dev/docs/agents/catalog#usage-guidelines) limits caching of price and availability to ten minutes when necessary. That limit is not an observed default. The two numbers motivated separate sensitivity values. No Shopify results or live customer data enter the model. The shared snapshot represents a separately maintained data source. It need not behave like an HTTP intermediary that forwards age information.

## Body bytes and requests

Every full public response in the model contains a 56-byte ASCII JSON body. Only the six-digit amount changes. We report the seller-to-client and origin-to-seller legs separately for continuous monitoring, excluding confirmations. No headers, compression, retries, or connection overhead are included.

A separate conditional GET control repeats a two-minute sale once each hour. The client starts with the last validator of the previous hour and requests the current representation at every poll. With a stable [ETag and If-None-Match](https://www.rfc-editor.org/rfc/rfc9110.html#section-13.1.2), the server returns 304 when unchanged and 200 on a transition. At one-minute intervals each hour has 60 GETs either way. Two full responses and 58 responses without bodies reduce payload from **3,360 to 112 bytes**, with identical information. This model assumes that only the price changes. The ratio applies to response bodies alone. At five-minute polling, only 1,440 of 3,600 phases sample the sale at all. Validators cannot recover an unobserved interval.

A response with [no-cache](https://www.rfc-editor.org/rfc/rfc9111.html#section-5.2.2.4) ordinarily requires successful HTTP validation before reuse. A tool that reuses extracted text may never issue that HTTP request. Check the number and timing of actual GETs before changing response headers. Keep personalized cart responses out of the shared monitor. [WooCommerce's Store API guide](https://developer.woocommerce.com/docs/apis/store-api/) also explains when session totals require recalculation.

## Counterexample from a recorded update clock

We reused the [French Ministry of Economy's 2025 fuel archive](https://www.prix-carburants.gouv.fr/rubrique/opendata/) under the [Open Licence](https://www.etalab.gouv.fr/licence-ouverte-open-licence/), with the [existing station-week conventions](station-history.md). For each held-out week, we score only the first qualifying unchanged total. A new total, unavailability or the week boundary ends that window. An even lower price ends the original exact quote too. This explains why 118 intervals under an hour exceed the 43 earlier windows measured until loss of eligibility. Of the 14,448 qualifying weeks among 50,995, a total of 4,580 first windows reached the end of observation without another recorded change.

With 60-second polls starting on the week clock and a 15-second delay, the no-cache model scored 14,440 exact displays. A 900-second agent cache alone scored 14,411, including 14,269 within 900 seconds of opening. These are reconstructed intervals from timestamped updates with carried-forward prices. They do not identify promotion durations, actual API visibility or a buyer's device experience. Repeated station-weeks can refer to the same location.

## Reproduce

The first two commands use only stored aggregates and the Python standard library. The optional last command replays the historical transfer with the [pinned local archive](station-history.md#reproduce). Use `--save` in a separate checkout to regenerate the combined report.

```sh
python3 -B -m optional.cache_phases --check
python3 -B -m unittest discover -s tests -p test_cache_phases.py
python3 -B -m optional.cache_phases --archive
```
