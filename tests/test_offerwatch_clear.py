"""Same-store Bulletin updates compared with previously displayed delivered prices."""

import json
import subprocess
import sys
import unittest
from collections import Counter
from copy import deepcopy
from itertools import pairwise
from pathlib import Path

from docs.downloads import offerwatch_clear as clear
from optional import catch_renew_margin as margin
from optional import catch_renew_rejoin as rejoin
from optional import catch_renew_sift as sift
from tools import offerwatch_renew_bulletin as bulletin


def row(pid=10, sku="CL-01", live=95000, fee=5000, stock=True, start=100, end=110):
    return [pid, sku, 120000, live, fee, stock, live, start, end]


def page(*rows, at=101):
    return {"v": 1, "at": at, "next": None, "items": list(rows), "more": False}


class ClearTests(unittest.TestCase):
    def setUp(self):
        self.active = page(row(), at=100)
        self.now = 101250

    def test_preserve_but_never_extend(self):
        for variant in (row(), row(end=115), row(live=94000, fee=6000)):
            later = page(variant)
            self.assertEqual(clear.compact(self.active, later), [])
            self.assertEqual(
                clear.check(self.active, later, self.now),
                {"decision": "keep", "until_ms": 110000},
            )
        self.assertEqual(
            clear.classify(self.active, page(row(end=115)), 110000), "close"
        )

    def test_exclusive_deadline_and_same_second_update(self):
        shorter = page(row(end=105), at=100)
        self.assertEqual(clear.compact(self.active, shorter), [[10, 105]])
        self.assertEqual(
            clear.check(self.active, shorter, 104999),
            {"decision": "shorten", "until_ms": 105000},
        )
        self.assertEqual(
            clear.check(self.active, shorter, 105000), {"decision": "close"}
        )

    def test_adjacent_cuts_never_reopen_or_extend_visible_alert(self):
        """A later cut to 107 must not move the displayed 105 back out."""
        pages = [
            self.active,
            page(row(end=105), at=101),
            page(row(end=115), at=102),
            page(row(end=107), at=103),
            page(at=104),
            page(row(end=110), at=104),
        ]
        deadline = 110
        observed = []
        received = []
        for earlier, later in pairwise(pages):
            cuts = dict(clear.compact(earlier, later))
            received.append(cuts.get(10))
            deadline = min(deadline, cuts.get(10, deadline))
            observed.append(deadline)
        self.assertEqual(received, [105, None, 107, 0, None])
        self.assertEqual(observed, [105, 105, 105, 0, 0])

    def test_a_price_drop_also_invalidates_an_exact_quote(self):
        for variant in (
            row(live=94999),
            row(live=95001),
            row(fee=5001),
            row(pid=11),
            row(sku="cl-01"),
            row(stock=False),
            row(start=101),
        ):
            with self.subTest(variant=variant):
                later = page(variant)
                self.assertEqual(clear.compact(self.active, later), [[10, 0]])
                self.assertEqual(clear.classify(self.active, later, self.now), "close")
        self.assertEqual(clear.compact(self.active, page()), [[10, 0]])
        self.assertEqual(clear.compact(page(), self.active | {"at": 101}), [])
        self.assertEqual(
            clear.classify(page(row(stock=False)), page(row()), self.now), "close"
        )

    def test_all_earlier_rows_in_id_order_new_products_ignored(self):
        earlier = page(row(), row(12, "A"), row(13, "B"), row(14, "C"))
        later = page(
            row(11, "new"), row(12, "A", end=107), row(13, "B"), row(14, "C", fee=5100)
        )
        original = deepcopy((earlier, later))
        self.assertEqual(clear.compact(earlier, later), [[10, 0], [12, 107], [14, 0]])
        self.assertEqual((earlier, later), original)
        self.assertEqual(clear.classify(earlier, later, self.now), "close")
        self.assertEqual(clear.classify(page(row(13, "B")), later, self.now), "keep")

    def test_lapsed_and_out_of_order_pages(self):
        self.assertEqual(
            clear.compact(self.active, page(row(start=110, end=115), at=110)), [[10, 0]]
        )
        reverse = page(row(start=98), at=99)
        with self.assertRaises(ValueError):
            clear.compact(self.active, reverse)
        self.assertEqual(clear.classify(self.active, reverse, self.now), "close")
        for now in (100999, True, None, -1, 101001.0, "102000", 110000):
            self.assertEqual(clear.classify(self.active, page(row()), now), "close")

    def test_incomplete_or_ambiguous_inputs_are_not_empty_deltas(self):
        invalid = [
            [],
            None,
            {},
            page(row()) | {"more": True},
            page(row()) | {"more": 0},
            page(row()) | {"next": 101},
            page(row()) | {"at": False},
            page(row()) | {"v": True},
            page(row()) | {"extra": 0},
            page() | {"items": None},
            page(row(), row()),
            page(row(), row(11, "cl-01")),
            page(row(20, "Z"), row()),
            page(row(), row(11, "invalid SKU")),
            page(row()[:8]),
            page(row() + [1]),
            page(tuple(row())),
            page(None),
            page(row(live=120000)),
            page(row(start=102)),
            page(row(end=101)),
            page(row(fee=-1)),
            page(row(fee=10**12 - 1)),
            page(row()[:6] + [94999, 100, 110]),
            page(*(row(n, str(n)) for n in range(1, 1002))),
        ]
        for i in range(9):
            invalid.append(page(row()[:i] + [None] + row()[i + 1 :]))
            if i != 5:
                invalid.append(page(row()[:i] + [True] + row()[i + 1 :]))
            else:
                invalid.append(page(row(stock=1)))
        for i, bad in enumerate(invalid):
            with self.subTest(index=i):
                for a, b in ((bad, page(row())), (self.active, bad)):
                    self.assertEqual(clear.classify(a, b, self.now), "close")
                    with self.assertRaises(ValueError):
                        clear.compact(a, b)

    def test_current_woo_captures(self):
        """Match canonical Bulletin rows and their observed price transitions."""
        counts = Counter()
        for study, names in (
            (sift, ("first", "again", "silent")),
            (rejoin, ("first", "repeat", "controls", "compare")),
            (margin, ("first", "repeat", "controls", "ready")),
        ):
            for name in names:
                for trial in study.raw(name)["rows"]:
                    pages = [data for _, data in trial["saves"]]
                    parsed = [
                        bulletin.parse(json.dumps(p).encode(), bulletin.BULLETIN)
                        for p in pages
                    ]
                    counts["snapshots"] += len(parsed)
                    for (a, b), (original, updated) in zip(
                        pairwise(pages), pairwise(parsed), strict=True
                    ):
                        counts["steps"] += 1
                        expected = []
                        for product, entry in zip(
                            original.items.values(), a["items"], strict=True
                        ):
                            second = updated.items.get(product.id)
                            if not (
                                product.stock
                                and second
                                and second.stock
                                and product.sku == second.sku
                                and product.total == second.total
                                and product.start == second.start
                                and product.end > updated.at
                            ):
                                result = "close"
                                expected.append([product.id, 0])
                            elif second.end < product.end:
                                result = "shorten"
                                expected.append([product.id, second.end])
                            else:
                                result = "keep"
                            self.assertEqual(
                                clear.classify(
                                    a | {"items": [entry]}, b, updated.at * 1000
                                ),
                                result,
                            )
                            if product.stock and product.end > updated.at:
                                counts[result] += 1
                        self.assertEqual(clear.compact(a, b), expected)
                        counts["changes"] += len(expected)
        self.assertEqual(
            dict(counts),
            {"snapshots": 170, "steps": 104, "changes": 41, "keep": 12, "close": 14},
        )

    def test_cli_is_standalone_and_does_not_echo_input(self):
        def output(raw, *args):
            proc = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-S",
                    str(Path(clear.__file__).resolve()),
                    *args,
                ],
                input=raw,
                capture_output=True,
                check=True,
                timeout=5,
            )
            self.assertEqual(proc.stderr, b"")
            return json.loads(proc.stdout)

        self.assertEqual(output(b"", "--demo")["one_won_more"], {"decision": "close"})
        request = {
            "active": self.active,
            "later": page(row(end=104)),
            "now_ms": self.now,
        }
        raw = json.dumps(request).encode()
        self.assertEqual(output(raw), {"decision": "shorten", "until_ms": 104000})
        for invalid in (
            raw.replace(b'"now_ms": ', b'"now_ms": 0,"now_ms": '),
            raw.replace(b'"v": 1', b'"v": 2, "v": 1'),
            raw + b" " * clear.MAX_INPUT,
            raw + b"{}",
            b"\xff",
            b"[]",
        ):
            self.assertEqual(output(invalid), {"decision": "close"})
