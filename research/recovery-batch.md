# One trip to recheck distinct offers after a disconnect

A merchant with a broad catalog can have little [same-product overlap](retail.md). A persistent host that comes back online can still bundle **separately approved** checks for different products at that merchant. The lab cut 100 recovery requests to one while checking 100 resources on both sides. It saved 99 HTTP round trips. Each response still carries a price revision per SKU.

| Distinct offers | Setup reads in each arm | Recovery POSTs or GETs, individual → batch | SKU reads in each arm | Valid local receipts in each arm |
| --- | ---: | ---: | ---: | ---: |
| 1 | 2 | 1 → 1 | 1 | 1 |
| 10 | 20 | 10 → 1 | 10 | 4 |
| 100 | 200 | 100 → 1 | 100 | 34 |

The [runner](../experiments/recovery_batch.py) starts from independent subscriptions in the single public KRW context. Each product has a 64-character alias. The merchant lowers every price and then either keeps it, raises it above the cap or runs out of stock. Both servers restart after ten virtual minutes with the original databases. Pending notifications have passed the five-minute freshness limit. The [earlier recovery reader](reconnect.md) performs one HTTP GET per approved grant. The new reader sends one authenticated loopback POST for the distinct SKUs. The test checks recipient, SKU, payable total and revision against independent expectations. No alerts leave the host.

~~~sh
python3 -B -m experiments.recovery_batch --check
python3 -B -m unittest discover -s tests -p test_recovery_batch.py -v
~~~

Omit `--check` to regenerate the [report](../results/recovery-batch.json). The 100× figure concerns requests during recovery only. Even including only initial reads and recovery calls, the 100-product comparison is 300 versus 201. Device receipt, bandwidth, end-to-end latency and merchant billing require their own measurements.

## Host integration

1. From the trusted user surface obtain explicit approval to recheck the individual watch once after a disconnect. Call `host.agent.approve_recovery(sid, approved=True)` while it is active. The host controls the timing of the approval. The ordinary subscription by itself permits no recovery read.
2. Call `host.agent.cancel_recovery(sid)` to withdraw only this extra permission. The original watch can still receive events. Normal watch cancellation and expiry also block future claims.
3. At recovery call `host.recover()`. This redeems up to 100 active, unspent grants, grouped by exact SKU in the lab's one context. If `more` is true another call can process the remaining queue. Group transport IDs are excluded. Report claimed grants, distinct resources, failed reads and decision counts separately.
4. Claim commit authorizes the in-flight read. It spends each approval before network I/O. No implicit renewal follows timeout, malformed response or restart. Every response must cover the exact requested set once. A missing, duplicate, extraneous or malformed revision fails the batch. The internal endpoint returns ledger state, including price invalidations. It is private to the lab.
5. Revocation or a newer authenticated hint during the request can still suppress delivery. Apply the normal transactional decision to each grant. An interruption between grants can leave partial receipts and spent permissions for the rest. The tests exercise this outcome. Ordinary subscriptions continue independently, with no second receipt for completed grants.

Bundling reveals that the same host monitors the requested SKUs together. Neither watch IDs nor ceilings enter the request. One lost response affects every claimed grant. Reuse only in the intended merchant and authorization context. The [shared-subscription experiment](fanout.md) addresses a different cost during normal operation.
