# Compare paired B and C outcomes

Use this analysis for the primary comparison in the [prospective plan](plan.md). B has the structured offer. C adds an advertised start time. Both must refer to the same actual variant, delivered price and eligibility interval. Run from the repository root with Python and Node installed.

~~~sh
python3 -B -m pilot.paired pilot/sample-pairs.csv
~~~

The six invented pairs in [sample-pairs.csv](sample-pairs.csv) illustrate why to report the deadline as well as the chance of a receipt. Among three complete eligible pairs, B and C each win once before expiry, with one shared hit. The difference is zero. C wins two to one under 15 minutes. A fourth eligible pair has unknown B and a valid C receipt. Treating that B as either success or failure yields a before-expiry difference of 0 to +25 percentage points across all four eligible pairs. The negative control includes a permission violation on purpose. One arm of another pair is unsupported.

## Prepare a private comparison

1. Use the [import rules](import.md). Include only B and C from one platform, version and region. Assign one unique pair code to each matched segment. When splitting at expiry, revocation or a price change, use a new matched code for each segment. Use distinct run IDs for its arms. Repeated receipts keep their run ID.
2. Include intent and permission for both arms, even if an interface is unsupported. Verify the same SKU, expected total, stock, eligibility and UTC truth window. Predeclare any normalization of variant IDs. Differences in offer, account eligibility, shipping, region, purchase history or contamination can invalidate a comparison.
3. Run the command with the private path. It reuses the browser's receipt grader through Node over a local pipe. Output contains aggregate counts only. Small cells may still disclose sensitive facts.
4. Publish the full enrollment flow. The tool rejects half-pairs. It cannot detect pairs absent from the file or prove that assignment was followed. Reconcile every assignment with the private plan. Report read budgets separately from delivery. A supported window with an unsupported partner remains in the safety summary but contributes no pair to the effect.

For each endpoint the estimate is 100 × (C-only − B-only) / complete eligible pairs in percentage points. The missingness bounds hold the observed side fixed and assign each unknown the least and most favorable value for C. They are sensitivity limits, not confidence intervals. Null means there is no denominator. Report discordant counts and account clustering before estimating a sample size. Investigate every permission violation before running another trial.
