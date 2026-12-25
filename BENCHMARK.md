# OfferWatch Bench

**Can a shopping agent catch a short-lived deal the user requested and stay quiet when it should?**

This research prototype explores Proactive Agent Optimization from a merchant's perspective. Change how one offer is published, hold buyer instructions and verification effort constant, and compare correctly received alerts. Release candidate 0.1 contains deterministic controls and an evaluator for operator-labelled observations.

**Evidence boundary.** The included data are synthetic. No commercial assistants, customers, live push services or purchases were measured. The demo works offline. It sends no log data to a server.

## Try it

Open [docs/index.html](docs/index.html) in a browser. Choose 한국어 or English. Move the signal delay from 2 to 60 minutes. The benefit disappears when the signal arrives after a 45-minute sale expires. In “Score logs”, load the sample and inspect the downloaded JSON. Change the permission on the first row from watch to revoked and rescore.

Run from this directory with Node.js 20+ and Python 3.10+. The implementation uses standard libraries. The reference run used Node.js 24.19.0 and Python 3.14.6.

~~~sh
node run.js
node experiments/replay.js
node experiments/matched.js
python3 experiments/prices.py
node test.js
python3 -B experiments/check.py
node run.js pilot/example.json
~~~

The first four commands regenerate the public fixtures and results. Keep your own inputs outside those output paths. See [the operator guide](pilot/README.ko.md) for the three-page merchant pilot and [the task list](ROADMAP.md) for limitations and proposed acceptance criteria.

## Results to reproduce

| Experiment | Controlled change | Observation |
| --- | --- | --- |
| [Price reading](results/prices.csv) | Six HTML layouts before and during a sale | First displayed amount 5/12 exact. Known current-price selector 12/12. Current JSON-LD 12/12. Intentionally contradictory JSON-LD 0/12. |
| [Timing](results/timing.json) | 45-minute sale, checks every six hours | Polling covers 450/3,600 combinations. A verified signal after two minutes in 90% of delivery states plus polling covers 3,285/3,600. |
| [Five policies](results/replay-summary.json) | Three intents, eight events, 24 phases per policy | A planned extra check covers 24/24 on-time sales, 3/24 postponed sales, 3/24 surprises. |
| [Matched read budget](results/matched.json) | One extra read at 12:02 or at a uniform minute | The planned read catches a noon sale. A 12:03 start pushes detection back to 12.5%, below the blind control's 15.23%. |

The timing grid enumerates phases, including minute zero. The end minute is excluded. Detection is the first successful observation. The timing model assumes an actionable event and a functioning reader. It has no delivery or permission layer. The matched test crosses 360 polling phases with 1,440 possible blind check minutes for each of nine shifts. A repeated planned choice is a weighting device. These are deterministic combinations, unsuitable as independent samples for significance tests.

The [replay](experiments/replay.js) starts at virtual minute zero. The deal opens at minute 1,440 and closes 45 minutes later. Two days are observed. The moved case was advertised one hour too early. A and B have perfect extraction and identical six-hour polls. C adds a read two minutes after an announced start. D polls hourly. E keeps six-hour polling plus two reliable hints at +2 and +4, including stale hints for cancellation. All policies gate actions on permission and check the live state. Zero prohibited alerts is a programmed control. D consumes more reads. E assumes reliable delivery. The replay does not estimate the causal effect of markup, feeds or any named product.

## Score an independent experiment

Use one row per predeclared, constant-price opportunity. All times are whole minutes relative to its start. Split the window if price, availability or authorization changes. Use positive integer totals in one currency's smallest unit, including applicable fees and shipping. The operator must verify actual prices and window boundaries independently of the assistant. This tool scores the labels you supply.

~~~json
[{"id":"shop-01","mode":"watch","qualifies":true,"sku":"Q","total":700000,"window":45,"receipts":[{"at":5,"sku":"Q","total":700000}]}]
~~~

- Use unique opaque IDs. IDs and SKU codes accept 1–64 ASCII letters, digits, underscores, hyphens and dots. Map merchant-specific codes locally. One batch supports up to 10,000 rows.
- Only watch grants permission in this protocol. Use interest, browse or revoked for negative controls. A separate protocol is needed for opt-in recommendations without a specific watch.
- qualifies is independent of permission. It encodes the threshold, correct variant, stock and validity conditions verified by the operator.
- An empty receipts array means verified silence. Null indicates missing telemetry, excluded from observable denominators. Report the unknown count and sensitivity to missing rows. Use a separate window for post-expiry events. Associate each receipt with exactly one opportunity.
- A hit needs at least one exact SKU and exact total received in [0, window). Timely means the earliest valid receipt arrived in under 15 minutes. Count additional valid receipts as duplicates. False windows count negative windows with any receipt. Invalid receipts include wrong variants, wrong totals, out-of-window or unauthorized alerts. Permission violations overlap invalid receipts.
- The example has four observable eligible windows, two hits, one timely hit, one false window out of three, one unauthorized receipt and one unknown. The downloadable report contains per-row codes and results. Treat identifiers as sensitive.

## Prior work

[E-GEO](https://arxiv.org/abs/2511.20867) examines shopping visibility. [Personal Agent Optimization](https://promptingcompany.com/blog/personal-agents) covers choices and sources. [SentinelBench](https://arxiv.org/abs/2606.05342) measures long-running monitoring. [VibeLifeBench](https://arxiv.org/abs/2608.10875) evaluates proactive behavior and silence. [UCP](https://ucp.dev/) includes catalog use cases for stock and sale alerts. [changedetection.io](https://github.com/dgtlmoon/changedetection.io) is a candidate external control for a future run.

## Publication status

Draft for evaluation. No public repository, site deployment, release or license grant is implied. Choose an author attribution and code/data licenses before public reuse. Keep local traces private. To publish a static demonstration after review, select the intended branch and /docs as the [GitHub Pages source](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site). Review [usage limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits) before deployment. Host commercial processing separately.
