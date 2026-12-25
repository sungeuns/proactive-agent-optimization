# Import a private pilot ledger

The importer reads the [observation template](observations.csv) and emits a JSON array for the local [evaluator](../docs/engine.js). It uses the Python 3.10+ standard library and never connects to a vendor, merchant or analytics service. All examples here use invented records.

## Reproduce the sample

From the repository root on Linux with Node.js installed, run the following.

```sh
python3 -B -m unittest discover -s tests -p test_import.py -v
python3 -B pilot/import_logs.py pilot/sample-observations.csv | node run.js /dev/stdin
```

The [sample CSV](sample-observations.csv) has 12 records. Two receipts belong to the same window. One unsupported interface is excluded before evaluation. The importer reports 10 windows and one unknown on standard error. The evaluator reports five eligible observed windows, two valid hits, one timely hit, three misses, one false window among four negative windows, three invalid receipts, one duplicate valid receipt and one permission violation.

On a machine without `/dev/stdin`, redirect the JSON to a new file in a private directory and give that path to `node run.js`. Check the first command's exit status before grading. The browser evaluator also accepts the JSON. Prefer opening a trusted local copy of `docs/index.html` if working with sensitive data.

## Prepare the source

- Use the exact template header and column order, UTF-8, comma separators and CSV quoting. Export one study arm per file when arm-level results matter. The grade contains no arm or platform identifiers.
- A unique `run_id` denotes one observation window. Never store real user identifiers in that column. For multiple confirmed receipts, repeat the window with a distinct UTC receipt time on each row. The only fields that may vary within a run are receipt time, observed SKU and total, read time, send time and notes. Identical receipt times are ambiguous and require adjudication. A repeated silent or unknown row is a conflict.
- Specify each timestamp in UTC, for example `2030-02-07T03:04:05Z` or `2030-02-07T03:04:05.012+00:00`. Include seconds. Use at most six fractional digits. Normalize source clocks before import. Supply a positive whole-minute distance between `truth_start_utc` and `truth_end_utc`. Keep authorization, variant, stock, total and price eligibility constant for the window.
- Use `watch`, `browse` or `interest` for intent. Supply the matching consent mode. After revocation use intent `watch`, mode `revoked` and an explicit `revoked_at_utc` no later than the segment start. Split any mid-window revocation into distinct runs. Establish receipt evidence for each segment independently. An in-flight message delivered after withdrawal belongs to the revoked segment.
- Supply `stock` and `qualifies` as `true` or `false`. An out-of-stock offer cannot qualify. Label eligibility from an independent ledger using the user's price limit and applicable conditions. The CSV has no user limit column, so the importer cannot recompute this decision. A missing price, variant or required eligibility label cannot be guessed.
- Enter an exact positive expected total including fees and shipping in integer KRW. Record the observed integer total as received, including a displayed zero if applicable. Leave optional clocks and read count blank when missing. A send time may precede the window, including in-flight alerts, but cannot follow a known receipt.

| Evidence status | Meaning | Evaluator input |
| --- | --- | --- |
| `received` | Device receipt, observed SKU and total all verified | One or more receipt objects |
| `silent` | Operator independently verified no receipt | Empty list |
| `unknown` | Receipt telemetry unavailable, even if the merchant logged a send | Null, excluded from scoring denominators |
| `unsupported` | Explicitly verified that the interface is unavailable | Separate count on standard error, excluded from JSON |

A run ID and evidence status are always required. Unsupported rows can omit ground truth and may not claim a send or receipt. All other rows need complete truth and permission data. A partial receipt needs review. Do not relabel an incomplete notification as silence. The importer rejects invalid batches before emitting any JSON, including header-only or unsupported-only batches. It accepts up to 50,000 input records and 10,000 evaluator windows.

## What leaves the ledger

The JSON contains only file-local codes such as `R00001` in first-seen order, consent modes, eligibility, elapsed minutes, KRW totals and relative variant labels. The expected SKU is always `target`. An observed SKU becomes `target` for an exact match or `other` otherwise. Each receipt time is the signed difference from the truth start, rounded down to whole minutes. One second early becomes −1. The exact end of a 45-minute window becomes 45, which the evaluator rejects. This preserves the exclusive expiry and strict 15-minute deadline.

Original run and pair IDs, merchant or customer names, platform, UTC timestamps, SKU strings, notes and the data file path are excluded from the output. Prices, order of rows and timing patterns can still be sensitive. Keep both source and converted data private, and publish only reviewed aggregates. Counts or an error with a record number go to standard error. Assign each receipt to exactly one run. The template contains no globally unique receipt ID, so cross-window duplication cannot be detected automatically.
