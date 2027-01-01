# Can a persistent buyer find a discount created after enrollment?

[한국어 사용법](discovery.ko.md) · [Study design](discovery-plan.md) · [Archived screen traces](../results/woo-blind.json) · [Store API batch costs](woo-batch.md)

**For an existing price watch, the most useful default here was a batched read of current prices by product ID followed by a fresh cart.** It found both eligible sales, including one that never appeared in the sale filter while active. Adding native JSON-LD to the price fragment produced no additional hits. A separate seller timer also found both eligible sales without buyer polling. It requires a seller process with its own reliable clock.

## Two kinds of sale information disagreed

In [a 14-second endpoint probe](../results/woo-probe.json), we scheduled the sale after a 140,000 KRW guest cart observation. We delayed each per-product action by approximately six seconds. All four phases below refer to the same item in the same store. The coupon was 10,000 and delivery was free. The maximum filter allowed an item price up to 110,000 KRW.

| Phase | Item shown | Guest total | ID response says on sale | Included by sale filter | Included by price filter |
|---|---:|---:|---|---|---|
| Planned | 150,000 | 140,000 | No | No | No |
| Active before start action | 100,000 | 90,000 | Yes | No | No |
| Active after start action | 100,000 | 90,000 | Yes | Yes | Yes |
| Expired before end action | 150,000 | 140,000 | No | Yes | Yes |
| Expired after end action | 150,000 | 140,000 | No | No | No |

