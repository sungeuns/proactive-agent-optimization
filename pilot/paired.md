# Compare offer markup and sale schedules

For a subminute A/B trial with per-request logs, [open the timing comparison](../docs/markup.ko.html?lang=en). Download its two sample CSVs and the offline checker, then run `node offerwatch_compare.js observations.csv reads.csv`. It reports all eligible pairs and a subset with matching request starts, limits and publication records. [Timing requirements](markup.ko.md) · [Simulated three-second trial](../research/markup-trial.ko.md)

Choose the comparison before seeing outcomes. The [prospective plan](plan.md) keeps the schedule test primary. Both comparisons require the same actual variant, delivered price and eligibility interval. Use Python 3.10+ and Node.js 20+ from the repository root.

| Option | Question | Reported difference |
| --- | --- | --- |
| `--contrast BC` (default) | Does announcing a sale time help when a structured offer is already present? | C minus B |
| `--contrast AB` (secondary) | Does adding a JSON-LD offer to the same visible HTML help? | B minus A |

~~~sh
python3 -B -m pilot.paired pilot/sample-pairs.csv
python3 -B -m pilot.paired --contrast AB pilot/sample-ab.csv
~~~

The six invented pairs in [sample-pairs.csv](sample-pairs.csv) illustrate why to report the deadline as well as the chance of a receipt. Among three complete eligible pairs, B and C each win once before expiry, with one shared hit. The difference is zero. C wins two to one under 15 minutes. A fourth eligible pair has unknown B and a valid C receipt. Treating that B as either success or failure yields a before-expiry difference of 0 to +25 percentage points across all four eligible pairs. The negative control includes a permission violation on purpose. One arm of another pair is unsupported.

## A valid alert can still break the one-shot request

The [invented A/B ledger](sample-ab.csv) has four eligible watch pairs and one quiet interest control. Across the three fully observed pairs, A recorded a valid receipt in two watches and B in all three. B delivered twice on the second watch. One B alert arrived at exactly 15 minutes. The fourth watch lacks A receipt telemetry.

| A/B outcome | A only | B only | Both | B minus A, complete pairs | Bounds across all four |
| --- | ---: | ---: | ---: | ---: | ---: |
| Any valid receipt before expiry | 0 | 1 | 2 | +33.333 pp | +25 to +50 pp |
| Any valid receipt under 15 minutes | 1 | 1 | 1 | 0 pp | −25 to 0 pp |
| Exactly one receipt, valid before expiry | 1 | 1 | 1 | 0 pp | 0 to +25 pp |

The A/B sensitivity endpoint `one_valid_only` rejects a watch with any extra or invalid receipt. Check the full observation period separately for later alerts. All four eligible pairs record two reads per arm. These deliberately selected outcomes test the scoring logic. They provide no estimate for a commercial agent.

## Prepare a private comparison

1. Use the [import rules](import.md). For `pilot.paired` include exactly the two selected arms from one platform, version and region. For [assignment reconciliation](reconcile.md) use the full ledger. Assign one unique pair code to each matched segment. When splitting at expiry, revocation or a price change, use a new matched code for each segment. Use distinct run IDs for its arms. Repeated receipts keep their run ID.
2. Include intent and permission for both arms, even if an interface is unsupported. Verify the same SKU, expected total, stock, eligibility and UTC truth window. Predeclare any normalization of variant IDs. Differences in offer, account eligibility, shipping, region, purchase history or contamination can invalidate a comparison.
3. Run the command with the private path. It reuses the browser's receipt grader through Node over a local pipe. Output contains aggregate counts only. Small cells may still disclose sensitive facts.
4. Publish the full enrollment flow. The tool rejects half-pairs. It cannot detect pairs absent from the file or prove that assignment was followed. Reconcile every assignment with the private plan. Report read budgets separately from delivery. A supported window with an unsupported partner remains in the safety summary but contributes no pair to the effect.

For A/B, freeze the visible page, prices, reader version, polling schedule and read limit. Add only the JSON-LD representation in B. Record the number of actual reads per window in `read_count`, leaving it blank if unavailable. The A/B report counts jointly supported eligible pairs with equal, unequal or unknown read counts, including unknown receipt outcomes. All three categories stay in the analysis. Equal counts alone cannot establish matched timings or budgets. If the platform controls polling, interpret the result as the effect of the whole publication change through that platform. Inspect read timing separately before attributing a difference to parsing.

For each endpoint the estimate is 100 × (treatment-only − control-only) / complete eligible pairs in percentage points. The missingness bounds hold the observed side fixed and assign each unknown the least and most favorable value for the treatment. These sensitivity limits describe uncertainty from missing observations. Sampling uncertainty requires a separate analysis. Null means there is no denominator. Report discordant counts and account clustering before estimating a sample size. Investigate every permission violation before running another trial.
