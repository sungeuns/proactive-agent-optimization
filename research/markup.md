# Can JSON-LD get a requested alert there before a sale ends?

**Only if the reader can use it and the data is right.** On a sale with accurate terms, one reader found 12 of 36 opportunities from the HTML, another found 24 and a third found all 36. Adding the same structured offer brought each to 36. On the grid that includes publication faults, the strongest HTML reader lost six valid alerts on balance when it preferred JSON-LD. Fixing how the store produced that script made a larger difference than choosing a fallback.

These are deterministic local HTML reads and simulated displays. The layouts, fault frequencies and clocks were chosen to expose failure modes. The counts describe these fixtures only. Repeating phases over the same history provides no independent merchants or device observations.

## Reproduce and inspect one case

Run from the repository root with Python 3.10+ and Node 20+. The first command sends a small panel from the experiment to the [same replay engine](../docs/replay-core.js) used for the full grid. No network or package install is needed.

~~~sh
python3 -B -m experiments.markup --sample | node tools/replay.cjs --delay 15 -
python3 -B -m unittest discover -s tests -p test_markup.py -v
python3 -B -m experiments.markup --check
~~~

The 11-row panel intentionally has one gain, two losses, two new incorrect displays and one incomplete pair. **Row 5** shows how a wrong alert consumes a one-shot request. A KRW 700,000 sale was withdrawn at second 915. At second 1,000 the script still advertised it. B displayed the old amount at 1,015 and stopped. A waited. The sale reopened at 2,100 for KRW 690,000, A checked again at 2,200 and displayed the right amount at 2,215. Looking only at successful reads would miss the lost second chance.

## Hold the page and watch constant

The [generator](../experiments/markup.py) emits a Korean product page with a crossed-out price, installment amount, exact variant, currency, stock, item price, delivery charge, delivered total and expiry. A has visible HTML alone. B adds a single Product/Offer JSON-LD script in the head. Removing the script recovers A byte for byte. Both arms use the same reader for a given comparison. The fixture parser knows this vocabulary and one shipping region. It reads visible text and the raw script with Python's HTML parser. It executes no JavaScript.

Three layouts keep the original class and label, change the class, or change both. In the ordinary sale all publish the same terms, including KRW 680,000 plus KRW 20,000 shipping. The reader sees the public data. The grader uses a separately written checkout timeline. Only the fault cases intentionally introduce disagreement.

Each run crosses 20 histories with those three layouts and 12 clock phases. Three check opportunities are 1,200 seconds apart, starting at seconds 0, 100, …, 1,100. The one-hour watch asks once for variant Q at up to KRW 700,000 delivered. The ordinary sale runs from second 600 through 2,400 exclusive. At a 15-second display delay each arm gets 1,767 authorized scheduled checks. Checks after a display cannot trigger a second alert.

Of 720 rows, 324 have a known affordable interval during permission, 252 are authorized negatives and 72 have no grant. Missing first observations and missing checkout timelines account for 36 unpaired rows each. The eligible denominator excludes these 72 unknowns. A known extraction failure counts as abstention. A wrong first display also misses any eligible opportunity. The invalid counts below cover all 648 comparable pairs.

## A/B at 15 seconds

| Reader held fixed | Ordinary sale hits A → B / 36 | All hits A → B / 324 | Gained / lost | Invalid A → B / 648 |
| --- | ---: | ---: | ---: | ---: |
| Ignore script, recognize both labels | 36 → 36 | 117 → 117 | 0 / 0 | 45 → 45 |
| Prefer script, fall back to original class | 12 → 36 | 39 → 111 | 86 / 14 | 15 → 141 |
| Prefer script, fall back to original label | 24 → 36 | 78 → 111 | 61 / 28 | 30 → 141 |
| Prefer script, fall back to either label | 36 → 36 | 117 → 111 | 36 / 42 | 45 → 141 |
| Prefer original label, use script if unreadable | 24 → 36 | 78 → 115 | 37 / 0 | 30 → 77 |

The original-label reader's coverage rose from 24.1% to 34.3%. For the two-label reader it fell from 36.1% to 34.3%. That reader gained 36 when the page lagged. Stale high prices cost 36, and stale offers during a withdrawal cost another six. The script created 96 incorrect displays, including 36 each from stale shipping and stock. With both sources wrong, agreement still produced 36 incorrect displays. The visible-first fallback protected readable pages from stale scripts but still trusted them on unfamiliar layouts.

## Repair the merchant source

For both repairs, the baseline is the original B and the reader prefers the script with an original-label fallback. Each repair rewrites only the script. Copying the visible terms inherits a stale page. Generating the script directly from the simulated current catalog assumes perfect propagation up to the read. Neither method receives the checkout ledger or advance knowledge of a surprise withdrawal.

| At 15 seconds | Hits / 324 | Within 900 seconds of first opening | Gained / lost vs B | Invalid / 648 | Fixed / created |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original B | 111 | 87 | — | 141 | — |
| Copy visible terms | 117 | 87 | 42 / 36 | 45 | 96 / 0 |
| Generate from current catalog | 153 | 114 | 42 / 0 | 9 | 132 / 0 |

Generating from the catalog raised coverage from 34.3% to 47.2% and still missed 171 opportunities. Only six of 36 flash sales were observed before the 120-second sale ended. All 36 cases with undisclosed shipping remained silent. So did interest, browsing and revocation controls. Every candidate queued at second 600 for a watch revoked at 615 was suppressed at the boundary.

| Display delay | Catalog hits | Catalog invalid |
| --- | ---: | ---: |
| 0 s | 165 | 0 |
| 15 s | 153 | 9 |
| 240 s | 117 | 27 |
| 900 s | 81 | 36 |
| 15 s, all phases shifted by 50 s | 156 | 0 |

All nine errors at 15 seconds came from checks at 900 followed by withdrawal exactly at display time, repeated across three histories and three layouts. Moving the checks by half a phase step erased that result. A store can repeat the comparison with measured refresh lag, actual check times and a range of display delays. Log checkout independently and keep receipt evidence for the [field pilot](../pilot/plan.md).

The [saved report](../results/markup.json) includes paired outcomes by history at 15 seconds, each clock sensitivity and the expected strict gate failures. The [tests](../tests/test_markup.py) check the script-only difference, hand-computed clocks and exported cases. Running `python3 -B -m experiments.markup` regenerates the report.