Each phase started eight independent PHP requests including the cart. The [query driver](../optional/woo/discovery.php) used the [Store Products API](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/) through WordPress REST dispatch. It checked a regular item and an existing discount alongside the test SKU. The HTML template in each pair was identical before appending the native JSON-LD block. The results are consistent with the [pinned plugin](https://downloads.wordpress.org/plugin/woocommerce.11.4.1.zip). Its `ScheduledSalePriceReconciler` can correct a simple item's price during a read while stored prices lag. `ProductQuery` uses the cached sale ID set and product lookup table for the two filters. The response field `on_sale` and the query parameter `on_sale=true` therefore need separate tests. A variable parent or a plugin-defined price may behave differently.

## Three real-time, isolated sales

Each [trial](../optional/woo/blind.py) created a private store with WordPress 7.2 and WooCommerce 11.4.1. Eight enrollment processes independently checked a 140,000 KRW guest total, saved one approved watch each in SQLite and exited. Only then did the seller choose a start at random from seconds 9–13 and schedule a 14-second sale. The observations are synchronized to the trial start. The [restarted buyers](../optional/woo/buyer.py) received no start, end, future price, condition label or grading clock from the harness. Native product markup can expose current validity dates once a sale is active. The readers used only its price and item identity.

Six polling workers independently requested evidence every five seconds beginning at second one for at most 38 seconds. They stopped after one accepted receipt. The first pair read WooCommerce's price fragment alone or the same template with its real product JSON-LD. Both could parse the template. B checked that the native amount agreed. The four collection requests included the same three public IDs. The two signal workers waited on local pipes for a product identifier. One consumed the product start action after its normal handler. The other used a separate seller timer in the harness to wake at a time registered on product save and recheck publication, current schedule and availability. This experimental seller alarm requires infrastructure beyond the existing job. No public webhook was sent.

Each candidate caused its own fresh guest cart calculation. The worker gave the observation a three-second freshness bound from the start of the read. It committed at most one local receipt. The host displayed only a confirmed test receipt on the corresponding private Xvfb/Dunst desktop. The harness made four separate audit reads per store. A cart alone did not count as a screen hit. The seller controlled the action timings, so the observed delays have no production frequency estimate.

| Discovery path | Prompt job | Job after expiry | Shipping above limit | Reads or signals across trials | Cart checks after enrollment |
|---|---:|---:|---|---:|---:|
| HTML | 1.544 s | 2.727 s | Quiet | 14 reads | 5 |
| HTML with native JSON-LD | 1.704 s | 2.728 s | Quiet | 14 reads | 5 |
| Collection by ID, current price | 1.737 s | 2.853 s | Quiet | 14 reads | 5 |
| Collection by ID, on-sale field | 1.706 s | 2.697 s | Quiet | 14 reads | 5 |
| Filter by sale | 6.235 s | Miss | Quiet | 20 reads | 4 |
| Filter by maximum price | 6.236 s | Miss | Quiet | 20 reads | 4 |
| Start action | 3.100 s | Miss | Quiet | 3 signals | 3 |
| Seller alarm | 1.584 s | 1.336 s | Quiet | 3 signals | 3 |

Seconds are the first *observed* exact frame relative to activation. These are single correlated trials, so small timing differences are uninformative. The two seller paths also cost the sender work. Each alarm used a separate product check. Each cart calculation involves multiple internal Store API operations. Counts exclude registration, evidence gathering and local IPC. An action arriving after expiry triggered a 140,000 KRW check and no message. The price filter also returned an expired item in the shipping control. The cart correctly withheld it.

With the free delivery threshold evaluated before coupon, the 100,000 item cost 90,000. Lowering the item to 99,999 in the third store lost free delivery and raised the total to 104,999. All eight screens stayed blank. Across **28,152 samples** on 24 displays the largest interval between captures was 62 ms. All traces passed the 100 ms coverage criterion. Thirteen of sixteen eligible watches showed one 90,000 KRW message within the sale. There were no observed duplicates, wrong amounts or post-expiry displays. The [tests](../tests/test_woo_discovery.py) recompute every score from sample times and pixel states, then compare them with receipts, cart prices and permission setup.

These observations do not establish a 10× notification improvement. All watches cover one SKU and guest policy. The experiment directly invoked the product actions instead of measuring queue latency. A [separate native job test](woo-hooks.md) examined actual pending work and update eligibility. The configured screens are virtual, and the price parsers are deterministic. The evidence excludes human consent, awareness, physical device behavior, production scaling and return visits.

## What to adopt first

* Use [targeted ID batches](woo-batch.md) for an existing set of watched products. Compare private limits locally. Missing IDs and unsupported terms are unknown. Avoid deleting an active watch when the store omits an item.
* For a time-sensitive promotion, keep the merchant's future schedule private and send a change reference when eligibility might change. Confirm the current cart independently. A seller notification shares the reliability of the mechanism that generated it. Test a missed job, an early edit and a withdrawn grant.
* Keep a periodic check for a change in shipping or coupon eligibility. A fixed public item price can cross the shopper's delivered threshold without a product change. Consult the [host and protocol review](woo-discovery-adoption.md), [isolated OpenClaw scheduling test](woo-trigger.md) and [live cart integration](woo-live.md).

## Reproduce

The first three commands use only the saved examples. The final two require the [optional store runtime](woo.md#reproduce) and the blind run also needs the [isolated Linux display tools](native.md#reproduce-or-audit). The latter schedules three new sales with different hidden offsets, taking about three minutes. Run from the repository root. The harness writes raw local trials into ignored `artifacts/woo/`. Run without `--save` to keep the frozen reports intact.

```bash
python3 -B -m unittest discover -s tests -p 'test_woo*.py'
python3 -B -m tools.woo_watch plan examples/woo-watch.json
python3 -B -m tools.woo_watch review examples/woo-watch.json examples/woo-response.json
python3 -B -m optional.woo.probe
/usr/bin/python3 -B -m optional.woo.blind
```

The [tool integration test](../optional/woo/watch.py) uses the exact request paths produced by the offline tool and a full REST response projection. Run `python3 -B -m optional.woo.watch --check` with the disposable runtime to check the [archived response](../examples/woo-response.json), actual guest totals and [two additional 240-product stores](../results/woo-watch.json).
