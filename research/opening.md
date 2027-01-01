# Can a seller tell an agent when to use a check?

[Try a two-minute sale](../docs/timing.html) · [한국어](../docs/timing.html?lang=ko) · [Design before scoring](opening-plan.md) · [Second-by-second stress test](opening-stress.md)

**A schedule is most useful when the agent cannot read the visible announcement.** In a perfect two-minute sale the least capable timing reader went from 4 correct displays to 720 in 720 fixtures. A reader that understood both visible labels went from 720 to 720. Even a 30-second publication delay made the immediate structured check miss every sale in this grid.

The store can publish the same information in two places. [Google's merchant markup examples](https://developers.google.com/search/docs/appearance/structured-data/merchant-listing#sale-duration) describe sale timing. The [Merchant API interval](https://developers.google.com/merchant/api/reference/rest/Shared.Types/Interval) includes its start and excludes its end. [OpenAI's product feed contract](https://developers.openai.com/commerce/specs/file-upload/products#compatibility-notes) requires updating current prices and availability separately. An announced starting time can guide a fresh read. Check the applicable merchant contract before publishing future data. No platform was observed scheduling this experiment.

## What the experiment changes

A synthetic Product Q has a possible delivered discount to ₩700,000, down from ₩900,000. The shopper requests one alert at or below ₩700,000. At midnight, read the announcement once. Page A prints the SKU, KRW and two explicit timestamps in a Korean sentence. Page B keeps the identical bytes and inserts only a JSON-LD Product containing the same SKU, currency and Offer interval. Removing the script must recover A. Neither version promises the qualifying amount to the planner. Only the time is used. A separate control deliberately conflicts with the visible time.

Both agents have four subsequent price checks at 03:00, 09:00, 15:00 and 21:00. On a recognized announcement, move the closest slot to its start plus the chosen delay, keeping the earlier slot as the tie-break choice for replacement. This changes the observation clock as a consequence of reading a schedule. The [earlier A/B](markup.md) measures extraction under fixed check times. A 15-second display delay applies to both pages. Price, stock and authorization must all be valid at display. The current quote has a known end. A wrong first display consumes the request.

Use a one-minute grid from 06:00 to 11:59 and two visible labels per start. All 720 pairs in an arm share the same templates. Reader and policy comparisons reuse these same histories. Timing readers recognize neither visible label, one label or both. A script-blind reader recognizes only the first. The script adds no benefit if ignored. Where a recognized visible interval contradicts the script, use the original fixed clock. [Window extractor](window.md) · [Results](../results/opening.json)

| Sale duration | Fixed clock, no recognized label | Recognize one label, A → B | Recognize both labels, A → B | Separate ten-minute callback |
| --- | ---: | ---: | ---: | ---: |
| 2 minutes | 4 | 362 → 720 | 720 → 720 | 4 |
| 15 minutes | 30 | 375 → 720 | 720 → 720 | 720 |
| 2 hours | 240 | 480 → 720 | 720 → 720 | 720 |

The callback is a separate simulated channel. It moves a remaining check after a real change and incurs a message outside the lookup cap. No advance knowledge is available to this policy. The rich announcement can act sooner when activation is punctual.

For the two-minute sale, a lag of 30 seconds turns the immediate script-only result into 0/720. A 30-second offset then restores all 720. At 60 seconds it fails again. A separate two-slot policy uses a second approved slot one minute later when possible. It still misses a 90-second lag. On a two-hour sale activated 45 minutes late the unmodified clock catches 150 and moving the nearest slot to opening catches zero. The [larger stress grid](opening-stress.md) protects a nearby fallback and quantifies both improvements and the cases it sacrifices. The [single local timer](schedule.md) supports one separate approved lookup. Multi-slot policies are explored in simulation only.

## Spend one of the four calls on confirmation

A post hoc experiment addresses the harms seen in the stress grid. Reuse the 86,399 possible positive second starts of a day and move the farthest check to the announced opening. The unguarded policy allows all four scheduled checks. Alternatives keep three for discovery and reserve one for verification at display minus one second. Keep a late appointment by dropping the first slot if that appointment was last. Otherwise drop the last slot. Stop after a failed confirmation. An omitted answer means no alert.

The checkout verifier is an idealized separate current read of the underlying simulated terms. It has no knowledge of what happens a second later. We also test a same-page recheck, a separate answer lagging by five seconds, an unavailable answer and always discarding the last slot. The ceiling stays private. This design assumes consent to use that endpoint and that one checkout call costs the same as one page read. [Results](../results/opening-confirm.json)

| Scenario | Four scheduled | Same listing | Independent | Independent, 5 s stale |
| --- | ---: | ---: | ---: | ---: |
| Punctual, correct displays | 86,384 | 86,384 | 86,384 | 86,384 |
| Activation 61 s late, correct | 176 | 132 | 132 | 132 |
| Sale 12 hours away, correct | 211 | 106 | 106 | 106 |
| Withdrawn after 10 s, wrong | 86,384 | 0 | 0 | 86,384 |
| Withdrawn at display, wrong | 86,384 | 86,384 | 86,384 | 86,384 |
| Permanently stale listing, wrong | 86,384 | 86,384 | 0 | 0 |

Always discarding the last check also lost 10,785 punctual hits. Protecting the appointment recovered them. On the punctual grid, total post-setup calls rose from 215,998 to 291,583 with confirmation despite the equal cap. A missing answer suppresses even good alerts. If the agent cannot verify a price fast enough, silence or a separately authorized alternative is necessary. These deliberately chosen scenarios establish no frequency or universal optimal rule.

## Reproduce

~~~sh
node experiments/opening.cjs --check
node experiments/opening-stress.cjs --check
node experiments/opening-confirm.cjs --check
node --test tests/opening.test.cjs tests/opening-stress.test.cjs tests/window.test.cjs
python3 -B tools/pack_replay.py
~~~

Open `artifacts/OfferWatch-Timing.ko.html` in a browser. The controls cover one of the two visible labels and 360 starts. The lower form validates dates without uploading or executing content. It creates no live schedules. The [optional browser check](../tests/timing-browser.cjs) uses the [Playwright setup](bindings.md). The [end-to-end SDK example](opening-bridge.md) checks a local timer and inbox across a restart. Neither observes an external shopper's device.
