# Does one extra quote read help after a restart?

When callback processing resumed with 30 seconds of the discount left, one opt-in read per still-active watch recovered 36 first-sale windows. Eighteen of those watches would have received a later offer anyway. The net gain was **18 additional watches with a receipt for 180 additional quote reads**. Returning after the sale had ended could not recover the original price.

The [experiment](../experiments/reconnect.py) ran only on loopback HTTP and temporary SQLite stores. All offers, prices, grant choices, faults and times are synthetic. The outcome is an inbox commit. No model, real user's device, commercial service, purchase or external callback was involved. This is an optional experimental policy. The reference runtime retains its existing behavior.

## Matched comparison

For each row of the table, both policies ran the same 960 histories on new databases, including 714 negative controls. Each panel has 192 SKUs, 1,536 changes after initial publication and twelve restarts. The design reused the sixteen [reliability scenarios](reliability.md) and their deterministic fault schedules. All three panels together executed 5,760 histories. Reuse across policies and timings makes them matched comparisons.

| Panel | First windows caught / 108 | Watches served / 246 | Missed watches | All quote reads | Delivery attempts per policy |
| --- | ---: | ---: | ---: | ---: | ---: |
| Seed 20261225, resume at 390 | 72 → 108 | 228 → 246 | 18 → 0 | 3,660 → 3,840 | 2,988 |
| Seed 20270113, resume at 390 | 72 → 108 | 228 → 246 | 18 → 0 | 3,660 → 3,840 | 2,988 |
| Seed 20270113, varied return | 24 → 36 | 160 → 166 | 86 → 80 | 3,342 → 3,582 | 2,664 |

Arrows run from ordinary dispatch to dispatch followed by one opt-in read. Both fixed-time panels give the same totals because the seed changes order, product type and price, while the scenario balance and eligibility rules stay fixed. The repeated seed in the timing comparison keeps prices and assignments constant.

- **First window.** At virtual second 390, 108 broader-budget watches are waiting for revision 5 with a qualifying price and permission through second 420. A receipt for the later revision 7 does not count toward this outcome.
- **Watch served.** A separate fixed table identifies 246 users with at least one eligible opportunity during the timeline. This includes the brief setup sale and the later, tighter-budget sale. A one-shot watch can count once. Missing a qualifying window during downtime still counts against this measure.
- **Negative controls.** The 714 histories without an eligible opportunity include cancelled, expired, withdrawn during verification and over-budget cases. They remain in cost totals. No panel recorded an unexpected alert, duplicate receipt or revived registration. The experiment also checks the prescribed revision, amount, SKU, kind, stock, validity and virtual receipt time for each observed outcome.

## Why 324 additional reads cost 180 net reads

At second 390 the receiver drained queued hints, applied pending cancellations and honored expiry. In the experimental arm a separate one-use permission covered each synthetic enrollment. The receiver consumed that permission once, skipped 636 inactive or expired grants, then checked 324 active ones. It checked the grant before fetching and again at the inbox transaction. A failed extra read never scheduled another one. Ordinary signed callback retries remained unchanged.

Of the 324 GETs, 48 recorded an immediate receipt, 168 found a previously observed revision, 24 fell behind a newer authenticated signal, 60 found ineligible terms and 24 failed to obtain a complete quote. Thus 276 produced no immediate receipt. Completing a watch or recording the current revision avoided 144 later verification reads. Both arms still attempted 2,988 webhook deliveries. The net increase was 180 reads, or 10 reads per additional watch served. This includes setup and negative cases. It is a count of requests and excludes compute, storage and device costs.

The extra read caught all 36 prices whose callbacks were aged out, permanently rejected or repeatedly unavailable. This is possible because a dedicated quote request still worked even where callback delivery failed. Of the 48 immediate receipts, 18 were new and 30 arrived earlier. The final 12 of those 30 advanced by only one second after a temporary delivery failure.

The [version ordering fix](handoff-fixes.md) separates older quotes from duplicate reads. Replaying all panels changed the diagnostic split only.

## Return time sensitivity

The receiver and merchant are restarted with durable state. In the varied panel, merchant changes and user cancellations stay on their original timeline, and the dispatcher resumes at virtual seconds 390, 391, 400, 419, 420, 425, 449, 450, 461, 480, 696 and 3,600, one per wave. This models interrupted processing with a working control channel. The replay does not block all network activity. The original short HTTP 413 and transient failure injections apply at second 390. Persistent 503 failures and the 300-second hint-age rule continue at later returns.

The extra read served **six additional watches** and moved seven existing receipts earlier. The receiver skipped 681 inactive or expired grants. Of 279 one-time GETs, 266 produced no immediate receipt. Overall cost rose by 240 reads, or **40 net reads per additional watch served**. Both policies still attempted 2,664 callback deliveries apiece. Every gain occurred before second 420. Recovery exactly at 420 saw the corrected quote. Recovery at 3,600 found all remaining grants expired and triggered zero additional reads.

In the JSON, `missed_histories` counts eligible watches with no receipt and `v5_missed` counts the lost first windows. The separate `missed` field checks the implementation against expected behavior for that particular interruption. A correctly suppressed stale callback may still correspond to a missed sale.

The timing distribution was chosen to exercise boundaries. It cannot establish how often a second read is worth its cost in the field. An actual deployment would need separate authorization, an observed downtime distribution and a cost per successful recovery. There is no recurring poll or automatic enrollment.

## Reproduction

Use Python 3.10+ from the repository root. The [quick checks](../tests/test_reconnect.py) cover permission, withdrawal during a read, late recovery, correction boundaries and consistency of the [stored panel results](../results/reconnect.json). The full comparison runs two local workers. The final command independently checks the original experiment against its unchanged report.

```sh
python3 -B -m unittest discover -s tests -p test_reconnect.py -v
python3 -B -m experiments.reconnect --check
python3 -B -m experiments.reliability --check
```

To intentionally refresh the comparison only, use `python3 -B -m experiments.reconnect --save`.
