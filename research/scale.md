# Can a store improve timely alerts and reduce wrong displays together?

**Yes in this simulation, provided the final check is close to display.** Over 100,800 new histories, timely coverage rose from 40.58% to 44.39% against the existing adaptive reader. Invalid displays fell from 143 to 10. With 15 seconds between the last check and display, invalid displays rose to 148. The price of a short final gap and the distribution of actual delivery times still need measurement.

The [runner](../experiments/scale.py) uses Python 3.10+ with no network, models or merchant data. The [saved output](../results/scale.json) includes every arm, seed and scenario. Run the fast [boundary tests](../tests/test_scale.py) and the optional full reproduction below. Omit `--check` to regenerate the report.

~~~sh
python3 -B -m unittest discover -s tests -p test_scale.py -v
python3 -B -m experiments.scale --check
~~~

## Plan fixed before running these seeds

Use the unchanged [synthetic generator](../experiments/field_cases.py), holdout indices 72–89, 800 histories each, with new seeds 81173, 82183, 83189, 84191, 85193, 86197 and 87199. This gives 126 simulated merchants and 100,800 histories. All arms share every history and its independent eligibility ledger. Keep the 13 scenarios, callback losses, service outages, offline devices, real charges, stock and timing. Use four reads per watch including errors and final checks, the existing 300-second retry policy, one display at most and the inclusive 900-second deadline measured from the first opening. Count all callback attempts separately and include them in total requests.

The primary comparison is **disclosure, a fresh source and a final checkout read with a one-second display gap** against the existing adaptive policy. Success needs more eligible watches receiving a valid alert by the deadline and fewer invalid displays overall. Compare both raw counts and timely displays per request. Test a tenfold and hundredfold claim on each metric separately. A tenfold reduction in invalid displays requires at most one tenth as many errors and a nonzero baseline. A zero denominator leaves a ratio undefined.

Also run periodic checks alone, periodic checks with the same merchant repair, adaptive disclosure alone, adaptive disclosure plus freshness, a one-second final checkout read on the original merchant, and a 15-second gap after the repaired checkout read. The last two challenge whether gains survive equal verification capability or slower delivery. Compare paired wins and losses, invalid displays created and prevented, all misses, controls, costs, seed variation and each scenario. Inspect median and 95th percentile delay among hits. Resample merchants within each seed with the existing [field helper](../experiments/field.py) for the primary differences.

## Results on the first 100,800 histories

Each row below uses the same 52,001 eligible watches and 48,799 negative controls. Disclosure exposes mandatory charges, including zero. The repair adds zero quote lag using [the previous intervention](../experiments/merchant_changes.py). The adaptive reader already rechecks queues over 60 seconds. The checkout arms require another read at the end of every queue, if permission, advertised expiry and remaining budget allow it. That read bypasses replica lag and still depends on service availability and disclosure. The specified gap begins after this read. No purchases occur.

| Arm | Valid | Timely | Missed | Invalid | Median / p95 seconds | Final reads | All reads | Requests |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Four periodic checks | 17,603 | 477 | 34,398 | 4 | 5,794 / 19,485 | 0 | 347,914 | 347,914 |
| Periodic with repair | 18,870 | 527 | 33,131 | 5 | 5,741 / 18,936 | 0 | 346,906 | 346,906 |
| Adaptive baseline | 28,357 | 21,103 | 23,644 | 143 | 303 / 10,013 | 4,446 | 265,813 | 553,652 |
| Adaptive with disclosure | 30,262 | 22,531 | 21,739 | 143 | 303 / 9,991 | 4,735 | 263,499 | 551,338 |
| Adaptive with repair | 31,773 | 23,865 | 20,228 | 143 | 65 / 9,692 | 5,137 | 253,193 | 541,032 |
| Original merchant + checkout, 1 s | 25,946 | 19,250 | 26,055 | 6 | 241 / 10,285 | 26,309 | 287,804 | 575,643 |
| **Repair + checkout, 1 s** | **30,519** | **23,083** | **21,482** | **10** | **66 / 9,717** | **30,952** | **279,142** | **566,981** |
| Repair + checkout, 15 s | 30,181 | 22,747 | 21,820 | 148 | 80 / 9,814 | 30,952 | 279,167 | 567,006 |

Delays condition on valid displays. Invalid first displays also count as misses on eligible histories. All arms stayed silent on every negative control, with zero duplicate or unauthorized displays. Every invalid display in the primary comparison followed a price correction. Event arms incurred 287,839 callback attempts, including retries and lost attempts, with 147,275 arrivals. Request counts weight one read and one attempted callback equally, excluding setup, message size, provider charges and infrastructure costs.

