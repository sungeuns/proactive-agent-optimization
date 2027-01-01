"""Independent opportunity and budget checks, no archive required."""

import json
import unittest
from hashlib import sha256
from itertools import product

from optional import doorway_transfer as study


class DoorwayTransfer(unittest.TestCase):
    def test_time_boundaries_and_campaign_cutoff(self):
        self.assertEqual(study.routes(1799)["short"], "inline")
        self.assertEqual(study.routes(1800)["short"], "absent")
        self.assertEqual(study.routes(1800)["short_page"], "page")
        self.assertEqual(study.routes(86399)["day"], "inline")
        self.assertEqual(study.routes(86400)["day"], "absent")
        slots = [{1: 1999, 2: 0}] * 57
        sale = study.paths(slots, 28, 56, 10)
        self.assertEqual(
            [sale[i][1] for i in (27, 28, 55, 56)], [1999, 1799, 1799, 1999]
        )
        self.assertEqual(sale[28][2], 0)
        self.assertEqual(slots[28][1], 1999)

    def test_single_read_and_independent_deadlines_exhaustively(self):
        # Every three-tick history for two watches, including missing rows,
        # over-limit totals and simultaneous first opportunities.
        for values in product((None, 9, 11), repeat=6):
            books = {
                k: {
                    t: (p, p)
                    for t, p in enumerate(values[3 * k : 3 * k + 3])
                    if p is not None
                }
                for k in (0, 1)
            }
            for stop in (1, 3):
                for method in ("page", "inline", "native", "descriptor", "bootstrap"):
                    found, reads, quotes = study.read(
                        {0: 10, 1: 10}, books, stop, method
                    )
                    due = {}
                    if method != "page":
                        for k in (0, 1):
                            start = int(
                                method == "descriptor"
                                or (method == "bootstrap" and k == 1)
                            )
                            for t in range(start, stop):
                                if values[3 * k + t] == 9:
                                    due[k] = t
                                    break
                    else:
                        # Resolve the two alternating queues by explicitly
                        # constructing the page that can be read at each tick.
                        for t in range(stop):
                            k = t % 2
                            if k in due:
                                k = 1 - k
                            if k not in due and values[3 * k + t] == 9:
                                due[k] = t
                    self.assertEqual(found, due)
                    self.assertEqual(quotes, len(found))
                    self.assertEqual(
                        reads, stop if len(found) < 2 else max(found.values()) + 1
                    )

    def test_first_read_reveals_page_only_and_loss_stays_in_denominator(self):
        books = {1: {0: (90, 100)}, 2: {0: (90, 99), 1: (90, 100)}}
        b, m = study.trial(86400, {1: 100, 2: 100}, books, 0, 2)
        self.assertEqual(b["eligible"], 2)
        self.assertEqual(m["inline"]["first"], 2)
        self.assertEqual(m["short"]["no_route"], 2)
        self.assertEqual(m["short"]["reads"], 0)
        self.assertEqual(m["short_page"], m["page"])
        self.assertEqual((m["descriptor"]["first"], m["descriptor"]["later"]), (0, 1))
        self.assertEqual((m["bootstrap"]["first"], m["bootstrap"]["later"]), (1, 1))
        self.assertEqual(m["one_inline"]["quotes"], 2)
        self.assertEqual(m["one_inline"]["later"], 1)
        self.assertEqual(m["native"], m["inline"])

    def test_cart_quota_advances_on_failed_quote_and_suppresses_duplicates(self):
        caps = {1: 100, 2: 100}
        books = {
            1: {t: (95, 101) for t in range(3)},
            2: {t: (90, 99) for t in range(3)},
        }
        self.assertEqual(study.read(caps, books, 3, "one_inline"), ({2: 1}, 3, 3))
        self.assertEqual(study.read(caps, books, 3, "inline"), ({2: 0}, 3, 4))
        with self.assertRaises(ValueError):
            study.read(dict.fromkeys(range(51), 100), {}, 1, "native")

    def test_exclude_preexisting_and_post_sale_opportunities(self):
        b, m = study.trial(
            1, {1: 99, 2: 99}, {1: {0: (99, 99), 1: (99, 99)}, 2: {2: (99, 99)}}, 1, 2
        )
        self.assertEqual((b["early"], b["eligible"]), (1, 0))
        self.assertEqual(m["inline"]["first"], 0)

    def test_preserve_frozen_initial_aggregates_before_extra_quota(self):
        d = study.load()
        initial = study.PLAN.read_bytes().split("\n## 첫 집계 후".encode())[0]
        d["sources"][study.PLAN.name] = sha256(initial).hexdigest()
        for win in d["windows"].values():
            for group in win.values():
                for row in group.values():
                    methods = row["methods"]
                    for key in study.LIMITED:
                        del methods[key]
                    for block in methods.values():
                        del block["gain_first"], block["loss_first"]
        encoded = json.dumps(d, separators=(",", ":")).encode()
        self.assertEqual(
            sha256(encoded).hexdigest(),
            "ebd7646fbc869c0025717412ea0bba45ddf2a41ba856e8d2eb73270c7798cedc",
        )

    def test_exact_eligible_and_unavailable_routes(self):
        data = study.load()
        for r, eligible, dropped, gains, losses in (
            (10, 465, 464, 49, 5),
            (100, 4704, 4699, 448, 67),
        ):
            base, m = study.totals(data, r)
            self.assertEqual(base["eligible"], eligible)
            self.assertEqual(m["short"]["miss"], dropped)
            self.assertEqual(
                (m["one_inline"]["gain_first"], m["one_inline"]["loss_first"]),
                (gains, losses),
            )
            self.assertEqual(m["inline"], m["descriptor"])
            self.assertEqual(m["inline"], m["bootstrap"])
            b, now = study.totals(data, r, "immediate")
            self.assertEqual(now["descriptor"]["miss"], b["eligible"])
            self.assertEqual(now["bootstrap"], now["page"])
