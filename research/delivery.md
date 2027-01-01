# When should an agent read the final quote?

## Plan fixed before scoring

The [first stress test](scale.md) found 148 incorrect displays with a 15-second gap and ten with a one-second gap. Moving the entire display earlier could explain part of that difference. Keep the queued display time fixed. Change when the last read occurs.

Use [the same generator](../experiments/field_cases.py), 18 held-out merchants with 800 histories per seed, seeds 91121, 92143, 93179, 94157 and 95107. Disclose all charges and remove quote lag in every arm. Keep every merchant revision, callback loss, service outage, device transit time, initial offline delay, 300-second retry interval and four-read limit. Use a 15-second local preparation window after device arrival. The simulator assumes the device can use the same authorized checkout source and remains awake during local preparation. It models no transport duration for the read itself.

- Compare **checkout at second 14** against **checkout at arrival**. For both, also test suppressing a display when a later revision has reached the device strictly before display. Forward distinct newer hints only while a candidate is pending, accounting for another device transit. Check the original candidate at arrival, consent again before the final read and permission and price expiry at display. Match the early control against the existing adaptive trace for every watch.
- Also try sending a silent wake before any price read and spending one checkout read near display. This requires a receiver that can run code in the background. Count wake-ups separately. Count a display suppressed because the quote is over one second old in two further variants. Suppression can lose a valid opportunity.
- First run with no additional stall. Then impose an unexpected extra 14 seconds on 5%, 20% and 100% of watches after checkout. Hold each delay fixed across arms, including the early control. Assign with a separate random stream per seed before running any policy. A stalled display is due at second 29. The policy cannot use the realized delay to time its read.
- Primary question for each panel: does moving checkout later cut invalid displays by at least tenfold relative to the early arm while retaining at least as many timely displays? Timely means at most 900 seconds from the first eligible opening. Use paired gains and losses, error creation and prevention, and total reads, callbacks, device work and forbidden displays. Count duplicate and unauthorized displays as failures. Report a zero denominator as undefined. These are synthetic trials, with no assertion about actual OS scheduling.

## Results on 72,000 synthetic histories

There were 37,019 eligible requests. Each row reuses the same histories. The error counts cover all watches. No paired comparison of late and early reads gained or lost a timely display. Their individual successes before expiry also matched. Each comparison prevented the same 95 incorrect displays because those corrections happened during the first 14 seconds, before either possible display time. Later corrections could still make both arms wrong.

| Chance of extra stall | Watches stalled | Early errors | Late errors | Reduction | Timely in each arm | Late with cancellation, errors | Late with strict age, timely / errors |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0% | 0 | 101 | 6 | 16.83× | 15,151 | 6 | 15,151 / 6 |
| 5% | 3,692 | 103 | 8 | 12.88× | 15,143 | 7 | 14,419 / 5 |
| 20% | 14,653 | 117 | 22 | 5.32× | 15,102 | 19 | 12,143 / 3 |
| 100% | 72,000 | 190 | 95 | 2.00× | 14,921 | 84 | 0 / 0 |

- At zero stall, the late arm had 407,211 reads plus attempted callbacks combined versus 407,268 for early. Each sent 23,372 candidate wakes. One of five seeds fell below a tenfold reduction, with 27 errors versus three. Two seeds had zero remaining errors and undefined ratios.
- With 20% stalls, relaying newer changes while waiting added 1,104 device messages and suppressed three more errors in the late arm. Applying only an age limit lost 2,959 timely displays relative to that arm. If every display stalls, an age limit alone silences all alerts.
- Sending an opaque wake before the first read at zero stall gained 749 timely displays and lost three relative to early. It reduced reads plus callbacks to 384,026. It sent 174,672 wakes, taking the combined message count from 430,640 to 558,698. That cost matters for battery use and permissions. A wake is a silent device job, never permission to display.

## Separate follow-up after inspecting these failures

Fix the initial stall probability at 20%. Use fresh seeds 96131, 97151 and 98179, a further 43,200 histories. Draw the first stall and a second independent number for every watch. Let the conditional chance of another stall after a refresh be 0%, 20% or 100%. Use identical draws across arms. At a stale display opportunity, spend **one** remaining authorized checkout read, if available, within the original cap of four. Schedule the refreshed display one second later, subject to the second stall. Do this at most once per watch. Compare allowing a stale result after that attempt or budget exhaustion against suppressing it. Keep the original early and late controls. Count extra reads, new errors, timely gains and losses, and whether the tenfold target and timely count both survive relative to early. No silent wake variant or cancellation relay in this follow-up.

## Follow-up results

The first stall affected 8,432 watches. There were 22,234 eligible requests. The early control had 9,396 timely displays and 85 errors. Late checkout alone kept 9,396 timely displays and had 18 errors. The refresh arm used 1,544 extra checkout attempts. Total requests rose from 242,821 for early to 244,353 for refresh, a 0.63% increase including downstream reads and merchant callbacks. Both sent 14,264 candidate wakes.

| Repeat stall chance | Refresh, timely | Refresh, errors | Prevented / created vs early | Refresh with strict age, timely / errors |
| --- | ---: | ---: | ---: | ---: |
| 0% | 9,396 | 5 | 80 / 0 | 8,750 / 2 |
| 20% | 9,390 | 7 | 80 / 2 | 8,518 / 2 |
| 100% | 9,379 | 8 | 80 / 3 | 7,609 / 2 |

Only the no-repeat condition met both targets. The 20% repeat condition lost six timely displays while reducing errors by a factor of 12.14 against early and 2.57 against late alone. When a fresh read was impossible or itself delayed, the permissive arm could still show an out-of-date price. The strict arm dropped these candidates and missed many more opportunities. Both can be wrong within the final second.

**Next measurement.** Record the time between a permitted checkout read and actual display, the conditional probability of another delay on the same device and how often the read budget was already exhausted. This design requires local control over rendering. A server sending an irrevocable notification cannot defer the last check until just before the OS renders it. No device or shop participated in these trials.

Run `python3 -B -m experiments.delivery --check` to reproduce [both panels](../results/delivery.json). The [runner](../experiments/delivery.py) checks every early trace against the existing simulator. The [tests](../tests/test_delivery.py) also cover expiry, ties, revocation, service errors, repeated stalls and total read limits.
