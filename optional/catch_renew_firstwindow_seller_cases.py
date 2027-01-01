"""Inputs and expected cursor interpretations for the isolated WooCommerce lab."""

FIRST_FEE = 12000
FEES = {
    "descending": [11000 - 10 * i for i in range(257)],
    "ascending": [10000 + 10 * i for i in range(257)],
    "flat": [13000] * 257,
    "mixed": [1000 + ((i * 43) % 23) * 400 for i in range(257)],
}


def cases():
    head = 1 + len(FEES["descending"])
    # WP values, transport, expected cursor. None means suppress the extension.
    return [
        ([], None, 0),
        (["1"], None, 1),
        (["2"], "2", 2),
        ([], "11", 11),
        (["1"], "2", None),
        (["2", "2"], "2", None),
        (["1", "2"], None, None),
        ([], "01", None),
        *[
            ([v], None, None)
            for v in (
                "",
                "0",
                "01",
                "1, 1",
                "1.0",
                "-1",
                "+1",
                " 1",
                "1 ",
                "1\n",
                "1e1",
                "１",
                str(head + 1),
                "9007199254740991",
                "1" * 40,
            )
        ],
        ([str(head)], str(head), head),
        ([str(head - 1)], None, head - 1),
        ([], None, 0),
        (["1"], None, 1),
    ]
