# One movable check under timing errors

**A trustworthy opening time can help a reader that otherwise misses the announcement. The script added zero timing information for a reader that understood the same visible label.** This held for all 172,798 byte-matched synthetic page pairs. Each policy may move one of four checks. The best choice depends on when price changes actually become observable and whether they remain valid at display.

## Why the 180× example moves

On the original one-minute grid a two-minute sale with a 15-second delivery delay gives two successful phases out of 360 for periodic checks. A perfectly timed read gives all 360. Here the **full second grid** leaves only 105 usable offsets per scheduled check. Four checks give 420 timely displays in 86,399 starts. Moving a check to the announced start gives 86,384, or **205.68×**. The final 15 starts cannot deliver before midnight. The larger ratio comes from the timing grid and weak control.

All counts below are timely displays. “Keep near” preserves the nearby fallback by moving a faraway check instead. Each scenario has 86,399 rows. The [full report](../results/opening-stress.json) also separates late hits, invalid displays, actual reads and paired changes per duration.

| Scenario | Eligible | Fixed | Move nearest | Keep near, now | Keep near, +90s |
|---|---:|---:|---:|---:|---:|
| Two minutes, on time | 86,399 | 420 | 86,384 | 86,384 | 86,294 |
| Delivery takes 47s | 86,399 | 292 | 86,352 | 86,352 | 292 |
| Activation delayed 61s | 86,338 | 176 | 0 | 176 | 86,294 |
| Activation delayed 97s | 86,302 | 32 | 0 | 32 | 32 |
| Actual start shifted 300s | 86,399 | 420 | 0 | 420 | 420 |
| Actual start shifted 43,200s | 86,399 | 420 | 420 | 211 | 212 |
| Permuted starts | 86,399 | 420 | 419 | 420 | 421 |
| Held-out durations, on time | 86,399 | 1,737 | 86,384 | 86,384 | 64,949 |
| Held-out durations and activation lags | 77,795 | 1,592 | 17,161 | 18,407 | 52,003 |

**Trade-offs in the mixed-lag grid.** Moving the nearest check gained 16,815 timely displays and lost 1,246 against fixed. Keeping the nearby fallback at offset zero restored all 1,246. Waiting 90 seconds gained 50,411 and lost zero against fixed, but gained 39,201 and lost 4,359 against moving the nearest. Actual calls after setup were 332,965 fixed, 319,888 nearest, 313,338 keeping near immediately and 266,251 keeping near at +90 seconds. A displayed candidate stops the search, even when wrong.

**Counterexamples.** A shifted opening five minutes late makes the nearest rule lose every baseline success. A roughly opposite opening instead costs the farthest-replacement rule 209 of 420. Permutation gives the immediate farthest rule 105 gains and 105 losses, concealing churn behind a net zero. On a punctual sale waiting 90 seconds costs 21,435 timely displays against the immediate rule in the held-out grid. With 47-second delivery, the 90-second wait cannot finish inside a two-minute sale. No one offset dominates.

## A faster wrong answer still harms the watcher

| Wrong displays, all 86,399 starts | Fixed | Move nearest | Keep near, now | Keep near, +90s |
|---|---:|---:|---:|---:|
| Withdrawn after ten seconds | 40 | 86,384 | 86,384 | 40 |
| Stale public price, never eligible | 420 | 86,384 | 86,384 | 86,294 |
| Revoked, interest only or cancelled, each | 0 | 0 | 0 | 0 |

An immediate appointment creates 86,344 additional wrong displays on withdrawal. Waiting 90 seconds avoids those additional errors but still adds 85,874 wrong displays on stale data. Consent checks suppress the revoked candidate and interest-only watches never read an offer. Cancellation still consumes all four checks. No alert went to a real recipient.

The [confirmation study](opening.md#spend-one-of-the-four-calls-on-confirmation) reserves a fresh read and suppresses overlapping scheduled checks once a qualifying candidate is pending. Applying the same one-shot behavior here removed 36 extra reads in the revoked, immediate, keep-near arm. The four regular checks can each fall one to nine seconds after a candidate, before revocation at second ten. The corrected total is 215,998. A field-by-field comparison found no other difference. No display counts changed.

A pilot should independently verify checkout terms at display, account for that additional cost and require an authorized schedule. Test offsets against measured publication and delivery delays. A seller's local calendar is never evidence of live price or inventory. These fixtures compare timing policies under controlled inputs, with no estimate of real-world prevalence.

## Reproduce offline

```sh
node experiments/opening-stress.cjs --check
node --test tests/opening-stress.test.cjs
```

## Protocol fixed before scoring

This deterministic stress test extends the [minute-grid experiment](../experiments/opening.cjs). We know its two-minute headline and the proposed 90-second offset in advance. The following protocol was written before running these additional grids. No external validation or preregistration is claimed.

- Enumerate every integer announcement start from second 1 through 86,399. Setup happens at midnight, so second 0 cannot be an advance announcement. Keep the one-day watch boundary. The ordinary display delay is 15 seconds. Timely means a correct display strictly less than 900 seconds after actual activation. Both displayed price and permission must still hold. Use the shared simulator unchanged.
- Build template 1 with `pages`. Remove precisely the one injected script and check byte equality. The limited reader (`single`) misses this visible label on A and can read B. The strong reader (`both`) can parse A without a script. Require identical hints for strong A, strong B and limited B on every template. Use the same preselected plan for identical hints. All arms get one setup page and at most four subsequent checks.
- Compare the fixed 03, 09, 15 and 21 hour grid, moving its nearest check to the announced start, and moving its farthest check to the start or 90 seconds later. Keep the grid if the due time is outside the watch or at or after the announced end. No retries. Record hits, timely gains and losses, wrong displays created and fixed, and actual calls after early termination. Compare each plan with both the grid and nearest-check rule.
- For 120 seconds test punctual activation, 61 and 97 seconds late with fixed end, and 47-second delivery on a punctual sale. Separately keep duration but make actual start 300 or 43,200 seconds later cyclically on the 86,399 allowable starts, or permute the starts with multiplier 17,389 and offset 29,711 modulo 86,399. These are independent watches. The permutation serves as a negative control.
- Reuse that 120-second announcement with stale quote, withdrawal after ten seconds, authorization revoked after ten seconds, interest without permission and cancellation. Keep true eligibility and actual displays separate. The simulator labels a watch eligible for even a brief positive window, including one too short to deliver.
- For a second full grid assign each start one held-out duration from 37, 91, 119, 151, 407, 901, 4,321 or 11,617 seconds. Use one xorshift32 stream seeded 81173, drawing one duration and one lag per second. Compare punctual activation by duration and pooled, then activation lags of 0, 17, 53, 88 or 113 seconds with unchanged end. Keep rows whose late activation removes the opportunity. These deterministic choices expose failure cases. Their frequencies have no empirical interpretation.
