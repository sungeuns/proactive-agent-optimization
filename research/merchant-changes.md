# Which merchant change helps a fixed agent?

**Disclosing the full delivered total added 747 valid alerts and lost none in this replay.** Removing quote lag as well raised the net gain to 1,412, but introduced seven additional invalid alerts on balance. Test complete pricing first. Investigate the gap between reading a quote and showing it before relying on faster updates alone.

This is an exploratory reanalysis designed after inspecting failures. It reuses all 43,200 synthetic histories from the [follow-up generator](../experiments/field_followup.py), seeds 13411, 21803 and 30509. The comparisons add no new users, merchants or independent observations. No commercial system or actual conversion was measured.

## Matched results

| Publication | Hits / 22,183 | Coverage | Timely | Gained / lost vs baseline | Invalid | Reads | Requests |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Original | 11,893 | 53.61% | 8,692 | — | 55 | 112,960 | 239,692 |
| Disclose charges | 12,640 | 56.98% | 9,250 | 747 / 0 | 55 | 112,012 | 238,744 |
| Remove quote lag | 12,551 | 56.58% | 9,268 | 660 / 2 | 62 | 108,633 | 235,365 |
| Both | 13,305 | 59.98% | 9,833 | 1,414 / 2 | 62 | 107,613 | 234,345 |

Each history used the original adaptive policy with a four-read cap and no checkout bypass. Timely follows the original field scorer's inclusive 900-second limit from the first eligible opening. Requests include reads and all 126,732 callback attempts, of which 61,513 arrived. Identical budgets permit different actual read counts because earlier success or absence of a revision gap changes retries. All 21,017 negative controls stayed silent in every arm. No duplicate or unauthorized receipt occurred.

The [runner](../experiments/merchant_changes.py) changes only the revision's `known` flag, the quote delay `quote_lag`, or both. Disclosure makes all mandatory amounts visible, including zero charges. No fee is waived. There were 1,775 histories with hidden amounts, 25,840 with positive delay and 1,031 with both. The grading ledger always uses the original history. Permissions, inventory, actual costs, eligibility, page lag, provider outages, packet times and losses, device availability and transport delay stay fixed.

## Two trade-offs

- Removing lag created 16 invalid windows and prevented nine. All invalid alerts came from price corrections. A current quote at read time can still be withdrawn during delivery. The combined arm gained 1,153 timely outcomes and lost twelve.
- Both lost valid outcomes were restocks. In histories `13411-85-602` and `13411-89-233`, every restock packet was lost. A delayed quote on the earlier out-of-stock signal triggered a retry five minutes later that happened to see new stock. A fresh initial quote removed that retry. Neither case supports deliberately slowing the API.

The [report](../results/merchant-changes.json) includes all thirteen scenario breakdowns, paired comparisons and false-window counts. The [tests](../tests/test_merchant_changes.py) check unchanged fees and truth labels, budgets, paired differences and baseline agreement. Regenerate with the first command and verify with the remaining two.

```sh
python3 -B -m experiments.merchant_changes
python3 -B -m experiments.merchant_changes --check
python3 -B -m unittest discover -s tests -p test_merchant_changes.py -v
```
