# Can WooCommerce wake an agent when a sale starts?

**Yes, if the sale worker runs in time.** WooCommerce 11.4.1 produced a product update for both sale starts processed during a 12-second window. When the worker handled the third start four seconds after the end, it completed the job without applying a discount or producing a product update. The [recorded observations](../results/woo-hooks.json) come from a disposable WordPress 7.2 store in Seoul.

There is a timing trap for a seller's local integration. At all four price transitions the product object already held the new amount when `woocommerce_update_product` ran. Reading `_price` through `get_post_meta()` still returned the previous amount, including at the point where the native `product.updated` topic accepted the event. A new read after the sale handler returned found the updated amount.

## What fired

Three synthetic simple products had a regular price of 150,000 KRW and a sale price of 85,000 KRW. WooCommerce scheduled two jobs for each product at elapsed seconds 0 and 12. The [runner](../optional/woo/hooks.py) waited on the real clock and started only those pending jobs at selected times through [Action Scheduler](https://actionscheduler.org/). Each row below used a fresh PHP process. The store had no web server or automatic cron runner.

| Operation | Second from start | Product update hooks | Eligible `product.updated` events | Price after processing |
|---|---:|---:|---:|---:|
| Two description edits on the same product | −6 | 2 | 1 | 150,000 |
| Early start and end callbacks | −6 | 0 | 0 | 150,000 |
| First product starts | 0 | 1 | 1 | 85,000 |
| Duplicate start and early end callbacks | 2 | 0 | 0 | 85,000 |
| Second product starts late | 5 | 1 | 1 | 85,000 |
| First product ends | 12 | 1 | 1 | 150,000 |
| Second product ends late | 15 | 1 | 1 | 150,000 |
| Third product's start and end both run after expiry | 16 | 0 | 0 | 150,000 |

The two rows of early and duplicate callbacks used explicit WordPress actions to exercise the guards without consuming queued jobs. The other six sale callbacks came from completed jobs. The description edits provide a control for unrelated signals and same-request suppression. The two edits shared one product ID and one native topic instance. This experiment cannot establish exactly-once behavior across requests.

At the exact end second the first product's `is_on_sale()` was still true even though the regular price had returned. At second 15 the second product's flag was already false while its old discounted price persisted until the delayed handler ran. Inspect the time bounds and the current amount together.

## Which price should the seller read?

After observing the hook order, we compared three item-price checks on the **same five eligible signals**. Two were opening events, two were closing events and one came from unrelated edits. A hit means identifying an opening at or below 100,000 KRW. The bounded readers require a sample time at or after the start and strictly before the end.

| Item-price check | Openings identified | Wrong candidates | Openings missed |
|---|---:|---:|---:|
| Stored amount at native eligibility | 0 | 2 | 2 |
| Same amount with time bounds | 0 | 0 | 2 |
| Fresh amount after the handler with time bounds | 2 | 0 | 0 |

Both wrong candidates occurred at closing time. The third sale produced no eligible signal to classify. Across all three planned sales the final method could identify two openings. These checks use product amounts and known sale bounds. They measure neither cart eligibility nor agent receipt.

## Practical use and limits

Treat the update as a reason to re-read a product. A seller-side worker can coalesce requests by product and revision, then read the current schedule and effective price after the originating handler finishes. A scheduled check within the authorized window can cover a missing signal. A late job cannot make an expired opportunity valid again. Recheck the [delivered cart total, stock and permission](woo-gate.md) before recording a receipt.

In the [pinned plugin](https://downloads.wordpress.org/plugin/woocommerce.11.4.1.zip), `includes/wc-product-functions.php` schedules per-product actions and provides a daily fallback through `wc_scheduled_sales()`. Its `wc_apply_sale_state_for_product()` saves the product before explicitly updating `_price`. The daily fallback was outside this experiment. The manual runner controls when a worker starts and cannot estimate production scheduler delay.

The [PHP observer](../optional/woo/hooks.php) used an unsaved `WC_Webhook` instance with no URL. It attached the native `process()` method to the topic's mapped hooks and replaced the delivery handler with a local counter. The test stopped before queueing, payload generation or network delivery. [WooCommerce webhooks](https://woocommerce.com/document/webhooks/) can run asynchronously. The stale value observed by synchronous local readers says nothing about what a later HTTP payload would contain.

## Reproduce

The [offline tests](../tests/test_woo_hooks.py) validate the frozen observations and the exclusive cutoff. Run `python3 -B -m unittest discover -s tests -p test_woo_hooks.py`.

With the [disposable runtime](woo-dates.md#reproduction) installed, run `python3 -B -m optional.woo.hooks` for a fresh trace. The `--check` option compares engine, scheduled offsets, topic mapping and aggregate counts. A second installation reproduced those values. Actual start times and callback seconds vary with host load.
