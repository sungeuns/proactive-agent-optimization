# Can a running agent catch a change in shipping alone?

**Yes, in this private WooCommerce and OpenClaw exercise.** A fixed item price of 100,000 KRW produced a 105,000 KRW guest cart followed by a 90,000 KRW cart. OpenClaw's scheduled condition read the current cart each time. Only the last observation triggered a local provider request. The provider returned a fixed acknowledgement. No message went to a customer.

[한국어 실무 가이드](discovery.ko.md) · [First observation](../results/woo-live.json) · [Independent item-price check](../results/woo-live-audit.json) · [Runner](../optional/woo/live.py) · [Tests](../tests/test_woo_live.py)

## Follow the three checks

We created a separate Gateway and a new temporary WordPress 7.2 store with WooCommerce 11.4.1. The seller configured a 10,000 KRW fixed coupon and free shipping from 100,000 KRW. A test watch should wake an agent on a crossing from above 100,000 KRW to at most that amount. The data source supplies no sale clock or answer label.

| OpenClaw check | Item | Coupon | Shipping | Guest total | Cumulative provider requests |
|---|---:|---:|---:|---:|---:|
| Before the seller scheduled anything | 150,000 | 10,000 | 0 | 140,000 | 0 |
| Sale with free shipping based on amount after coupon | 100,000 | 10,000 | 15,000 | 105,000 | 0 |
| Same sale with threshold checked before coupon | 100,000 | 10,000 | 0 | 90,000 | 1 |

After the first read, the seller chose an opening 8–13 seconds ahead and a 70-second window. About 45 seconds after that first read the seller changed only the [free-shipping rule](https://woocommerce.com/document/free-shipping/). No item edit occurred between the last two observations. A system watching for another change in the public item price would have had no new price signal for that crossing. This finding concerns one synthetic coupon and delivery zone.

In the first run the provider request arrived 65.668 seconds after the initial read began, with **16.896 seconds left**. The item amount in this run is inferred from the one-unit, tax-free cart. The separate follow-up read the product collection by ID immediately before every cart check. The three product prices agreed with the cart breakdowns and the request reached the provider with 14.848 seconds left. Each cart runs in its own guest session through the [actual Store API with internal dispatch](woo-rest.md). No external store or account participates.

## What actually ran

- A separate OpenClaw 2026.12.12 Gateway ran [natural scheduled conditions](https://docs.openclaw.ai/automation/cron-jobs/schedules) at 30-second intervals. A no-argument, read-only MCP tool requested one amount through a private named pipe. A waiting reader caused the host to create a fresh cart. The three observations incurred three separate cart computations. No polling of an external merchant was involved.
- The condition retained the preceding amount in trigger state and required a downward crossing. It does not handle a first observation already inside the limit. This is a single crossing demonstration. A production one-shot grant would also require withdrawal, deduplication and final verification at display.
- Only the isolated quote tool was allowed. The local OpenAI-compatible test server required its exact tool name and the 90,000 KRW message and returned fixed text. It made no tool call. Earlier experiments declaring a model that could not accept tools failed at the firing step after successful quiet reads. We enabled tool schemas on the test provider and restricted both the Gateway and job to `prices__quote`. The model never receives a general-purpose execution tool.
- The temporary host was isolated with Bubblewrap, loopback networking, a temporary home, no personal credentials, disabled channels, no delivery and a read-only mount containing only the price pipe. The [independent screen experiment](discovery.md) and this slower Gateway test are separate. A model request cannot establish delivery, comprehension or a purchase.

The [counter control](woo-trigger.md) tests natural evaluations without any store. The [price replay](../results/woo-trigger-replay.json) feeds three previously observed totals to the [same condition and tool](../optional/woo/trigger_replay.py) using a private file. The 104,999 KRW middle observation there comes from the shipping control of the blind study. It is a different intervention from the 105,000 KRW live-cart case.

## Repeat

Use the [isolated Gateway prerequisites](woo-trigger.md#reproduce) and, for the third command, the [disposable store prerequisites](woo.md#reproduce). Allow roughly two minutes per natural three-check experiment. The default commands print observations without replacing the archived reports. The final harness writes only the follow-up file when explicitly invoked with `--save`.

```sh
python3 -B -m unittest discover -s tests -p 'test_woo*.py'
python3 -B -m optional.woo.trigger_replay
python3 -B -m optional.woo.live
```

The OpenClaw test cannot guarantee capture of a shorter sale. If a sale lasts 14 seconds and a single periodic check is uniformly phased across 30 seconds, even instantaneous observation would cover at most 14 of 30 one-second phases. The controlled live sale deliberately leaves time for the shipping change and two later checks.