### Which multiplier holds?

- **Strong baseline.** The primary arm gained 2,649 timely results and lost 669, a net 1,980. That is 1.094× as many and 1.068× per request at 2.41% more requests. Before expiry it gained 3,208 and lost 1,046. Invalid displays declined 14.3-fold, from 14.19 to 0.99 per 10,000 histories. It prevented all 143 original errors and introduced ten others. These are separate outcomes. No primary metric improved a hundredfold.
- **Periodic baseline.** The primary arm achieved 48.39× as many timely results and 29.69× as many per request as four periodic checks. The periodic reader had only four invalid displays. Even giving it the same repair yielded just 527 timely results, against 23,083 with events and verification. The 20-minute and shorter opportunities in this generator are hard to catch with checks six hours apart. This comparison changes access to callbacks and final verification.
- **Equal verification.** At a one-second gap on both sides, changing the merchant alone raised timely results from 19,250 to 23,083 (1.199×) while increasing invalid displays from six to ten. Against repair alone, the mandatory final read lost 782 timely results and 1,254 valid displays while preventing 143 errors and creating ten. Repair alone delivered the most timely results per 1,000 requests, 44.11 versus 40.71 for the primary arm.

The 95% percentile ranges over 2,000 paired draws of whole merchants within each seed were +3.50 to +4.09 percentage points for timely coverage and −0.157 to −0.108 points for invalid displays per history. They describe simulated merchant variation under this generator. The 14.3-fold pooled ratio depends on ten residual events. Two seeds fell short of a tenfold reduction.

| Seed | Eligible | Timely adaptive → primary | Invalid adaptive → primary |
| --- | ---: | ---: | ---: |
| 81173 | 7,431 | 2,852 → 3,125 | 18 → 1 |
| 82183 | 7,385 | 3,161 → 3,450 | 27 → 1 |
| 83189 | 7,384 | 2,823 → 3,100 | 15 → 1 |
| 84191 | 7,424 | 3,203 → 3,492 | 24 → 1 |
| 85193 | 7,619 | 3,057 → 3,349 | 24 → 3 |
| 86197 | 7,369 | 2,967 → 3,243 | 18 → 1 |
| 87199 | 7,389 | 3,040 → 3,324 | 17 → 2 |

### Where the average hides losses

Cases with checkout restrictions contributed 846 extra timely results. Offline devices reached only 139 timely displays in 2,830 eligible histories. Under correlated outages the primary arm caught 1,233 of 3,900 eligible watches before expiry, below the periodic reader's 1,755. On restocks the primary arm gained 106 timely results and lost 521. Each failure is included in the counts above. The stress distribution deliberately clusters outages and promotions. A claim about customer outcomes needs [paired field observations](../pilot/plan.md).

## Separate recovery plan after seeing the first results

The first run lost 415 timely restocks on balance. A check triggered by a sold-out offer can spend the read needed for final verification after a restock. Freeze a separate comparison on seeds 88307, 89317 and 90329, another 43,200 histories. Both sides get disclosure, current quotes, the same mandatory checkout read, one second to display, and the same four-read cap. Filter only candidate wake-up attempts whose originating revision reports no stock. Keep all actual revisions, withdrawal times, checkout checks, retries and losses on retained packets. Compare gains, losses, total attempts and errors overall and specifically on restocks. Inspect whether omitting a delayed wake-up costs a valid display.

### Recovery results on 54 further simulated merchants

| Outcome | All candidate events | In-stock candidate events |
| --- | ---: | ---: |
| Timely restocks / 2,394 | 1,039 | 1,355 |
| All timely / 22,423 | 9,716 | 10,032 |
| Valid before expiry | 13,019 | 13,405 |
| Misses | 9,404 | 9,018 |
| Invalid | 4 | 4 |
| Reads | 118,664 | 116,919 |
| Attempted callbacks | 124,826 | 117,580 |
| Total requests | 243,490 | 234,499 |

All outcome changes came from restocks. Timely restocks increased by 30.4%, with 342 gains and 26 losses. Valid displays before expiry gained 392 and lost six. Requests fell 3.69%. Net timely gains by seed were 83, 110 and 123, and the same four wrong displays persisted. The merchant resampling range for overall timely coverage was +1.07 to +1.76 percentage points.

This filter is an experiment specific to the generator. A delayed sold-out event can trigger a useful check after an unseen restock. Conversely, a real receiver may need a sellout event to cancel a pending display. The tests demonstrate both a lost restock and a sellout that slips into the one-second gap. A production evaluation would need independent invalidation and withdrawal delivery with those races observed.
