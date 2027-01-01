# What time did the store actually save?

**33 of 80 synthetic schedules moved in time while keeping the same duration.** The [stored values](../results/woo-dates.json) expose a problem a duration check would miss. In a Seoul store, a two-hour offer starting at `2030-01-02T10:00+09:00` saved as `2030-01-01T16:00:00Z`, nine hours early. That error could put the entire alert window before the intended sale.

The [date experiment](../optional/woo/dates.php) first used six draft products in a disposable Seoul store. Five schedules matched both expected fields. After seeing the offset error, we expanded the panel to 16 formats across five new installations of WordPress 7.2 and WooCommerce 11.4.1. The 80 cases include the original six controls in Seoul. These deliberately chosen formats reveal failure modes. Their frequency among merchants is unknown.

The importer maps English CSV headers explicitly, runs `WC_Product_CSV_Importer::import()`, then opens a new product object for each imported ID. The test reads stored dates through the WooCommerce product API and converts them to UTC. Every product must be a new draft with its original test prices. A failed, skipped or ambiguous import stops the experiment.

WooCommerce's [CSV guide](https://woocommerce.com/document/product-csv-importer-exporter/) recommends the store's local timezone. The [11.4 developer notice](https://developer.woocommerce.com/2026/12/01/woocommerce-11-4-pre-release/) says a date-only end now means the last second of that day, which can change a previously imported schedule when the CSV is reimported. The offset and epoch rows below explore how alternative representations travel through this particular importer.

## Original controls in Seoul

Every input refers to January 2, 2030 in Seoul. A timed window starts at 10 am and ends at noon local time. Expectations are independent constants in the fixture. A missing end must stay missing.

| Format | Start cell | End cell | Expected saved UTC times |
|---|---|---|---|
| Bare dates | 2030-01-02 | 2030-01-02 | Jan 1 15:00:00 to Jan 2 14:59:59 |
| Store-local seconds | 2030-01-02 10:00:00 | 2030-01-02 12:00:00 | Jan 2 01:00:00 to 03:00:00 |
| Offset and seconds | 2030-01-02T10:00:00+09:00 | 2030-01-02T12:00:00+09:00 | Jan 2 01:00:00 to 03:00:00 |
| Offset and minutes | 2030-01-02T10:00+09:00 | 2030-01-02T12:00+09:00 | Jan 2 01:00:00 to 03:00:00 |
| Unix seconds | 1893546000 | 1893553200 | Jan 2 01:00:00 to 03:00:00 |
| Open end | 2030-01-02 10:00:00 | Empty | Jan 2 01:00:00 with no end |

## Expanded results

Eight formats matched both fields in all five stores. They were bare dates, store-local seconds, Unix seconds, an empty end with a local start, and full seconds with `Z`, `+00:00`, `+09:00` or July's `-04:00`. The table gives the observed shift of **each** boundary for the other eight formats. Positive means later than intended.

| Store | Pairs matched | January minutes¹ or compact offset² | July minutes with -04:00 | Seconds with +05:30 |
|---|---:|---:|---:|---:|
| Asia/Seoul | 8/16 | −9 h | −9 h | +30 min |
| America/New_York | 8/16 | +5 h | +4 h | +30 min |
| Europe/Paris | 8/16 | −1 h | −2 h | +30 min |
| Asia/Kolkata | 8/16 | −5 h 30 min | −5 h 30 min | +30 min |
| UTC | 15/16 | 0 | 0 | +30 min |

¹ Minute precision with `Z`, `+00:00`, `+09:00` or `+05:30`.

² Compact `+0530` at either minute or second precision.

In the tested source, `WC_Data::set_date_prop()` takes a dedicated path for complete seconds followed by `Z` or a colon-separated offset. Its [WordPress offset helper](https://developer.wordpress.org/reference/functions/iso8601_timezone_to_offset/) expects numeric offsets shaped like `+0530` and reads the minutes starting at the fourth character. With `+05:30` this starts at the colon and the numeric conversion loses the 30 minutes. That explains the uniform delay even in UTC.

The other seven formats fall back to a conversion that first renders the instant in UTC, then treats the rendered clock reading as store-local time. This accounts for the varying shifts and for the UTC store masking the problem.

## Can a merchant repair an existing catalog by SKU?

In five fresh stores the [update experiment](../optional/woo/patch.py) seeded the same 80 drafts and used the [merchant converter](../tools/woo_dates.py) on their **original intended inputs**. It passed the exact output bytes to the [WooCommerce importer](../optional/woo/patch.php) with “Update existing products” enabled. Only `SKU`, `Date sale price starts` and `Date sale price ends` were mapped. The input contained no product IDs or prices. A current export of already shifted dates cannot reconstruct the original intent by itself.

| Observation | [Measured result](../results/woo-patch.json) |
|---|---|
| Pairs matching the intended UTC fields | 47/80 before, 80/80 after |
| Existing product IDs updated | 80, with no creations, skips, failures or warnings |
| Incorrect schedules fixed | 33/33 |
| Previously correct schedules retained | 47/47 |
| Unchanged product fields checked below | 80/80 |
| Repeat import with identical CSV and fresh PHP process | 80/80 retained all checked fields and dates |

Each row records the initial product ID, SKU, name, draft status, regular and sale prices, stock management, quantity, stock status and backorder policy. The `changes` object holds any different values after the first update. Each store included a managed sold-out draft, one with seven units and 14 with unmanaged inventory. All products were simple drafts. Other fields, variations, published listings, importer extensions, audit timestamps and side effects were outside this comparison.

**A blank end did not erase an existing deadline.** In a separate two-row file per store, the importer moved the start from midnight to 01:00 local and kept the old end in all five stores. It skipped the unknown SKU alongside it, creating nothing and reporting no failure or warning. An already open-ended product stayed open-ended in the main panel. Always reconcile the SKU list and the skipped count, then read both saved dates. If the intent is to remove an existing deadline, verify that edit separately in the store.

The lab calls the converter's internal `review()` function to include these blank-end controls. The merchant CLI now refuses `--emit` for files containing a blank end. Its review mode still counts those rows.

## Before scheduling an alert

For an absolute timestamp, convert the instant to UTC and emit full seconds with `Z`. Both `2030-01-02T10:00+09:00` and `2030-01-02T06:30:00+05:30` become `2030-01-02T01:00:00Z`. Their respective noon and 08:30 ends become `2030-01-02T03:00:00Z`. Simply adding seconds leaves the half-hour problem intact. For local inputs, establish the store timezone and the date-only end convention before conversion. Resolve any repeated or missing local clock time with the merchant. The [repair plan](woo-plan.md) describes additional controls.

Compare both saved instants to the intended instants. A plausible duration cannot establish that either boundary is correct. If either differs, withhold the timing suggestion and check the import mapping, timezone and cell format. Leave an unbounded sale out of the [bounded timing reader](window.md). Never extend the user's grant.

The stored value is a boundary of the sale schedule. In the tested source, `WC_Product::is_on_sale()` considers the end passed when the stored end second is strictly earlier than the current second. The host uses an exclusive cutoff. A merchant mapping the last included whole second to a half-open interval must specify that convention and confirm the effective price independently. An earlier offer withdrawal or a revoked permission still takes priority.

This exercise tests the CSV importer and stored dates. It does not test automatic header detection, an administrator's spreadsheet software, scheduled job execution, live price activation, checkout or receipt. Retest after changing the WooCommerce version or store timezone.

## Reproduction

The [offline tests](../tests/test_woo_dates.py) reconstruct expected instants from the raw cells with Python's timezone database. Run `python3 -B -m unittest discover -s tests -p test_woo_dates.py` from the repository root.

For a fresh import, the [runner](../optional/woo/dates.py) uses the [private runtime](../optional/woo/runtime.py) with PHP CLI, MariaDB and local copies of [WordPress 7.2](https://wordpress.org/wordpress-7.2.zip) and [WooCommerce 11.4.1](https://downloads.wordpress.org/plugin/woocommerce.11.4.1.zip) under `artifacts/woo/` as `wordpress.zip` and `woocommerce.zip`. The runtime checks archive hashes and creates each database in a private temporary directory. As an ordinary user, run `python3 -B -m optional.woo.dates --check` to compare all fields against the frozen report. A second run reproduced it byte for byte.

Run `python3 -B -m optional.woo.patch --check` to repeat the existing-SKU experiment using that runtime. A second set of five disposable stores reproduced the update report byte for byte. The [offline update tests](../tests/test_woo_patch.py) use the two frozen reports and the current converter. Run `python3 -B -m unittest discover -s tests -p test_woo_patch.py`.
