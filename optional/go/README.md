# Go consumer for Offer Watch 0.2

This optional example uses the Go standard library (Go 1.18 or later). From the repository root, run either command to evaluate a fresh stream of cases.

~~~sh
python3 -B -m pao.conformance --blind | go run optional/go/consumer.go
python3 -B -m pao.conformance --blind | go run optional/go/consumer.go --revisions
~~~

To score all 21 blind cases, save the first output and pass its path to `python3 -B -m pao.conformance --blind --compare FILE`. For the second output, use `python3 -B -m pao.conformance --blind --revisions --compare FILE`.

The input is one JSON object with `profile`, `clock`, `watch` and `cases`. Each case carries only `id`, `approved`, `kind` and `steps`. The decoder rejects unknown fields, including answer keys. The decision function never sees the case ID.

The default output maps each ID to its integer receipt count. With `--revisions`, the value is an array of observed offer revisions. Silence produces `[]`. An alert on a new sale at revision 6 produces `[6]`. A stale alert on a withdrawn sale could have the same count and a different revision.

## Input boundaries

Use whole UTC seconds, a positive lifetime of at most 604,800 seconds and integer JSON tokens for all numeric fields. Prices and ceilings range from 1 through 9,007,199,254,740,991 KRW. Keep the price-watch ceiling below the initial 1,000,000 KRW quote. A restock watch starts out of stock. The consumer rejects invalid inputs before writing any results. Revoking a watch that was never approved leaves the inbox empty.

Run the [25 additional cases](../../research/conformance-delta.md) with `python3 -B -m unittest discover -s tests -p 'test_conformance_edges.py' -v`. The Go check builds a temporary binary using only the standard library. It skips when the Go toolchain is absent.

## Scope and origin

A separate coding agent first implemented the consumer using the English README, [profile](../../PROFILE.md) and example inputs from the 0.2.0 archive at commit `de4326d`. The agent filtered out answer fields before running the consumer and used the archive comparator afterwards. The original 18 count checks passed. During integration we added revision output and clarified that a valid newer quote advances the stored revision even when its currency or stock fails the watch.

This is a controlled reproduction within the project. External adoption remains unverified. The simulation uses a single merchant, an in-memory ledger, an explicit clock and a local one-shot inbox. A queued update changes the offer immediately. Dispatch looks up the latest offer. The example assumes authenticated hints and a current authoritative ledger. It does not test network delivery, durable storage, concurrent edits, provider behavior or device receipts.
