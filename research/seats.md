# Can an offer watch handle two adjacent seats?

A shopper asks for an alert if two adjacent seats open for *Orchard* on January 6, 2030 at 19:00 UTC+9 in the Floor section. The maximum total is KRW 120,000 including all charges. The shopper grants one alert. Nothing can reserve seats, initiate a transaction or reach a user.

**Main finding.** Preserve the highest trusted revision even when the venue has no seats to quote. A sold-out map can invalidate a previous alert. Storing revisions only for available pairs allowed a delayed message about a pair that had already disappeared to create a receipt.

The [offline experiment](../experiments/seats.py) exercises the [Offer Watch](../PROFILE.md) agent and SQLite inbox with synthetic inputs. The seat rules are an experimental extension. All clocks, seats, prices, corrections, delivery paths and authenticated origin labels are fixtures. No live ticketing platform, other agent service, language model, notification channel or device took part.

## Which two seats?

The fictional venue has two rows split by a center aisle. Physical neighbors are consecutive entries **within one block**.

| Row | Left block | Right block |
| --- | --- | --- |
| A | A1, A3, A5 | A2, A4, A6 |
| B | B1, B3, B5 | B2, B4, B6 |

A1 and A3 are neighbors. A1 and A2 are across the aisle. For each of the 4,096 possible availability masks over twelve seats, the study compared two policies under two price schedules. The count policy proposes the two least expensive free seats, breaking ties by seat ID. The map policy proposes the cheapest physically adjacent pair. Both add KRW 2,000 per ticket and KRW 2,000 per order and enforce the same ceiling.

The oracle uses eight independently enumerated edges in numeric occupancy order and an explicit KRW 6,000 group charge. It accepts any available, affordable neighboring pair. The map policy instead traverses blocks and computes the fees from the quote. The two schedules reuse the same occupancy masks. These are exhaustive checks of one artificial layout, with no estimate of how often each mask occurs in practice.

| Price schedule | Policy | Eligible masks | Valid pairs | Alerted when no pair qualified | Picked wrong seats despite a valid pair | Silent |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Flat | Count | 3,471 | 975 | 612 | 2,496 | 13 |
| Flat | Map | 3,471 | 3,471 | 0 | 0 | 625 |
| Tiered | Count | 2,496 | 816 | 1,465 | 1,680 | 135 |
| Tiered | Map | 2,496 | 2,496 | 0 | 0 | 1,600 |

Flat tickets cost KRW 57,000 each, exactly reaching the ceiling after fees. The tiered list ranges from KRW 48,000 to 63,000. When all seats are free, the two cheapest tiered tickets are B1 and B2 across the aisle. The cheapest valid pair is B1 and B3 for KRW 105,000. Returning only a count and the lowest unit price would leave the agent unable to establish that pair.

## What transfers to a persistent watch?

A second test runs 29 scripts with a separate database for each. It starts from an unavailable baseline, checks an explicit restock grant and advances a virtual clock in whole seconds. The local map reader checks performance, date, time, section, seat IDs, adjacency and required fees. It projects a verified pair into a single SKU for this exact request. The existing PAO agent checks currency, total, grant state, version, expiry and one-shot delivery. A local table stores the chosen pair by subscription and revision so a reopened reader can resolve the inbox evidence.

Seven scripts produced one receipt each. The remaining 22 produced none. The scripts prescribe which revision, pair, amount and second should reach the inbox. Agreement means the code matched those expectations. For example, a missing signal is expected to produce silence even though an opportunity could have existed. This measure cannot establish real-world detection rates.

- The direct and peer routes can carry the same origin reference. Reversing their order yielded the same single receipt and one post-setup quote read. A further opening after completion stayed silent. With only the trusted peer available, enabling that route recovered the opening. Untrusted sources caused zero reads.
- Missing permission, withdrawal before dispatch, withdrawal during the quote read and exclusive grant or quote expiry suppressed the receipt. Wrong show, date, time, section or currency, a repeated seat ID, separated seats, hidden fees and a one-won overrun also stayed silent.
- A sold-out correction before commit suppressed the opening. A later fresh opening produced a single receipt for B2 and B4. A quote behind an announced revision could succeed after the replica caught up.

### Two counterexamples

At second 15, the publisher announces sold-out revision 3. At second 17, a delayed peer forwards the revision 2 opening. Its reader happens to serve the stale revision 2 map. Without the extra revision evidence the adapter had sent no pair at revision 3 to the scalar receiver. The inbox therefore accepted A1 and A3 at second 18. A second script starts with a revision 4 hint whose quote replica still returns revision 2. It exposed the same failure.

The seat adapter persists the maximum trusted hint revision and observed in-scope map revision per watch. A quote below that minimum cannot justify an alert. Both scripts now stay silent when the database is reopened between deliveries. The [report](../results/seats.json) keeps the alternate traces under `without_revision_floor`. Only verified origin evidence may advance this minimum. A fabricated high revision could otherwise prevent delivery.

## Implementation limits

The runner processes one arrival at a time. Its map lookup, version update, pair evidence and inbox decision use separate steps. A concurrent implementation needs ordering across those steps and a fresh check at the last delivery boundary. The experiment assumes immutable, monotonically versioned maps, one stable layout, a single section and no dynamic eligibility rules. An unexpected layout change, accessible-seat restrictions or a requirement for group-specific checkout quotes would need additional evidence. A displayed seat may sell before the user acts.

A peer represents an already trusted copy of the original reference. The test implements no network protocol, signature verification or peer discovery. A real relay would need authenticated provenance, a scoped grant and a remote cancellation path. It should never forward the shopper's budget or imply booking authority.

## Reproduce

From the repository root with Python 3.10 or later, run these commands.

~~~sh
python3 -B -m experiments.seats --check
python3 -B -m unittest discover -s tests -p test_seats.py -v
~~~

The first command compares the regenerated report byte for byte with the checked-in copy. The [regression suite](../tests/test_seats.py) covers the topology, invalid amounts, duplicate references, trust boundary and stale-map controls. Use `--save` instead of `--check` to regenerate the fixture after an intentional change.
