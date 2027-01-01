"""Compare a Seoul WooCommerce CSV and the same store's Merchant API snapshot."""

from . import offerwatch_renew_connect as src
from . import offerwatch_renew_connect_woo as woo


def convert(woo_bytes: bytes, google_bytes: bytes, krw_fee: int) -> bytes:
    """Keep Woo SKUs only when all default gla_<product ID> terms agree.

    The caller supplies exports from the same store and revision. Neither file
    proves those facts, and the CSV omits both its time zone and its currency.
    """
    tsv = woo.convert(woo_bytes, krw_fee)
    expected = src.feed(tsv)
    src.need(
        type(google_bytes) is bytes and 0 < len(google_bytes) <= src.MAX_BYTES, "size"
    )
    # feed() also accepts tabular data. Only Merchant API arrays qualify here.
    src.need(google_bytes.decode("utf-8-sig").lstrip().startswith("["), "shape")
    try:
        mapped = src.feed(google_bytes)
    except RecursionError:
        raise ValueError("shape") from None
    src.need(len(expected) == len(mapped), "id")

    # Reuse the strict parser on the validated bytes to recover the ID column
    # that woo.convert intentionally omits from its SKU-based TSV.
    rows = src.source.records(woo_bytes.decode("utf-8-sig"))
    header = next(rows)
    number, sku = header.index("ID"), header.index("SKU")
    for row in rows:
        candidate = mapped.pop("gla_" + row[number], None)
        src.need(candidate is not None, "id")
        terms = expected[row[sku]]
        _, sale, start, end, _, _ = terms
        # Retain regular-only rows so cancellations can replace prior sales.
        src.need(sale is None or (start is not None and end is not None), "time")
        src.need(terms[2:4] == candidate[2:4], "time")
        src.need(terms == candidate, "terms")
    src.need(not mapped, "id")
    return tsv
