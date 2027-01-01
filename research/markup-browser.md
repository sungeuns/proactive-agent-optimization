# Did the alert appear before the sale ended?

In 72 offline Chromium trials, adding JSON-LD helped when a reader could not find the new price label. **Which source the reader trusted mattered.** On the same twelve histories, preferring a readable total over a conflicting script preserved three correct displays and gained one. Preferring the script cost two correct displays and created three incorrect ones.

The experiment observes rendered text in a local browser inbox. The shop, watch, sale changes and readers are synthetic. These counts describe deliberately selected cases, with no estimate of how often shoppers encounter them.

## Paired results

A is the Korean product page from the [markup study](markup.md). B adds one Product/Offer JSON-LD script. Within a row the reader stays fixed. The runner checks byte equality after removing that script and compares visible text at each publication. Arm order alternates across cases. Each arm starts in a new browser context.

All three readers use the same fixture-specific DOM extractor. It recognizes Korean stock text and the Q or K option, reads a labeled total in KRW or adds the script's item price and shipping rate. The HTML currency and destination are fixed. Early withdrawals are unannounced, so the published expiration timestamp cannot identify them. The experiment uses the observed order of publication events for sale boundaries.

| Reader | Queued A → B | Visible A → B | Correct / 7 | Gained / lost | Incorrect / 12 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Prefer script, fall back to original label | 5 → 7 | 4 → 6 | 3 → 2 | 1 / 2 | 1 → 4 |
| Prefer script, fall back to either label | 6 → 7 | 5 → 6 | 4 → 2 | 0 / 2 | 1 → 4 |
| Prefer original label, fall back to script | 5 → 6 | 4 → 5 | 3 → 4 | 1 / 0 | 1 → 1 |

One watch asks for one in-stock Q costing at most KRW 700,000 delivered. Seven histories have some affordable interval during permission, including a later revocation, a withdrawal and a sale entirely between checks. One wrong first display on an eligible watch also costs a hit. The incorrect column covers all twelve histories.

- With the original label, both arms displayed the correct amount. The renamed label needed a second recognized label or the script.
- Stale high prices hid a qualifying sale. Stale shipping showed KRW 700,000 when the shopper would pay 710,000 or 690,000. Even the latter is wrong. Stale stock advertised a sold-out item. These three incorrect displays affected both script-first readers.
- The sibling K, interest alone and revocation before the sale stayed silent. Revocation after queueing suppressed all six pending candidates. Every reader missed the sale entirely between checks.
- When a merchant withdrew the sale after queueing, all six inboxes displayed the former amount after checkout returned to KRW 900,000.

## A separate final-read intervention

Eight more trials kept B and the original-label script-first reader fixed. One extra authorized read of the same public page, immediately before releasing a pending alert, raised the total from **8 to 11 reads across four histories**. Correct displays stayed at one. Incorrect displays fell from two to one.

| History | One sale read | Recheck immediately before release | Extra reads |
| --- | --- | --- | ---: |
| Price held | Correct | Correct | 1 |
| Withdrawal published | Incorrect | Suppressed | 1 |
| Withdrawal missing from both page and script | Incorrect | Incorrect | 1 |
| Permission withdrawn | Suppressed | Suppressed | 0 |

Both policies also read the regular price once per watch. The recheck replaces the pending quote, so an unaffordable replacement clears it. It sees only the public page. The shared stale publication illustrates why a second read cannot substitute for an independent checkout source. The test holds event order fixed and allows no further merchant change between recheck and release. It does not measure the latency cost of that assumption.

## Observation and reproduction

The [runner](../optional/markup-browser.cjs) closes the shopper's merchant tab before the baseline check. A separate Chromium document renders each full product page in memory, including the return to regular terms. Only authorized checks run the deterministic reader. The harness orders publication, checks, cancellation and queue release using completed browser operations. The scheduled order is intentional. Sale lengths and notification delays carry no real-world timing interpretation.

In a separate foreground inbox a posted task checks permission and drains the queue. The observer waits for two animation frames, then reads the DOM independently. It verifies the expected item count, text, visibility and center-point hit test. Missing delivery, duplicate rows, hidden text, a failed page or unexpected network request fail the run. The grader compares the visible SKU, currency and amount against an independently specified checkout ledger at observation. No merchant transition can occur between release and observation.

The [saved results](../results/markup-browser.json) distinguish queued amounts from observed amounts. Each run also writes local event order, elapsed monotonic timestamps and observed text to the ignored file `artifacts/markup-browser-trace.json`. These timestamps mark the harness's observations. A headless browser cannot establish that a human saw the message, that an OS push arrived, or that a hosted agent would choose the same reads.

Use Python 3.10+, Node.js 20+ and the [optional Playwright setup](bindings.md#optional-native-chromium-test). The recorded run used Playwright 1.62.1 and Chromium 151.0.7922.34. From the project root, run the command to repeat all 80 trials and compare the deterministic report byte for byte. Append `--save` only for a deliberate replacement.

~~~sh
NODE_PATH="$PWD/artifacts/browser/node_modules" node optional/markup-browser.cjs
~~~
