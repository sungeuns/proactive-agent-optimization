# OfferWatch · Proactive Agent Optimization

[한국어](README.ko.md) · [Quickstart](https://sungeuns.github.io/proactive-agent-optimization/?lang=en#quickstart) · [Website](https://sungeuns.github.io/proactive-agent-optimization/?lang=en) · [Profile 0.2](https://sungeuns.github.io/proactive-agent-optimization/spec/0.2/?lang=en#contract) · [Try 30 examples](https://sungeuns.github.io/proactive-agent-optimization/spec/0.2/?lang=en#check) · [Offline demo](docs/index.html) · [Research index](RESEARCH.md)

**[Agent Push over MCP](https://sungeuns.github.io/proactive-agent-optimization/push.html?lang=en)** wakes a connected agent when a build finishes, stock returns or a price drops. Download the Node.js 24 server and listener and run `npm ci --ignore-scripts && npm run demo`. The pilot includes an OpenClaw hook, WooCommerce plugin and Shopify custom app template. **OfferWatch 0.2** is the price profile. A shopper asks, “Tell me once if the total drops to ₩700,000 or less, including delivery.”

1. The [shop](https://sungeuns.github.io/proactive-agent-optimization/spec/0.2/?lang=en#merchant) updates the quote when the price, stock or mandatory fees change. It sends an `offer.changed` hint with the SKU and revision to a verified subscriber.
2. The [agent](https://sungeuns.github.io/proactive-agent-optimization/spec/0.2/?lang=en#agent) authenticates the hint and reads the current KRW total and stock from `GET /offers/{sku}` at the agreed shop. It keeps the budget and consent private and rechecks them before notifying.

**[Install the SDK with pip or npm](https://sungeuns.github.io/proactive-agent-optimization/sdk.html?lang=en)** to build messages and evaluate raw responses inside your app. For a local check without installing anything, use the standalone files below.

Run `cd docs/spec/0.2` from the repository root or unzip the [developer kit](https://sungeuns.github.io/proactive-agent-optimization/downloads/OfferWatch-0.2.0.zip) and run `cd OfferWatch-0.2.0`. Choose **Python 3.12+ or Node.js 20+**. No packages or API keys are required.

```sh
python3 -B -S offerwatch.py < example.json
```
```sh
node offerwatch.js < example.json
```

The total equals the limit, so expect `{"decision":"candidate","reason":"eligible"}`. In a copy of `example.json`, change `quote.total` to `700001`. Using that copy as input gives `{"decision":"silent","reason":"over-budget"}`. The example sends no alerts. Keep `watch` and `now` local. Never send the whole example to the shop.

Next, [test a signed webhook locally](https://sungeuns.github.io/proactive-agent-optimization/spec/0.2/?lang=en#loopback) or [find repeat discounts in a store CSV](docs/renew-roundtrip.ko.html#shop). [Alert replay and ZIP](docs/renew-roundtrip.ko.html) · [Local run guide](pilot/renew-roundtrip.ko.md)

<details><summary>Product feed exercises and offline kits for sellers and developers</summary>

Open [the offline replay](docs/lantern-latch.ko.html) in a browser and select **재진입 뒤 인상 예시**. No account is needed. While the agent was offline the total went from ₩99,000 to ₩100,001, then ₩98,000, then ₩100,000. With a ₩100,000 budget, the last two prices hide the start of a new deal. A short history reveals the change so the agent can check whether the deal is still valid.

| What you have | Where to start (한국어) |
| --- | --- |
| Multiple Google product feeds in KRW | [Check delivered prices](docs/lantern-latch-feed.ko.html) · [Method and limitations](research/lantern-latch-feed.ko.md) |
| Planned sales and past promotions | [Check dates](docs/launch.ko.html) · [Connect a store feed](docs/renew-connect.ko.html) · [Run local MCP](pilot/renew-connect.ko.md) · [Sale periods and timely alerts](research/catch-renew-connect.ko.md) · [Test whether campaign IDs help](docs/catch-ledger.ko.html) · [Check several products in two visits](docs/catch-window.ko.html) · [Store and agent setup](pilot/catch-window.ko.md) · [Include unannounced sales](docs/catch-window.ko.html#partial) |
| Naver Commerce product list JSON or Shopify product CSVs | [Find repeat discounts in your saved files](docs/catch-proof.ko.html) |

Download `OfferWatch-Latch.zip` from the [feed exercise](docs/lantern-latch-feed.ko.html). The demo requires Linux and Python 3.11+. Run it from the download folder or the unpacked preview. No extra packages or API keys are required.
```sh
python3 -I -B OfferWatch-Latch.zip demo
```
From a source checkout, build the same kit and run it from the repository root.
```sh
python3 -B -m optional.lantern_latch_kit --write
python3 -I -B artifacts/OfferWatch-Latch.zip demo
```
[Seller and agent walkthrough](pilot/lantern-latch.ko.md) · [Offer Watch profile](PROFILE.md) · [Local integration tests](CONTRIBUTING.md)

**Keep watching across restarts.** Select a product in the feed exercise and expand ‘재시작해도 이 상품 계속 확인하기’. The ZIP’s `follow` command keeps your budget and outstanding work on the device. A seller can extend a dated history with one overlapping export and new files. [Restart trials and instructions (한국어)](research/lantern-latch-return.ko.md)

</details>

<details><summary>Experiments and limitations · When did alerts improve?</summary>

- **Can a change to the HTML alone recover missed alerts?** Across four WooCommerce themes, removing the article wrapper around the description raised on-time alerts from 23 to 39 out of 40 with OpenClaw Markdown. Hermes browser text stayed at 39. Adding JSON-LD alone changed neither result. [Compare both tools](docs/markup-shape.ko.html?lang=en#themes) · [Replay six layouts](docs/markup-shape.ko.html?lang=en) · [Check your agent output and cart](docs/markup-channel.ko.html?lang=en#check) · [Results and trade-offs](research/markup-theme.ko.md) · [Estimate repeated HTTP traffic](docs/markup-shape.ko.html?lang=en#wire-model) · [Find missed discounts in a cached price list](docs/markup-origin.ko.html?lang=en)
- **Can your agent read the shipping rate?** We kept the visible price sentence identical and added the rate to JSON-LD. On-time alerts rose from 10 to 16 out of 16 for the CSS reader. Both OpenClaw extraction modes stayed at 14. [Compare placements and generate a store example](docs/markup-channel.ko.html?lang=en) · [Measurements and counterexamples](research/markup-channel.ko.md)
- **Can the agent still catch a discount after restarting?** In isolated WooCommerce trials, both pages that quoted shipping showed 8 of 12 alerts on time. Listing the packing fee too raised that to 12 with the same number of cart checks. Each trial repeated six cases twice. [Compare both trials](docs/markup.ko.html?lang=en#liveLab) · [Evidence and limitations](research/markup-live.ko.md)
- **Does adding JSON-LD alone help?** In eight pairs of generated pages with a simulated inbox, a reader that relied on CSS went from 2 to 4 timely alerts when it could fall back to JSON-LD. Expired alerts also rose from 2 to 4. A reader using visible price labels got 4 timely alerts either way. [Compare the readers and test delivery delays](docs/markup.ko.html?lang=en) · [Use your own CSV files](pilot/markup.ko.md) · [Offline checker](docs/downloads/offerwatch_compare.js?raw=1) [Three-second A/B results](research/markup-trial.ko.md) · [Delivery delays and device clocks](research/markup-delivery.ko.md) · [Compare 24 watches and estimate store reads](docs/markup-flight.ko.html?lang=en)
- **Which field helped in a WooCommerce replay?** With one cart check per watch, plain HTML and the default Product each caught 10 of 18 eligible alerts. Adding the current shipping charge in either format caught 18. A second chance to check the cart also caught 18, using 36 checks against 18 with the fee. The same cases ran twice. [Try the four pages](docs/markup.ko.html?lang=en#shipping) · [Test a price history](pilot/markup.ko.md#배송료와-장바구니-확인-시점) · [Study and controls](research/markup-shipping.ko.md)
- **Can a shop just flag a shipping change?** In two historical Amazon samples, simulated shipping revisions cut cart checks by 52.2% and 35.9% including enrollment. That assumes every fee change is visible immediately. A one-read delay lost eligible offers. [Compare costs and timing](docs/markup.ko.html?lang=en#revisionStudy) · [Test a local CSV](docs/markup.ko.html?lang=en#rateLab) · [Assumptions and counterexamples](research/markup-versions.ko.md)
- **What if another item goes on sale first?** In a two-product store, waiting for any sale used the last price check too soon. Matching the product and delivered price locally led to 11/12 timely alerts with an HTML table and 12/12 with JSON. One late recheck separated the formats. [Try the overlapping sales model](docs/renew-sift.ko.html?lang=en) · [Measured results](research/catch-renew-sift.ko.md) · [Agent example](pilot/renew-sift.ko.md)
- [Download the offline replay kit](docs/downloads/OfferWatch-Sift.zip?raw=1) and run `python3 -I -B -S OfferWatch-Sift.zip demo both` with Python 3.12 or later. The JSON output separates the public signal, the later price check and the recorded time on screen. No install or account is required. [OpenClaw skill and isolated test](pilot/renew-sift-skill.ko.md) · [What happens after an agent restart?](research/catch-renew-rejoin.ko.md)

</details>

Earlier section links now live in the [full research index](RESEARCH.md). For an older bookmark, keep its fragment and replace `README.md` with `RESEARCH.md`.

The [portable 0.2 profile and kit](docs/spec/0.2/README.md) and [SDK](sdk/README.md) are available under [Apache-2.0](docs/spec/0.2/LICENSE). There is no project-wide license. Third-party data retains its own terms.
