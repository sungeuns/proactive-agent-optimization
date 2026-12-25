# Can a sale signal beat two scheduled checks?

**The answer changes with delivery reliability and the cost of a missed deadline.** In the synthetic grid, a signal plus one calendar check caught the most offers before expiry. Two scheduled checks produced 48 more receipts within 15 minutes. On the subset where every signal arrived fresh, using both reads in response to the signal won on both measures.

All observations come from a deterministic simulator. The five capability profiles are fictional. No commercial account, real webhook, browser, push service or customer's device was used by this experiment. [Vendor documentation and proposed pilots](agents.md) are separate evidence.

## Reproduce

Run from the repository root with Python 3.10+ and no third-party dependencies.

```sh
python3 -B experiments/policies.py
python3 -B experiments/test_policies.py
python3 -B experiments/policies.py --check
```

The first command regenerates [the report](../results/policies.json). The last one compares the exact serialized bytes without updating the file. The [tests](../experiments/test_policies.py) recompute all five policies' hit and timely counts using direct interval intersections without the merchant reader, delivery logic or grader. They also check the independent fixed case labels, budget invariants, permission boundaries, duplicates and the analytic random control.

## The 375-row feasibility pilot

The [scenario runner](../experiments/policies.py) crosses five capabilities, five publication surfaces, three user intents and five fixed cases. Each row in `pilot.rows` records all four identifiers, readability, the oracle label, counts and first valid delay. These are five contrasting cases per cell rather than repeated draws of the same scenario.

| Synthetic profile | Behavior when supported | Other surfaces |
| --- | --- | --- |
| browser | Read the visible price every six hours | Same across all surfaces |
| schema | Use machine-readable offers on B through E | A is unreadable for this profile |
| planner | C adds reads at 12:02 and 12:12 against a noon announcement | Six-hour baseline |
| feed | D supports an hourly update reader | Six-hour baseline |
| subscriber | On E, wake on a fresh signal and recheck ten minutes later | Six-hour baseline |

A is a human-readable offer. B adds structured data. C, D and E separately add a schedule, an update feed or a subscription to B. The simulator models capabilities, not parsing accuracy. The [separate parser experiment](../experiments/prices.py) exercises actual HTML. The observer acts only on explicit watches. Browse and interest are no-alert controls. Each case has a 45-minute offer unless cancelled. The five cases are on-time, 20 minutes late, 30 minutes early, cancellation, and eight-minute replication lag with two duplicate hints. The baseline polling phase is fixed independently for each case and reused across profiles.

There were **75 hits out of 100 positive windows**, with 28 under 15 minutes. All 275 negative windows stayed silent by design. Four positive windows on unreadable schema-A are counted as misses in the overall funnel and marked `readable=false`. An integration-level report should list them separately. The watch on feed-D caught 4/4 using 120 reads across five cases. Subscriber-E caught 4/4 using ten reads and seven callbacks. Those costs and capabilities differ, so this pilot cannot rank the channels fairly.

## Paired two-read experiment

Use one 24-hour clock and the same offer for every policy in each pairing. The actual start moves by −60, −10, 0, +3 or +60 minutes relative to the noon announcement. Cross the following conditions with each shift.

- Duration of 5, 45 or 180 minutes.
- Signal lag of 0, 2, 20 or 60 minutes.
- Storefront replication delay of 0, 8 or 30 minutes.
- Signal loss of 0% or 20%. Every fifth lane loses the hint in the loss panel.
- 120 lanes. Periodic checks use evenly spaced six-minute phases. Blind checks use two distinct uniformly sampled minutes from the day. The seed starts at 25122026 and advances once per timing cell. Both loss settings reuse the same blind schedule.

This gives **43,200 matched scenarios and 216,000 policy evaluations**. An approved watch starts before the sale. The deal qualifies when the exact Q variant is in stock at a delivered price of KRW 700,000. Each candidate read produces a receipt one minute later if valid. The receipt must arrive before expiry. Timely means less than 15 minutes after actual onset. The policy suppresses duplicates and checks permission through delivery. Delays p50 and p95 use nearest ranks among hits. They exclude misses, so read them alongside the hit counts.

