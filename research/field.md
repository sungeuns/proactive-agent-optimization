# Offer watches under merchant outages and delayed delivery

**Synthetic stress test.** The first evaluation uses 216,000 one-day watches. A second evaluation uses 43,200 fresh histories after inspecting the first results. No account, vendor behavior, store logs or price feed entered this experiment. Every rate and price is a scenario choice. The [local integration tests](../README.md) and [pilot](../pilot/plan.md) address other questions.

## Decision for a pilot

Start with a verified subscription and measure the merchant's revision lag, the cost of missed short sales and the final delivery delay. Add bounded recovery when a newer revision is announced ahead of its quote. Keep a periodic fallback for merchants with long silent outages. Reserve capacity for the receipt check. Treat hidden charges as unknown and show no firm price until the merchant can quote them. Rollback races remain a release risk even with a fresh quote.

## Frozen comparison

Each policy saw the same 43,200 holdout histories. **22,280** contained at least one qualifying time and **20,920** never qualified. The cap is four reads per history. A valid receipt requires a matching variant, currency, exact delivered amount and current permission at arrival. An early or late notification can be invalid even for an otherwise eligible history.

| Policy | Hits | Coverage | Within 15 min | Misses | Invalid receipts | Unauthorized | Extra receipts | Median / p95 delay (seconds) | Reads | Callback attempts | Requests |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Fixed | 7,967 | 35.76% | 173 | 14,313 | 2 | 0 | 0 | 4,972 / 19,891 | 148,549 | 0 | 148,549 |
| Naive push | 2,448 | 10.99% | 1,542 | 19,832 | 17,720 | 98 | 4,293 | 320 / 8,890 | 57,102 | 123,857 | 180,959 |
| Guarded push | 8,879 | 39.85% | 7,097 | 13,401 | 293 | 0 | 0 | 65 / 6,989 | 42,308 | 123,857 | 166,165 |
| Bounded | 10,257 | 46.04% | 7,141 | 12,023 | 293 | 0 | 0 | 120 / 21,159 | 112,148 | 123,857 | 236,005 |
| Adaptive | 11,719 | 52.60% | 9,029 | 10,561 | 40 | 0 | 0 | 302 / 9,885 | 114,689 | 123,857 | 238,546 |

Adaptive gained 1,601 histories and lost 139 against bounded, a net 6.56 percentage points. The paired difference was positive at all 54 held-out merchants. A 2,000-draw percentile bootstrap of whole merchants within seeds gives +6.04 to +7.08 points. That interval reflects synthetic store variation. It cannot quantify uncertainty about real stores. Adaptive hit rates by seed were 51.74%, 55.08% and 50.93%.

Adaptive reduced reads by 22.8% vs fixed while increasing total request attempts by 60.6%. Only 62,853 of 123,857 callback attempts reached the receiver in this deliberately severe outage model. We count all publisher attempts until permission expires, including retries, loss and attempts after a hit. This assumes a standing feed. Early unsubscribe, shared fan-out, subscription setup and bytes per message would change the cost. Dispatches and inbox receipts are separate counters. These numbers cannot establish financial or energy savings.

## Where it failed

| Challenge | Eligible | Fixed hits | Bounded hits | Adaptive hits | Adaptive timely | Adaptive misses |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Correlated outages | 1,581 | 780 | 406 | 447 | 150 | 1,134 |
| Checkout terms | 665 | 0 | 0 | 0 | 0 | 665 |
| Early correction | 2,007 | 2 | 521 | 521 | 521 | 1,486 |
| Flash sale | 2,378 | 14 | 924 | 1,096 | 1,096 | 1,282 |
| Unchanged | 0 | 0 | 0 | 0 | 0 | 0 |
| Offline device | 1,131 | 476 | 433 | 453 | 47 | 678 |
| Ordinary sale | 5,974 | 3,031 | 3,487 | 4,028 | 3,190 | 1,946 |
| Replayed hints | 939 | 488 | 536 | 653 | 580 | 286 |
| Quote replica delay | 1,427 | 731 | 482 | 973 | 776 | 454 |
| Restock | 2,358 | 1,245 | 1,546 | 1,521 | 1,265 | 837 |
| Second chance | 1,661 | 1,200 | 1,394 | 1,499 | 876 | 162 |
| Sibling variant | 0 | 0 | 0 | 0 | 0 | 0 |
| Withdrawal | 2,159 | 0 | 528 | 528 | 528 | 1,631 |

All 40 invalid adaptive receipts followed a correction. A queue delay up to 60 seconds can straddle a rollback. Of the 10,561 misses, 10,521 were silent and 40 had only invalid delivery. Eligible checkout challenges were cases with an undisclosed fee. A naive policy can guess a correct amount by chance. A guarded receiver cannot establish it. Fixed won under correlated outages. Restocks accounted for 96 of the 139 wins for bounded over adaptive. Extra retries can exhaust the cap before stock returns.

| Read cap | Fixed hits | Guarded push hits | Bounded hits | Adaptive hits | Adaptive invalid | Fixed / adaptive requests |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2 | 3,650 | 8,650 | 6,163 | 5,520 | 27 | 77,492 / 202,329 |
| 4 | 7,967 | 8,879 | 10,257 | 11,719 | 40 | 148,549 / 238,546 |
| 8 | 8,415 | 8,879 | 10,391 | 12,171 | 40 | 291,798 / 242,815 |

At two reads, scheduled recovery can spend the whole budget before a relevant push. At eight, the total request comparison reverses. The three budgets reuse the histories. They add no independent evidence.

## Follow-up after inspecting the holdout

