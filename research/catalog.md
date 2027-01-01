# Test a scheduled sale from three TSV files

Compare two frozen catalog exports against the same independent checkout history. A merchant can use this before publishing a sale schedule or changing a shipping charge. The [importer](../tools/catalog.py) and [replay](replay.md) run locally with Python 3.10+ and Node.js 20+. Each SKU gets a simulated one-shot request for the same test ceiling.

~~~sh
python3 -B tools/catalog.py examples/catalog --start 2030-01-01T00:00Z --end 2030-01-01T01:00Z --ceiling 700000 --checks 0 600 2400 | node tools/replay.cjs --require-clean -
~~~

Expect six reads per arm and exit 0. In the [original feed](../examples/catalog/before.tsv), Q1 lacks a sale and Q2 incorrectly advertises free delivery. The [proposed feed](../examples/catalog/after.tsv) adds Q1's sale and Q2's KRW 30,000 shipping cost. The [checkout ledger](../examples/catalog/checkout.tsv) confirms a Q1 total of KRW 700,000 and Q2 at KRW 710,000 during the sale. At the default 15-second display delay the change gains one valid display and prevents one wrong display. Try `--checks 0 2400` to miss the entire sale. The strict gate exits 1.

## Relative savings

For a request such as a further 24% off, keep an independent starting total per SKU. Add [baseline.tsv](../examples/catalog/baseline.tsv) with exactly one id, at and total per product. Each total must be an available, verified KRW checkout amount including fees under the same purchase terms at the exact watch start. Do not infer baselines from later prices or the proposed corrections. The [local CLI](../tools/drop.py) computes each ceiling in whole won, rounding down and holding it fixed across both arms. The baseline remains private. A replay contains the derived limits. [Korean walkthrough](drop.ko.md)

~~~sh
python3 -B -m tools.drop examples/catalog --start 2030-01-01T00:00Z --end 2030-01-01T01:00Z --percent 24 --checks 0 600 2400 | node tools/replay.cjs --require-clean -
~~~

## Prepare your own panel

Use one domestic Korean delivery scope, shipping method, entitlement and quantity. Include all mandatory charges in the item and shipping amounts. Resolve account settings, tax, location rules and discounts before export. Stock and shipping remain constant through the test. Only a scheduled sale changes the projected catalog price. Use [timed observations](replay.md) for dynamic inventory, multiple promotions, per-buyer terms or revocation.

Copy the three filenames into a private directory. Replace product IDs consistently with local aliases and choose a synthetic ceiling. The importer writes the normalized rows, including aliases, amounts and timing, to standard output. Pipe directly to the command above or save locally and open in the [browser](../docs/replay.html). No upload or account is needed. The comparison estimates possible displays from supplied data. It cannot establish actual marketplace processing, agent visits or device delivery.

### before.tsv and after.tsv

Project exactly the six columns below from each export. The local subset uses tab separators and unquoted cells. Order is flexible. Every ID appears once per file. The importer rejects extra or repeated columns, ambiguous shipping rates and unsupported terms. Google documents additional formats and options beyond this subset.

| Column | Accepted values |
| --- | --- |
| [id](https://support.google.com/merchants/answer/6324405?hl=en) | 1–50 ASCII letters, digits, periods, underscores or hyphens. Exclude single and double dots and aliases differing only by case. |
| [availability](https://support.google.com/merchants/answer/6324448?hl=en) | `in_stock` or `out_of_stock`. |
| [price](https://support.google.com/merchants/answer/6324371?hl=en) | Positive whole won, e.g. `900000 KRW`. Exact .0 and .00 suffixes are accepted. No rounding or currency conversion. Every total fits a positive safe integer up to 9,007,199,254,740,991. |
| [sale_price](https://support.google.com/merchants/answer/6324471?hl=en) | Lower positive amount in the same format. Leave both sale columns empty when no sale is scheduled. |
| [sale_price_effective_date](https://support.google.com/merchants/answer/6324460?hl=en) | Two timestamps separated by a slash. Use `2030-01-01T09:10+0900/2030-01-01T09:40+0900` or minute-resolution UTC with Z. |
| [shipping](https://support.google.com/merchants/answer/6324484?hl=en) | One fixed destination-wide rate, e.g. `KR:::30000 KRW`. Leave the region and service positions empty. Free shipping requires `KR:::0 KRW`. |

### checkout.tsv and the common clock

Use a separately maintained source for the actual delivered total, stock and period of availability. Copying the same catalog cannot detect shared errors. Supply `id`, `start`, `end` and `total`. Use the same timestamp syntax and whole-won format. Enter `out_of_stock` in the total column for confirmed unavailability. Give up to 64 nonoverlapping intervals per SKU within the watch. Cover the entire watch, including full-price periods.

The importer keeps the union of all three ID lists in ASCII order. A missing product on either side becomes a null observation. A missing checkout record or any gap makes the whole SKU's ledger unknown. Such rows remain visible in the report and fail the strict gate. A SKU missing from all three inputs cannot be detected. Reconcile the planned list before comparing.

Give 1–64 strictly increasing check offsets in seconds from the watch start. The replay includes each start and excludes each end. A regular quote expires at the next sale start, a discounted quote at its end and all quotes by the end of the watch. These are local scoring conventions. Input is capped at 1 MiB per UTF-8 file, 1,000 distinct SKUs and 1 MiB for the generated JSON. Malformed input exits 2 without a partial panel. Recheck with `python3 -B -m unittest discover -s tests -p test_catalog.py`.
