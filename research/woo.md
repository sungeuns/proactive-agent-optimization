# Can an agent trust a sale in WooCommerce?

[한국어 실무 안내](woo.ko.md) · [Offline checker](../docs/woo.ko.html) · [Design and amendments](woo-plan.md) · [Adoption research](woo-adoption.md)

**A coupon for one won increased a guest's total by 14,999 won.** A Seoul store also saved a two-hour sale nine hours early. A merchant can check both before the campaign, then an agent can verify the live cart before showing the price.

We ran WordPress 7.2, WooCommerce 11.4.1, PHP 8.5.4 and MariaDB 11.8.6 on one Linux host. Only synthetic products, guest sessions and simulated grants were used. No order was placed. Each comparison below addresses a different question.

## Did the intended offer survive import?

For a direct comparison inside a staging store, use the [schedule plugin and 500-row study](woo-preflight.md). It reports missing products separately from date mismatches.

In the [first 80 cases](woo-dates.md), 33 shifted both dates while preserving duration. We retained all cases and added six new pairs in each of five zones. The additional inputs include a leap day, 45-minute offsets, a year change and both daylight saving transitions. We compared each parsed instant against a UTC expectation defined outside the converter. The importer used explicitly mapped fields. Some test formats go beyond the [documented local-time recommendation](https://woocommerce.com/document/product-csv-importer-exporter/).

| Both stored endpoints match | Original cells | Full UTC seconds | Lost a previously correct pair |
|---|---:|---:|---:|
| Initial cases, including one open end per store | 47/80 | 80/80 | 0 |
| Additional cases | 13/30 | 30/30 | 0 |
| Total | 60/110 | 110/110 | 0 |

The [paired observations](../results/woo-repair.json) include the first 80, so they should be counted once. The [existing-SKU update](../results/woo-patch.json) is another run of the first panel on already imported drafts. It preserved the measured product IDs, prices, publication and inventory fields on all 80. A second update made no measured change. In each store a separate unknown SKU was skipped silently and a blank end on a bounded item retained its old end. The [CLI](../tools/woo_dates.py) reports blanks in summary mode and refuses to emit that batch. The browser requires explicit offsets and bounded windows. The internal control fixtures retain open ends to test this behavior.

## What does a matching cart actually cost?

We asked the [cart object](woo-cart.md) and [Store API](woo-rest.md) in two separate installations. All 40 primary conditions agreed on the common fields. All 15 shared controls agreed on status and usable totals. A wrong variation and a missing rate were checked only through the direct cart. These paths share the same pricing engine. The Store API used internal REST dispatch with fresh guest sessions. There was no public storefront traffic or live checkout.

The item cost 100,000 KRW with free shipping from 100,000 KRW and a 15,000 KRW fallback. [WooCommerce supports either timing for the threshold](https://woocommerce.com/document/free-shipping/). Using the subtotal after discounts yielded 105,000 with a 10,000 coupon or 114,999 with a one-won coupon. Checking before discounts yielded 90,000 with the 10,000 coupon. With no coupon the total was 100,000.

The [public product observations](../results/woo-carts.json) also separate a variable product's 80,000 floor from its 120,000 queen option. The scheduled future product exposed the regular 150,000 amount without both sale timestamps. All ten active products had both timestamps in their native Offer. None supplied the numeric shipping rate there. A separate [agent replay](woo-gate.md) recorded two obsolete quotes when it reused an earlier amount and zero after checking again. The valid quote still reached the local inbox. Both policies respected revocation.

## Does another representation help?

Each of 40 guest conditions was rendered with two synthetic Korean descriptions. We used the real WooCommerce price template fragment and native product JSON-LD, then added the same visible fixture text to each arm. A carried these alone. B included one additional JSON block containing the SKU, coupon amount, fee, minimum and the before-discount flag. This is a local experimental agreement. It contains no delivered total, watch limit, permission or customer details. [Chromium](../optional/woo/read.cjs) compared the visible text, item price and native price across the pair. The caller knew the SKU, active status and stock. The browser had no access to cart answers.

All offers were for one tax-free physical item. A qualifying candidate had to quote the exact delivered price at or below 100,000 KRW. Fifteen of 40 cart conditions qualified, giving 30 opportunities after repeating both descriptions. A wrong price is recorded once even if the actual cart still qualifies. A miss is an eligible case without a candidate. A correct silence is a withheld candidate with an over-limit cart.

| Reader | Exact | Wrong amount | Miss | Correct silence |
|---|---:|---:|---:|---:|
| Displayed item alone | 4 | 36 | 8 | 32 |
| Native Offer price alone | 4 | 36 | 8 | 32 |
| Item less coupon | 14 | 38 | 0 | 28 |
| Recognizes one description, A | 15 | 0 | 15 | 50 |
| Recognizes one description, B | 30 | 0 | 0 | 50 |
| Recognizes both descriptions, A | 30 | 0 | 0 | 50 |
| Recognizes both descriptions, B | 30 | 0 | 0 | 50 |

[Scoring code](../optional/woo/compare.py) · [Per-condition guesses, comparisons and controls](../results/woo-carts.json)

The narrow reader abstained on all 40 unsupported descriptions in A. The 15 extra exact candidates in B were entirely explained by that wording. The broad reader already recovered every price. Five malformed or conflicting copies with recognizable visible terms were rejected. A reader unable to interpret the text cannot establish that a structured copy agrees with it. Reprice before committing. These deterministic readers and repeated wordings have no known prevalence in deployed assistants. Comparing the strongest reader to the item-only shortcut would confound reader capability with the seller intervention.

## Did the price change on time?

In a [one-minute sale](../results/woo-window.json) three otherwise equivalent items used the same intended interval. We entered a Seoul offset with minutes, a Seoul offset with seconds and the first input converted to UTC. Store API prices included the same 10,000 KRW coupon. The free-shipping threshold used the amount before discount. The [harness](../optional/woo/window.py) delayed explicit scheduler calls until 10 seconds after each boundary with WP-Cron disabled.

| Guest total | Before | First check 2–3 s in | After explicit start job | 2–3 s after end | After end job |
|---|---:|---:|---:|---:|---:|
| Seoul minutes | 140,000 | 140,000 | 140,000 | 140,000 | 140,000 |
| Seoul seconds | 140,000 | 90,000 | 90,000 | 140,000 | 140,000 |
| UTC output | 140,000 | 90,000 | 90,000 | 140,000 | 140,000 |

The Seoul minute-only input saved nine hours early. Both correct carts had changed by the first check, before we manually ran the scheduled job. The samples cannot pinpoint the exact transition or establish typical production scheduler behavior.

Before the sale, the agent created eight one-shot watches for the UTC product. The same two descriptions, two reader capabilities and two representations were tested on the active product. Each decision used the same contemporaneous Store API check, with a deadline at the scheduled end. Seven exact 90,000 KRW receipts were read back from SQLite at second 13. The sole abstention came from A with the alternate wording and narrow reader. These are correlated outcomes within one event. No external agent was connected.

## Did the price reach a screen?

We repeated the minute in a new store with [eight isolated desktops](../optional/woo/screen.py). A Dunst server on each private Xvfb display was calibrated with blank pixels, the exact 90,000 KRW message and a 90,001 KRW negative control. Only a matching receipt could trigger the exact template. A separate sampling thread read all eight framebuffers from before opening until after expiry. The [raw series](../results/woo-screens.json) store every millisecond timestamp and state transitions indexed from zero. The [offline test](../tests/test_woo_window.py) expands these series and independently recomputes each [screen grade](../pilot/display.py).

| Reader | A with visible terms | B with matching structured terms |
|---|---:|---:|
| One wording recognized | 1/2 | 2/2 |
| Both wordings recognized | 2/2 | 2/2 |

Across 12,184 samples the longest gap was 55 ms. There were no unclassified frames, wrong amounts, repeated episodes or observed displays after the deadline. Each of seven exact messages appeared once. First positive samples ranged from 13.815 to 13.844 seconds after opening. The eighth screen stayed blank. The [previous inbox run](../results/woo-window.json) and this run used the same conditions. Only this repetition measured screens.

This establishes feasibility on the configured virtual displays. The host supplied the intended clock, an active SKU, the price check and the shared timing of the browser read. It did not discover a campaign autonomously. The reader rules were constructed around two known phrasings. One synthetic sale cannot estimate real-world effectiveness or hardware notification reliability.

## Reproduce

The saved reports and tests require no store. From the repository root, run the following commands. The optional browser check needs Node with Playwright and Chromium available.

```bash
python3 -B -m unittest discover -s tests -p 'test_woo*.py'
python3 -B -m tools.woo_dates examples/woo-sale.csv --zone Asia/Seoul
node tests/woo-browser.cjs
```

For a fresh run use a disposable Linux development environment, a non-root user, Python 3.12+ with IANA timezone data, MariaDB client, server and install tools under /usr, PHP CLI with mysqli, mbstring, XML, curl, intl, GD and zip, plus [Playwright Chromium](bindings.md#optional-native-chromium-test). The optional [runtime](../optional/woo/runtime.py) also recognizes unpacked lab binaries under `artifacts/woo/runtime/usr`. Supply only trusted software. Download the two pinned archives into a fresh directory. Their SHA-256 digests are checked before extraction. The temporary database has TCP disabled. The CLI bootstrap rejects external WordPress requests and mail and creates no web listener. Each run discards its database on exit.

```bash
mkdir -p artifacts/woo
curl --fail --location https://wordpress.org/wordpress-7.2.zip -o artifacts/woo/wordpress.zip
curl --fail --location https://downloads.wordpress.org/plugin/woocommerce.11.4.1.zip -o artifacts/woo/woocommerce.zip
python3 -B -m optional.woo.runtime
python3 -B -m optional.woo.dates --check
python3 -B -m optional.woo.repair --check
python3 -B -m optional.woo.patch --check
python3 -B -m optional.woo.observe cart
python3 -B -m optional.woo.observe rest
python3 -B -m optional.woo.compare --check
python3 -B -m optional.woo.window
```

For the screen repetition add the [Linux display prerequisites](native.md#reproduce-or-audit) and run `/usr/bin/python3 -B -m optional.woo.screen` with Playwright resolvable from Node. This starts eight private desktops, takes about two to three minutes and emits a fresh trace with a new clock. The observation uses no existing desktop session.

The main cart fixtures assume a run between January 2026 and the future sale on January 31, 2030. The wall-clock experiment schedules the next usable minute and prints fresh timestamps. Do not install the PHP fixtures on a web server. No deployment, audience reach, purchase lift, hardware delivery or voluntary repeat use is established by these tests.