We froze two changes and sampled **43,200 new histories** with seeds 13411, 21803 and 30509. The generator and challenge mix stayed fixed. Of these histories, 22,183 were eligible. The primary results above include none of these cases. This follow-up tests hypotheses suggested by the earlier failures.

* **Reserved** removes both scheduled slots when the cap is two. Event-triggered retries can still consume that budget.
* **Cached** additionally requires a final read from the same potentially delayed quote service. **Checkout** gives this same final read a stronger capability, bypassing the replica cache. It can see only the revision already in force at request time. It cannot recover an unknown charge or bypass downtime. Both variants suppress when no read is left. Both add three seconds between final read and display, and check permission and advertised expiry again at display.

| Cap | Policy | Hits | Within 15 min | Invalid | Final reads included | All reads | Requests |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2 | Adaptive | 6,133 | 4,405 | 42 | 154 | 78,221 | 204,953 |
| 2 | Reserved | 9,781 | 8,264 | 55 | 1,222 | 44,195 | 170,927 |
| 2 | Cached | 7,165 | 5,922 | 19 | 7,336 | 50,309 | 177,041 |
| 2 | Checkout | 7,165 | 5,922 | 8 | 7,336 | 50,309 | 177,041 |
| 4 | Adaptive and reserved | 11,893 | 8,692 | 55 | 1,863 | 112,960 | 239,692 |
| 4 | Cached | 10,933 | 7,917 | 19 | 11,109 | 122,249 | 248,981 |
| 4 | Checkout | 10,933 | 7,917 | 8 | 11,109 | 122,260 | 248,992 |

At cap two, reserving reads gained 4,823 histories and lost 1,175 against adaptive. At cap four, requiring checkout lost 960 hits against adaptive. The stronger read reduced invalid deliveries from 19 to 8 at the same hit count as cached. With checkout and a zero-second final gap, there were zero invalid deliveries. At a 15-second gap there were 58 at either cap. A fresh quote alone cannot protect against a change after verification. Measure or bound the final gap and test an atomic price reservation separately before making guarantees. No checkout or purchase was executed.

## Generator and scoring

The [case generator](../experiments/field_cases.py) assigns 800 histories per synthetic merchant. Three independent seeds (6101, 7823, 9461) each supply 60 training, 12 development and 18 holdout merchants. Products span mattresses, headphones, shoes, coffee, monitors and jackets in KRW, USD, EUR and JPY minor units. Watches start at midnight local time. Campaigns cluster around morning, noon and evening. Price ceilings are 72–95% of starting price. Sale prices are 56–88%. Flash windows last 60–900 seconds. Stock, entitlement, shipping, fees, hidden charges, cancellation, service downtime, device queues and revisions change which price can actually be delivered.

Repeated attempts can all fail inside the same store blackout. The publisher retries at offsets 30 and 300 seconds after simulated loss or missing acknowledgement. Replay challenges send up to five copies. We deliberately center merchant outages near campaigns. This is a stress distribution. Neither the percentages nor the delivery model have been fitted to public platforms.

The [runner](../experiments/field.py) processes a virtual clock. Only arrived hints and reads of currently published state inform decisions. Fixed checks at the midpoint of each equal time slot. Naive push reads the lagged public page for each received hint and trusts sticker price and stock. Guarded push deduplicates revisions, requires a matching known delivered quote, and checks authority and expiry at receipt. Bounded adds 06:00 and 18:00 checks. Adaptive adds retries on an observed version gap or service failure, skips obsolete hints and revalidates queues longer than 60 seconds. All reads, including failures and final verification, spend the shared cap. Timers and retries compete in chronological order.

A sweep over 15, 60, 120, 180 and 300 seconds used only train and dev. Development hits were 7,543, 7,908, 7,943, 7,964 and 8,025 respectively. The 300-second retry led on both splits and also had the fewest invalid dev receipts (29). We fixed it before evaluating held-out stores. A second retry waits three times the first interval. This choice partly reflects the generator's 300-second maximum quote delay.

The independent oracle intersects actual in-stock, entitled, matching and affordable revisions with consent and expiry. Intervals include their start and exclude their end. The grader counts a watch as eligible if any such interval exists, even when a service outage hides it. Coverage uses eligible histories. Latencies use first valid receipt minus first opportunity start, even across separate promotions. Timely means at most 900 seconds. Percentiles use nearest ranks among hits only. A false window has any invalid receipt. Unauthorized covers delivery after withdrawal or deadline. Duplicates count all receipts beyond the first and may overlap invalid counts. Each history can contribute at most one hit.

## Reproduce locally

~~~sh
python3 -B -m unittest discover -s tests -p 'test_field*.py'
python3 -B experiments/field.py --develop
python3 -B experiments/field.py
python3 -B experiments/field_followup.py
python3 -B experiments/field.py --check
python3 -B experiments/field_followup.py --check
~~~

The [primary report](../results/field.json) includes each split, scenario, product, seed, paired wins and alternate caps. The [sample](../results/field-sample.json) includes the first holdout row per challenge and ordered field names. The [follow-up report](../results/field-followup.json) covers fresh merchants and gap sensitivity.

Full local archives are `artifacts/bench/field.jsonl.gz` and `artifacts/bench/field-followup.jsonl.gz`. Each JSON line contains a case, oracle intervals and traces for all primary arms at four reads or all follow-up arms at both caps. Times are seconds. Packets hold attempt time, revision index and arrival time (−1 means loss). Queries hold time and revision index (−1 means error). Receipts hold time, amount and revision index. Oracle intervals hold start, stop and total. The report records the uncompressed SHA-256. Each archive has its own compressed checksum beside it. Both check commands rebuild results without writing, compare published fixtures and verify any existing archives.