| Policy | Reads reserved for each offer | Hits | Timely | Reads used | Callbacks received | p50 / p95 min |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Random | Two blind minutes | 3,720 | 246 | 86,400 | 0 | 74 / 170 |
| Periodic | Twice, twelve hours apart | 4,016 | 320 | 86,400 | 0 | 79 / 169 |
| Scheduled | 12:02 and 12:12 | 15,360 | 12,480 | 86,400 | 0 | 13 / 63 |
| Push | At signal receipt and ten minutes later | 17,280 | 10,800 | 58,320 | 38,880 | 11 / 31 |
| Hybrid | At signal receipt and at 12:12 | 19,152 | 12,432 | 72,360 | 38,880 | 13 / 73 |

All rows in this table have 43,200 eligible windows. A hint older than 30 minutes cannot initiate a read. Missed or stale callbacks leave unused read slots. Two reads are charged if two planned times coincide. The simulator finishes the assigned reads even after a positive result to preserve the budget comparison. Real implementations may stop sooner. A subscription, its renewal, a callback and a read have different resource costs. Callbacks count delivered attempts before freshness filtering. Lost network attempts, cryptographic work, user notifications and compute prices are outside this accounting.

For a rough request-cost comparison, let one callback cost **c** reads. Push costs 58,320 + 38,880 × c, compared with 86,400 for scheduled checks. Push uses fewer read-equivalent resources when **c < 0.7222…**. Hybrid's analogous boundary is **c < 0.3611…**. These thresholds compare resource totals only. Choose the policy by also pricing missed windows, untimely alerts, unwanted interruptions and setup overhead.

### Exact budget comparison

Restrict the panel in advance to loss-free delivery with signal lag of at most 30 minutes. This leaves **16,200 opportunities**, with exactly 32,400 reads per policy. Push and hybrid each also received 16,200 callbacks. A win means the policy caught the offer and random missed it on the same clock. A loss means the reverse.

| Policy | Hits | Timely | Wins vs random | Losses vs random |
| --- | ---: | ---: | ---: | ---: |
| Random | 1,391 | 90 | 0 | 0 |
| Periodic | 1,506 | 120 | 1,219 | 1,104 |
| Scheduled | 5,760 | 4,680 | 4,921 | 552 |
| Push | 9,600 | 6,000 | 8,474 | 265 |
| Hybrid | 8,040 | 5,520 | 7,039 | 390 |

Conditioning on fresh delivery favors the event route. The full panel retains failures. With 60-minute signal lag, push produced 0/10,800 hits because of its explicit freshness gate. In the same panel the scheduled policy caught 3,840. With 30-minute storefront lag, every policy had zero timely receipts even with prompt callbacks. When the sale lasted three hours, hybrid caught 9,504/14,400 and scheduled caught 8,640/14,400. The justifiable next experiment is to vary recheck delay and calendar fallback, keeping the same number of read slots.

### Uncertainty and the blind control

For each day with **k** valid read minutes, the closed-form probability of a random hit is 1 − (1440 − k)(1439 − k)/(1440 × 1439), where k is the larger of zero or duration minus replication delay minus one delivery minute. Across the equally weighted grid this gives 8.75%, compared with 8.61% in the fixed-seed sample. Sampling the random comparator introduces variation. The grid weights, deterministic loss pattern and fallback time are modeling choices. Trial lanes share clocks, eligibility rules and delivery assumptions. These counts do not support confidence intervals about actual users or providers.

## Failure controls and the limit of rechecking

The 21 independent case labels in `controls.rows` include stock reopening, expiration exactly at receipt, replay after the 30-minute freshness boundary, duplicate storms, loss, wrong currency or size, fees, delayed replication, cancellation, absent or withdrawn consent and revocation during delivery. A deliberately faulty in-memory comparator treats every incoming hint as a valid deal. It sends nothing externally.

| Policy | Hits out of 11 valid opportunities | False windows out of 10 | Duplicate valid receipts | Invalid receipts |
| --- | ---: | ---: | ---: | ---: |
| Recheck the page and permission | 5 | 1 | 0 | 1 |
| Trust every hint | 7 | 10 | 12 | 13 |

The checked reader intentionally fails one adversarial case. The independent ledger says the sale was cancelled, while the hint and page still advertise it. A page recheck cannot detect two sources sharing the same error. The recommended deployment experiment is to compare an independent, authoritative offer revision against the hint immediately before sending. If evidence conflicts, hold the alert and measure the resulting misses. Never conflate this synthetic failure with a defect in a commercial product or an integration test of the repository's live protocol path.
