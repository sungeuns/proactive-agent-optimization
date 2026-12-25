# When does a retry rescue an offer?

A missing quote field cost the original receiver **12 of 108** qualifying sale windows. It treated a temporary bad reply from the shop as a permanent failure of the incoming message. Retrying the same authenticated hint recovered those twelve windows. One other defect allowed a delayed registration to recreate a subscription just cancelled by the shopper. The local inbox suppressed its alerts, but the shop still sent unnecessary callbacks.

These results use actual loopback HTTP, signed callbacks and temporary SQLite databases. Catalog data, permission histories, interleavings, faults and timestamps are synthetic. No model, account, external connection, push channel or human receipt is part of this study.

## What changed

The [runner](../experiments/reliability.py) used the same seed and scenarios against the original Python runtime at `f21bc1c` and the corrected runtime. For the original replay we placed the current runner alongside the old `pao/__init__.py`, `pao/core.py` and `pao/http.py` in a disposable directory. Exit failure is expected for the original version. The [saved results](../results/reliability.json) contain the corrected replay and each decision's expected and observed revision, virtual second and total.

| Observation | Original | Corrected |
| --- | ---: | ---: |
| Histories matching every expected receipt or silence | 948 / 960 | 960 / 960 |
| Expected local receipts | 228 | 228 |
| Exact first receipts | 216 | 228 |
| Wrong first revision or timing | 6 | 0 |
| Expected receipt missing entirely | 6 | 0 |
| Unexpected or duplicate receipts | 0 | 0 |
| Cancellations during registration that left a live subscription | 192 / 192 | 0 / 192 |
| Qualifying revision 5 sales caught before correction | 60 / 108 | 72 / 108 |
| Webhook delivery attempts | 3,156 | 2,988 |
| Quote reads including setup | 3,672 | 3,660 |

**Two different denominators matter.** The 960 comparisons ask whether the implementation produced the prescribed outcome given the available signals. The 108 sales count first-dispatch opportunities even when their signals failed. They include only broader-budget watches still waiting at second 390 with a qualifying revision 5 and permission through the correction at second 420. An alert for a subsequent sale cannot count toward that window.

The corrected receiver still missed 36 of those 108 sales. In twelve the hint was already 300 seconds old. Twelve received an intentionally permanent HTTP 413 and twelve exhausted all four attempts against HTTP 503. This group deliberately overweights failures. Its catch rate does not predict real users' results.

- **Incomplete reads.** When the shop returned an incomplete HTTP 200 quote, the old receiver replied 400 on the webhook. The sender stopped. Six shoppers would see a later revision instead and six would remain silent. [The receiver](../pao/http.py) now returns 503 for an invalid upstream quote after authenticating the hint. It leaves the revision and event unconsumed. Invalid incoming messages still fail immediately. Repeated bad reads exhaust the same bounded retry budget.
- **Delayed registration.** [The merchant](../pao/core.py) now remembers cancellations for the duration of in-flight verification requests with that identity. The insert checks cancellation in the serialized write transaction. The last outstanding request releases the marker. Unsubscribing an unknown ID does not allocate a database row. This coordination assumes the lab's single merchant process. A replicated service needs shared ordering across writers.

## Workload

Twelve independent temporary database pairs each serve 16 SKUs, covering each scenario once. Seed 20261225 determines order, kind and KRW thresholds. List prices span KRW 39,000 to 1,500,000. The broader ceiling is 65–90% of list and the tighter ceiling subtracts KRW 500 to 5,000. The 192 SKUs include 120 price cases and 72 restocks. The stress cases share timelines and have no calibration to store traffic.

Each SKU has four activated watches. One has the broader budget, one a tighter budget, one is cancelled while queued and one expires at the dispatch boundary. A fifth enrollment is withdrawn between callback verification and the shop's insert. The test issues that enrollment through the subscription RPC directly to model an enrolling client that disappears before cleanup. Across the run, 768 watches activated and 192 were withdrawn during enrollment.

| Virtual second | Shop and receiver activity |
| ---: | --- |
| 0 | Publish the baseline. Interleave revision 2 between the first grant and subscription. Restore the high quote at revision 3 and enroll the other watches. |
| 45 | Publish an over-budget revision 4 and submit it twice to check idempotence. Drain the initial queue. |
| 90, 91, 389 | Publish revision 5 at different ages. In the correction case publish revision 6 immediately. Close both servers with 68 hints queued per wave. |
| 390 | Reopen both stores and servers. Cancel queued watches, enforce expiry and reverse the pending batch to deliver the correction first. |
| 391, 393, 397 | Drain retries after 1, 2 and 4 seconds of backoff. One scenario revokes the broader watch before the first retry. |
| 420, 450 | End the first sale. Half the cohorts receive another opportunity at their tighter ceiling in revision 7. |
| 480, 520 | Publish an unavailable product and then an in-stock high quote. Check the final inbox and all outbox states. |

The sixteen scenarios cover ordinary delivery, a sale during setup, a rapid correction, stockout, expired quote, wrong currency, a one-won fee, ages 299 and 300 seconds, lost acknowledgment after acceptance, temporary 503, lagged and incomplete reads, 413 rejection, exhausted retries and withdrawal before retry. The shop commits 192 baselines and 1,536 subsequent revisions. The 192 duplicate submissions are additional requests and create no new hints.

The corrected run queued 3,240 hints. Of those, 2,748 were acknowledged, 216 cancelled, 228 expired and 48 failed permanently. Retries brought actual delivery attempts to 2,988. Among 228 local receipts, twelve were for revision 2, 72 for revision 5 and 144 for revision 7. The other 732 histories were silent as specified. The oracle uses a separate scenario table and explicit expected seconds, independent of the renderer, database, delivery code and eligibility function. It also checks the SKU, merchant, kind, currency, stock, amount and quote expiry.

## Reproduce

Run from the repository root with Python 3.10+ and access to loopback sockets. The first command runs a small subset and checks the stored report. The second runs all waves and compares exact bytes. The third runs another seed without overwriting any results. To intentionally regenerate the canonical report use `--save` with default parameters.

```sh
python3 -B -m unittest discover -s tests -p test_reliability.py -v
python3 -B -m experiments.reliability --check
python3 -B -m experiments.reliability --seed 20261226 --waves 2
```

[Regression tests](../tests/test_reliability.py) include two concurrently verified requests cancelled before either can commit. The larger replay deliberately controls ordering and advances time manually. It exercises cold restarts with persisted queues. Abrupt power failure, real throughput, device latency and prolonged outages remain unmeasured.
