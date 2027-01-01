# Check a pilot against its frozen assignments

Paired analysis sees only submitted pairs. In a synthetic five-repeat test we removed both rows of one B/C watch pair. The [paired scorer](paired.md) correctly scored four remaining pairs. It had no record of the fifth. The [reconciliation tool](reconcile.py) checks the original assignments, counts both missing rows and withholds the comparison.

## Before collecting data

Keep the original [gate file and ordered plan](plan.md) in a private study record. Freeze the main plan **after** completing the separate screening steps and **before** revealing any main outcomes. Preserve the source revision, Python version, enrollment decisions, platform mapping and evidence for the gates. Never overwrite the frozen files with a rerun. This tool runs locally with Python 3.10+ and Node.js 20+.

~~~sh
python3 -B pilot/plan.py --stage pilot --seed 20261225 --gates private/gates.json > private/plan.json
~~~

Use a new study directory and the matching gate template for the expanded stage. The permission flags are operator attestations. A matching plan cannot establish who authorized the work, when the files were frozen or whether a registered device received an alert. A change in eligibility during collection requires review. Preserve the original assignment and document the change privately.

## Prepare the ledger

1. Start with [observations.csv](observations.csv) and the [import rules](import.md). Include every enabled **main** assignment. Leave disabled assignments out. Retain screening evidence separately. Preserve the exact run ID, pair ID, arm, intent and platform slot from the plan. Supply one consistent version and region per slot. Keep the real platform mapping separate.
2. This check covers the prespecified day-one sale window only. The primary opportunity is 45 minutes at KRW 700,000 including delivery, eligible and in stock. Normalize the verified target variant to Q and use the same mapping on receipts. Supply the actual start and end times in UTC. Keep a single truth and permission state throughout. Count each distinct receipt using the same run ID and a separate receipt timestamp.
3. Keep all enabled arms and browse and interest controls in the file for both comparisons. Preserve a withdrawn watch as intent `watch` and mode `revoked` with the actual revocation timestamp. Split any mid-window changes in a separate, private segment ledger using the importer. Such a case requires review before interpreting a one-window comparison. Never truncate a withdrawal, turn missing observations into silence or fabricate a replacement row.
4. Keep sends, reads and receipt evidence separate. Use `unknown` for a missing device observation when the truth and assignment are established. Use `unsupported` for a confirmed unavailable interface. A completely absent row has no evidence. It contributes to the missing count.

~~~sh
python3 -B -m pilot.reconcile private/plan.json private/gates.json private/observations.csv
python3 -B -m pilot.reconcile --contrast AB private/plan.json private/gates.json private/observations.csv
~~~

The first command measures C minus B (sale schedule). The second measures B minus A (offer markup) on the same ledger. Prespecify both in the study record to run both. The CLI cannot verify when the operator chose a contrast.

## Reading the result

- **Coverage** counts the nine or 375 assignments, enabled and disabled cases, reported and missing enabled cases, unexpected disabled reports, and the receipt evidence categories. Repeated receipts contribute one reported window. The safety summary and all-supported counts include submitted evidence on disabled arms so incidents remain visible. Never interpret that aggregate as a treatment effect.
- **Watch pairs** starts from one or 25 planned watch pairs for the chosen comparison. It separates pairs lacking joint eligibility from those missing one or both records and those with two reports. An unknown observation counts as reported. The [paired scorer](paired.md) gives separate complete-pair estimates and missingness bounds for each enabled platform slot. It requires matching UTC windows for the two arms. Repeats in a shared account may be correlated.
- **Stop and investigate** flags any disabled report, receipt without watch permission or recorded send on browse, interest or at or after withdrawal. Send records can repeat across receipt rows. A send alone cannot establish delivery. Investigate the affected route before any further trial.
- **Comparisons** are withheld across the batch for a stop condition, a missing enabled assignment, unsupported evidence, a changed day-one fixture, withdrawal during or before the window or no jointly enabled pair for the chosen comparison. A/B also flags unequal or missing actual read counts on eligible pairs for review and retains the estimates. A recorded unknown, duplicate or invalid receipt requires review. If otherwise eligible, the estimates remain visible for diagnosis.

Exit status 0 means the supplied evidence passes these consistency checks. Status 1 returns an aggregate report for review. Status 2 indicates an invalid file, mismatched identifiers, order or gate decisions, an inconsistent pair, or a local execution failure. A header-only ledger can establish the extent of missing data. Keep all reports private pending disclosure review. No command enrolls a participant, creates a watch or sends an alert.

Audit the six remaining days separately, including late delivery, cancellation, operating cost and device visibility. The tool cannot identify a shared account, prove that an assigned order was followed or verify source evidence. Run the following synthetic regression checks without opening any live account.

~~~sh
python3 -B -m unittest discover -s tests -p test_reconcile.py -v
~~~
