# What remains of a sale announcement when the agent reads it?

[한국어 대화형 결과](../docs/slot-report.ko.html) · [Seller tool](../docs/sale-note.ko.html) · [WooCommerce notes in Korean](woo-note.ko.md) · [Plan and amendments](slots-plan.md)

A shopper authorizes one notification when a queen mattress costs at most 700,000 KRW delivered. A seller publishes a two-minute offer after the watch is set. Can a change to the seller's page help an agent spend its only later price check in time? We supplied the announcement to every reader. [Discovery after enrollment](discovery.md) is a separate experiment.

## What changed for the seller

The [generator](../optional/slots.py) creates 24 synthetic announcements with consistent information. Each uses Korean, English or Japanese, a 12-hour or 24-hour clock and Q in first or second place. Two repetitions shift the minutes. Every Q start from 14:01 through 14:06 Seoul time occurs four times. The cheaper S variant starts three minutes away. One panel adds eight failure cases discussed below.

The primary comparison is plain HTML with labels and SKU attributes versus that page with a Product and Offer JSON-LD block in the head. A second treatment replaces time spans with [HTML time elements](https://html.spec.whatwg.org/multipage/text-level-semantics.html#the-time-element). All three show the same prices, intervals, zone and stock. We encode [validFrom](https://schema.org/validFrom) at the first second and [validThrough](https://schema.org/validThrough) at the last included second in this fixture. Body copy and the lab scheduler use an exclusive end. Check the recipient's precision and endpoint convention before exchanging dates.

The visible treatment repeats both schedules in one paragraph above the products, using English labels, unambiguous 24-hour times and KST. It changes repetition, language, placement and formatting together. An exploratory control swaps the paragraph for an identically styled aside. Offline [Chromium](../tests/slot-pages.cjs) verified equality of both rendered text and decoded screen pixels within each comparison, on all 32 cases. [Browser output](../results/slot-pages.json) records the two renderings per case. The visible treatment differs from the primary comparison.

## What reached the model

We ran [the installed OpenClaw extractor](../optional/offer_text.cjs) offline, in an isolated temporary home. The [OpenClaw web fetch documentation](https://docs.openclaw.ai/tools/web-fetch) describes the broader tool, including caching and other extraction paths. This run used only OpenClaw 2026.12.12's web-readability module with Readability 0.6.0 and linkedom 0.18.15. No production account, network fetch, fallback provider, cache or agent prompt was involved.

For every case the [saved Markdown and text](../results/slot-inputs.json) were identical for plain HTML, time elements, JSON-LD and the aside. Only the regular paragraph preserved the summary in all 32 cases. This explains a specific failure mode. The model reading this Markdown has no way to see which machine fields were on the page. We ran each distinct input once per case and model. The three indistinguishable changes do not provide independent evidence.

We used two local Qwen3 Q8_0 models. Each read four raw HTML inputs and two distinct Markdown inputs per case, for 384 completed predictions in total. The English prompt requested the opening for Q on June 13, 2030 in Seoul, and allowed abstention. The grammar allowed any two digits on each side of a colon, or SKIP. No answer list, price limit, live price, sale activation delay or authority to send messages went into the prompt. We rotated input order, used temperature zero, seed 128 and a 16-token cap with reasoning off. [Small model](../results/slot-qwen3-0.6b.json) · [Larger model](../results/slot-qwen3-1.7b.json)

## Counting an alert

The opening prediction is a hint. A minute between 14:01 and 14:07 becomes the single check time. Other answers, including abstentions, get the same fallback at 14:04. A wrong opening can still catch an ongoing sale. A correct opening can miss if the price changes late.

We froze all choices before replay. One real second stands for one simulated minute. A separate setup process wrote authorized watches to SQLite, scheduled the selected checks and exited. A [fresh worker](../optional/native_worker.py) restored the watches without the announcements. It checked the synthetic store once per watch, at least 150 ms after the selected second. A separate process changed the store's price from 900,000 KRW to the test amount and restored it at expiry. A valid receipt required the exact SKU, stock, currency, current total, permission and unexpired interval.

The [observer](../optional/slot_screens.py) dispatched a fixed Korean notification matching a validated receipt on a private Dunst display. It rotated 16 Xvfb screens across cases and reversed the order of ties on alternate cases. We counted a single calibrated exact appearance before the exclusive deadline, requiring complete observation, no unknown pixels and no gap above 100 ms. The first observed frame is an upper bound on the appearance time. [Recorded frame states](../results/slot-screens.json) include timestamps and classifications in compressed form. [Scores and paired case IDs](../results/slot-scores.json) are computed again from those observations.

## Findings on the 24 consistent announcements

Adding JSON-LD alone produced no additional timely alerts with either model. On Qwen3 1.7B the only changed screen outcome was S06. The model returned 14:01 for the smaller size instead of 14:04 for Q. This is one failure on a small, deliberately repetitive test. It cannot establish that JSON-LD generally hurts performance.

| Qwen3 1.7B input | Correct opening | Default time used | Timely display | Gained / lost against the first row of that channel |
|---|---:|---:|---:|---:|
| Plain HTML | 12 | 12 | 16 | baseline |
| HTML with time elements | 12 | 12 | 16 | 0 / 0 |
| HTML with Offer JSON-LD | 11 | 12 | 15 | 0 / 1 |
| HTML with visible summary | 24 | 0 | 24 | 8 / 0 |
| Markdown from ordinary page | 8 | 16 | 14 | baseline |
| Markdown with visible summary | 24 | 0 | 24 | 10 / 0 |

Qwen3 0.6B gave zero exact starts and used the fallback on all 24 announcements in each of six lanes. Each lane still had 8 timely displays. Those come entirely from overlap with the fixed check. The two deterministic browser readers each got 24 correct starts and 24 timely displays. These are controls that know the page structure, date, SKU and duration. They change the reader as well as the publication.

**WooCommerce follow-up.** The [store experiment](woo-note.ko.md) saved the generated Q notice as a product description. With the review tab visible, reading the extracted Markdown yielded 16 correct starts, eight defaults and 18 timely displays. Reading the original description yielded 24 correct starts and 24 timely displays. These are six gains on a different input path. The seller's HTML stayed fixed. The store experiment used one product, the short and long descriptions varied with the paired case index, and the public notice used a 24-hour clock throughout. The later price check happened in the simulated store. Results are separate from the two-size seller A/B.

**Controls.** On the four deliberately stale machine fields, the two direct field readers each missed all four. The larger model on raw HTML went from three timely displays on plain pages to one with stale JSON-LD. The WooCommerce description reader rejected all four inconsistent notices and fell back. No lane caught either 350 ms delay, even when the time prediction was accurate. Both 700,001 KRW controls stayed quiet across 16 lanes. Only 12 of those 32 checks actually saw the over-limit revision, so those 12 directly tested rejection at the changed price.

There were 512 price checks, 148,784 frame classifications, no unknown pixels and a maximum observed gap of 67 ms. We kept all 32 cases in the viewer and report the 24 consistent offers separately.

## What else could explain these results?

* A [template-specific reader](../optional/slot_text.py) built after seeing the failures extracted the right opening from 24/24 ordinary rendered texts and 24/24 ordinary Markdown texts, including localized afternoon markers. [Answers](../results/slot-text.json). It knows the SKU label, field order, language patterns and local day. This check rules out a universal need for new seller fields on these pages. It makes no prediction about an unfamiliar layout or observed delivery.
* The 0.6B model returned SKIP for every primary and control input. [Nine diagnostic questions under three prompts](../results/slot-probe.json) showed it could emit a time with the original grammar. An example caused it to copy 09:38 on a question about 17:15. A shorter prompt elicited a start for the wrong SKU and for conflicting times. Under that prompt [64 additional readings](../results/slot-short.json) improved from 3/24 correct openings on ordinary Markdown to 11/24 with the summary. There was no extra display replay for that prompt.
* The larger model got 12/12 openings right on raw ordinary HTML with a 24-hour clock and 0/12 on the afternoon-marker versions. We [changed only the times](../results/slot-clock.json) on those 12 failures and reran raw HTML and extracted Markdown, preserving the original prompt. Exact openings rose from 0 to 12 in HTML and from 0 to 8 in Markdown. This follow-up measures readings only. Clock notation alone explains much of the apparent gain, and the visible paragraph remains worth testing on the extraction path.

The pair counts describe these pages, weights, prompts and clocks. They do not estimate population effects. Templates, shared inputs and repeated intervals are dependent. Model runtime, page discovery, network latency, device sleep, transport delays and human attention are outside the replay. Each lane uses one authorized later read. Price retrieval and expiry checks use a lab store, including for the WooCommerce follow-up. No merchant or customer participated.

## Can the same check wait for the price change?

After the first run we [fixed a second plan](slots-plan.md#follow-up-after-the-first-display-run). We reused the summary reader's correct predictions and shifted its only check to the midpoint in one arm. Each arm kept the 150 ms processing floor. In the interval-shift tests only the seller's actual schedule moved. [Case results](../results/slot-wait.json) · [Observations](../results/slot-wait-screens.json)

| Store condition | Check at announced opening | Check at announced midpoint |
|---|---|---|
| Price activates 350 ms late | 2 missed | 2 timely |
| Punctual | 2 timely | 1 timely, 1 unknown |
| Store interval one second later | 2 missed | 2 timely |
| Store interval one second earlier | 2 timely | 1 missed, 1 unknown |
| Price 1 KRW over the limit | 2 quiet | 2 quiet |

This separate run recorded 7,190 frame states. Each uncertain trace included one unclassified frame. One showed the expected notification elsewhere in the trace. We still withheld credit because full coverage was required. Both midpoint checks for early store intervals occurred after the price was restored. No receipt was issued for those two checks. Waiting can rescue a slow price change and also lose a short sale. These deliberately chosen conditions have no known population weights. Use measured activation lag and the remaining delivery time before moving a check.

Reproduce the timing follow-up in the same Linux environment with a new output path.

```sh
python3 -B -m optional.slot_wait --plan > artifacts/slots/wait-frozen.json
/usr/bin/python3 -B -m optional.slot_screens artifacts/slots/wait-new.json < artifacts/slots/wait-frozen.json
cp artifacts/slots/wait-new.json results/slot-wait-screens.json
python3 -B -m optional.slot_wait > results/slot-wait.json
```

## A test worth adopting

Allow a seller to paste the text a reader actually received into the [offline note generator](../docs/sale-note.ko.html). Compare the exact public line for one SKU and check for omission, duplication or changed terms. Keep the customer's watch and maximum price private. If the line survives, the remaining questions include whether the price is live and whether a physical device receives the alert before expiry.

For a prospective trial, collect merchant permission, explicit watch consent and independently observed checkout and device times. Randomize at the campaign level within merchant and product groups. Keep the default page and a strong existing reader as comparators. Hold the read budget fixed, log missed sales, unwanted alerts, corrections and indeterminate observations, and measure the seller's voluntary use in a second promotion. [Merchant reuse protocol](../pilot/merchant-reuse.ko.md). Neither a 10× gain nor repeat adoption has been established here.

## Reproduce

The following checks use the recorded inputs and observations. They require no network or model. Browser tests need Node with Playwright Chromium.

```sh
python3 -B -m optional.slot_scores --check
python3 -B -m tools.slot_report --check
python3 -B -m unittest discover -s tests -p 'test_slots.py'
python3 -B -m unittest discover -s tests -p 'test_sale_note.py'
node tests/slot-report-browser.cjs
node tests/sale-note-browser.cjs
```

For fresh results, use a separate copy. The capture requires Playwright Chromium and pngjs. Extraction uses the installed OpenClaw command's package and Node 24. The [WooCommerce replay](woo-note.ko.md) requires the disposable store dependencies. Check that the same evidence is available before scoring.

```sh
python3 -B -m optional.slots capture
python3 -B -m optional.slots extract
python3 -B -m optional.slot_text > results/slot-text.json
python3 -B -m optional.woo.note --check
```

Use the [pinned model files and server flags](agent-experiments.md#reproduce), with context length 4096. Start the 0.6B model for the first three commands, stop it, then start the 1.7B model for the last two. The clock control also uses the installed extractor. Our local servers had loopback only inside private network namespaces. Interrupted runs were restarted before scoring. Only complete predictions were frozen.

```sh
python3 -B -m optional.slots qwen3-0.6b
python3 -B -m optional.slot_probe > results/slot-probe.json
python3 -B -m optional.slot_sensitivity > results/slot-short.json
python3 -B -m optional.slots qwen3-1.7b
python3 -B -m optional.slot_clock > results/slot-clock.json
```

Use the [private Linux display environment](native.md) for a fresh measurement. The destination must be new. Keep the original evidence for comparison. Timing, frame counts and hashes will vary. To publish a new local report, replace the replay file in the separate copy only after the new collection completes.

```sh
mkdir -p artifacts/slots
python3 -B -m optional.slot_scores --plan > artifacts/slots/frozen.json
/usr/bin/python3 -B -m optional.slot_screens artifacts/slots/new.json < artifacts/slots/frozen.json
cp artifacts/slots/new.json results/slot-screens.json
python3 -B -m optional.slot_scores > results/slot-scores.json
python3 -B -m tools.slot_report
```
