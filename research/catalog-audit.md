# Which products can an agent read?

Run the [read-only audit](../tools/catalog_audit.py) before [preparing a catalog](prepare-catalog.md). It counts missing terms and tests each product with the actual JavaScript offer reader. A separate check sends the entire original file through the compiler. The only output is an aggregate JSON report. No file is changed, no URL is followed and no catalog, SKU, path, price or observation timestamp appears in the report.

## Try three products

Use Python 3.10+, Node.js 20+ and a local IANA time zone database. In this synthetic example the merchant has confirmed free shipping, an inclusive New York end date and an exclusive deadline for timestamps that contain an offset.

~~~sh
python3 -B tools/catalog_audit.py - --scope USD-US-all-in \
  --observed-at 2025-03-09T12:00:00Z --through-zone America/New_York \
  --price-instant --fixed-shipping 0 <<'JSON'
{
  "@type": "ProductGroup", "@context": "https://schema.org",
  "hasVariant": [
    {"@type":"Product","sku":"A","offers":{"@type":"Offer","price":"15.99","priceCurrency":"USD","availability":"https://schema.org/InStock","priceValidUntil":"2025-03-09"}},
    {"@type":"Product","sku":"B","offers":{"@type":"Offer","price":"16.99","priceCurrency":"USD","availability":"https://schema.org/InStock","priceValidUntil":"2025-03-10T02:00Z"}},
    {"@type":"Product","sku":"C","offers":{"@type":"Offer","price":"17.99","priceCurrency":"USD","availability":"https://schema.org/InStock"}}
  ]
}
JSON
~~~

All three lack shipping. One has a date, one a timestamp, one no deadline. **Zero rows pass without policy and two pass with the three declarations.** The third still needs a deadline. The full file fails and the command exits 1. The counts overlap because each product can have multiple missing terms.

For a file, use its real observation time and market. Omit all optional policy flags for the first inspection. The diagnostic revision defaults to 1. Use `--version` to match the exact intended revision.

~~~sh
python3 -B tools/catalog_audit.py source.json --scope KRW-KR-all-in \
  --observed-at 2030-01-01T09:00:00+09:00 --version 7
~~~

## Read the counts

| Field | Interpretation |
| --- | --- |
| `rows`, `deadline` | One row per Product or inline variant. Each contributes to exactly one category. Date-only and zoned timestamp counts refer to syntactically valid `priceValidUntil` values. An existing `validThrough` is separate. Two simultaneous fields conflict. A missing or unsupported direct Offer has its own category. |
| `missing_shipping`, `missing_shipping_by_deadline` | Counts direct Offers where the shipping field is absent. The second field shows overlap with every deadline category. An explicit null or broken shipping policy fails validation without being treated as missing. |
| `identity_blocks` | Missing or invalid SKUs, all rows with repeated exact SKUs across the file and remaining variants in groups with duplicate local IDs. These rows cannot pass in isolation. |
| `baseline`, `selected` | Baseline uses no optional terms. Selected applies only the supplied merchant declarations. Both use the same market and observation. |
| `rows_passing`, `available_at_observation` | Each Product is tested separately, retaining its parent group's context. The first count includes readable expired and sold-out offers. The second requires in-stock terms that had not expired at observation. |
| `gained`, `lost` | Paired changes in row validation. An explicit catalog-wide rate can invalidate a row with a different published charge. The compiler never overwrites the charge. |
| `whole_file_passes` | Result of compiling the complete unfiltered input. Use this for the file decision. Even 250 individually valid products fail together as 250 separate top-level blocks because the compiler accepts at most 32. |

Exit 0 means the selected file compiles. Exit 1 means the report is available but the file fails. Exit 2 means no trustworthy report could be produced. Check for malformed UTF-8 or JSON, duplicate keys, unsupported numeric precision, invalid options, unsupported input shape, input above 1 MiB or missing runtime dependencies.

Use public JSON-LD with the same [scope and policy rules](prepare-catalog.md#choose-only-the-rules-that-apply) as the compiler. The audit cannot infer tax, shipping, buyer eligibility, a missing deadline or current catalog freshness. It provides no evidence of checkout accuracy or notification delivery. The [tests](../tests/test_catalog_audit.py) include a 150-variant group and a 250-block input. One batch checks all rows, with at most two additional Node launches for the whole-file comparisons.

~~~sh
python3 -B -m unittest discover -s tests -p test_catalog_audit.py -v
~~~
