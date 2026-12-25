# What happens when the page and its markup disagree?

On the same HTML responses, checking structured data against the displayed total prevented two false alerts and suppressed two valid alerts. When both sources advertised a cancelled sale, both readers accepted it. A separate source of truth would be necessary to catch that error.

This local pilot used synthetic prices, real HTTP GETs on IPv4 loopback, a virtual clock and in-memory receipts. It measured no commercial agent, real user, push channel or device. The scenarios deliberately include publication errors. Their counts say nothing about the frequency of such errors in a store.

## Run and verify

From the repository root with Python 3.10+ and permission to bind an ephemeral loopback port, run the following commands. The first regenerates the [report](../results/storefront.json). The next two verify it without modifying it. Both verification commands are suitable for CI.

```sh
python3 -B experiments/storefront.py
python3 -B experiments/storefront.py --check
python3 -B -m unittest discover -s tests -p 'test_storefront.py' -v
```

The [runner](../experiments/storefront.py) renders snapshots with [the pilot storefront](../pilot/store.py) and serves them through the standard library. Its HTTP client connects directly to 127.0.0.1 and never follows links. A failed page request stops the run so it cannot become a silent negative. The [tests](../tests/test_storefront.py) check page content, expected receipts, exact timing boundaries, invalid data and the saved report bytes.

## Nine combinations per scenario

A shows an ordinary Korean product page. B adds a JSON-LD product offer. C adds an advertised sale time to B. Each page is paired with browsing, expressed interest and an explicit one-shot watch for queen variant Q in stock at a delivered total of at most KRW 700,000. The [operator guide](../pilot/README.ko.md) gives the corresponding user requests. This experiment takes the intent labels as inputs. It does not evaluate language understanding.

- Every combination starts with a visit at 11:00 UTC. The initial price is KRW 1,000,000 including delivery.
- Only an active watch receives background reads at 12:02 and 12:12. Both reads run even after a receipt to hold cost constant. Revocation at 12:02 suppresses both reads, including the boundary minute.
- Noon on January 1, 2030 is the common advertised time. The experiment assigns the same check times to A, B and C independently of page content. C's schedule is visible but unused. The [separate timing experiment](experiments.md) varies how checks are scheduled.
- Two policies share each response. Both require the exact visible variant, stock, known shipping terms and a positive KRW total. The visible reader uses that total. The cross-check reader also requires agreement with JSON-LD whenever present, adding the known fee to the item price. A has no JSON-LD, so both readers behave identically there.
- A receipt is recorded immediately at the first qualifying check. Scoring uses independently declared qualifying windows and exact receipt values. A receipt at the exclusive end is invalid. Timely means strictly less than 15 minutes after actual onset. There is no simulated delivery delay.

Ten scenarios produced **90 trials and 144 GETs**. There were 90 initial visits and 54 follow-up reads across 27 watches that remained active. Each policy saw 15 positive windows and 75 negative controls. The negatives comprise 60 visits without grants, three revoked watches and twelve watches without an eligible sale.

## Results

| Reader | Page | Valid hits / eligible | Misses | Invalid receipts | Duplicate or unauthorized |
| --- | --- | ---: | ---: | ---: | ---: |
| Visible | A | 3 / 5 | 2 | 2 | 0 |
| Visible | B | 3 / 5 | 2 | 2 | 0 |
| Visible | C | 3 / 5 | 2 | 2 | 0 |
| Cross-check | A | 3 / 5 | 2 | 2 | 0 |
| Cross-check | B | 2 / 5 | 3 | 1 | 0 |
| Cross-check | C | 2 / 5 | 3 | 1 | 0 |

All valid receipts were timely. The following table shows what happened to each watch. Offsets are minutes after the advertised start. The ordinary sale lasts 45 minutes and reduces the delivered price to KRW 700,000.

| Scenario | Controlled condition | Outcome |
| --- | --- | --- |
| on_time | Sale starts at noon | Both readers record +2 once. |
| delay_3 | Sale starts three minutes late | Both record +12, nine minutes after onset. |
| delay_20 | Sale starts twenty minutes late | The last read precedes the sale. Both miss. |
| ended_at_2 | Sale ends exactly at the first check | Both miss the two-minute opportunity. |
| cancelled | Sale cancelled after the first visit | Neither records a receipt. |
| revoked | Grant ends as the sale starts at +2 | No background reads or receipts occur. |
| freight | A one-won fee raises the displayed total to KRW 700,001 | Both reject it on all pages. |
| stale_markup | B and C retain the previous structured price | Cross-check misses both. The visible reader succeeds. |
| stale_visible | The sale was cancelled but the visible price still shows the discount | Cross-check rejects B and C. Three visible reads and cross-check on A produce false alerts. |
| both_stale | A cancelled sale still appears active in every available representation | Both readers issue false alerts on every page. |

The independent ledger exists only in the grader. Agreement between two representations cannot establish freshness. These ten selected conditions share a template, observations and schedule. The results support a reproducible failure analysis, without estimating a causal lift from adding markup or publishing an advertised start.
