"""Check real Store API results, retained rows, boundary cases and client decisions."""

import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import catch_renew_firstwindow_seller as study
from tools import offerwatch_renew_firstwindow as client


def quote(response):
    price, _, fee, total, errors = response[5][0]
    return {
        "shop": "trial",
        "sku": "INBOX-0",
        "quantity": 1,
        "price": price,
        "fee": fee,
        "total": total,
        "currency": "KRW",
        "stock": True,
        "errors": errors,
        "checked_ms": response[2] * 1000,
        "extensions": {client.EXT: response[-1]},
    }


class Seller(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = study.raw()
        cls.result = study.check()

    def test_retained_and_checked(self):
        self.assertEqual(self.result["checkedCursors"], 2578)
        measured = self.result["panels"]
        self.assertEqual(
            [(p["confirmed"], p["stored"]) for p in measured.values()],
            [(258, 258), (515, 1), (772, 1), (1029, 6)],
        )
        for p in measured.values():
            self.assertEqual(p["sqlQueries"], p["checkedCursors"])

    def test_headers_and_isolation(self):
        self.assertEqual(
            self.result["headers"], {"cartGET": 27, "suppressed": 19, "noHeader": 2}
        )
        lab = self.data["lab"]
        replies = [r[2] for r in lab["headers"]]
        self.assertEqual(replies[0]["after"], 0)
        self.assertEqual(replies[0]["peak"], [])
        self.assertEqual(replies[1]["peak"], [2, 106000])
        self.assertEqual(replies[2]["peak"], [3, 105990])
        self.assertEqual(replies[-4]["peak"], [])
        self.assertEqual(replies[-3]["peak"], [258, 103440])
        self.assertEqual(replies[:2], replies[-2:])
        for k in (
            "different",
            "coupon",
            "other_return",
            "coupon_return",
            "unpublished",
            "edited_cart",
            "profile_cart",
        ):
            self.assertEqual(lab[k][-1], [])

    def test_mixed_and_ties(self):
        p = self.data["lab"]["panels"]
        self.assertEqual(p["flat"]["peaks"][1], [772, 108000])
        self.assertEqual(p["mixed"]["peaks"][771], [772, 108000])
        self.assertLess(p["mixed"]["peaks"][772][1], 108000)
        self.assertGreater(p["mixed"]["peaks"][772][0], 772)

    def test_stale_shipping_and_expired_quote(self):
        edge = self.data["edge"]
        watch = {
            "shop": "trial",
            "sku": "INBOX-0",
            "limit": 100000,
            "enabled": True,
            "until": edge["seed"]["end"],
        }
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "watch.db"
            q = quote(edge["prime"])
            client.transact(
                db, "register", {"cart": q, "watch": watch}, q["checked_ms"]
            )
            for idx, (change, action) in enumerate(
                (("up", "observe"), ("down", "candidate")), start=1
            ):
                stale = quote(edge[change]["old"])
                with self.assertRaises(ValueError):
                    client.transact(db, "resume", {"cart": stale}, stale["checked_ms"])
                q = quote(edge[change]["renewed"])
                hint = client.transact(db, "next", {}, q["checked_ms"])
                self.assertEqual(hint["headers"], {client.HEADER: str(idx)})
                result = client.transact(db, "resume", {"cart": q}, q["checked_ms"])
                self.assertEqual(result["action"], action)
            prior = edge["up"]["edit"][2]
            late = quote(edge["late"])
            self.assertTrue(client.eligible(prior, edge["late"][-1], watch["limit"]))
            self.assertGreaterEqual(late["checked_ms"], edge["short"][0] * 1000)
            with self.assertRaises(ValueError):
                client.review(watch, prior, late, late["checked_ms"])

    def test_cache_observations(self):
        edge = self.data["edge"]
        self.assertEqual([r["seq"] for r in self.result["edge"]["shipping"]], [2, 3])
        for change in ("up", "down"):
            s = deepcopy(edge)
            s[change]["old"][-1] = s[change]["new"][-1]
            with self.assertRaises(ValueError):
                study.edge(s)
        s = deepcopy(edge)
        s["late"][1] -= 1
        with self.assertRaises(ValueError):
            study.edge(s)

    def test_all_positive_cursors_with_client(self):
        # These four end-of-panel cart GETs used cursor 1. For all other
        # cursors we replay the measured SQL answers through the same client.
        lab = self.data["lab"]
        rows = [lab["one"][1][0]]
        cursors = comparisons = 0
        for name in study.FEES:
            panel = lab["panels"][name]
            rows.extend(panel["rows"])
            current = study.total(rows[-1])
            highest = current
            for prior in reversed(rows):
                cursors += 1
                pos = prior[0]
                highest = max(highest, study.total(prior))
                answer = panel["return"][-1] | {
                    "after": pos,
                    "peak": panel["peaks"][pos],
                }
                for limit in {current - 1, current, highest - 1, highest}:
                    comparisons += 1
                    self.assertEqual(
                        client.eligible(prior, answer, limit),
                        current <= limit < highest,
                        (name, pos, limit),
                    )
        self.assertEqual((cursors, comparisons), (2574, 7718))

    def test_tampering(self):
        with self.assertRaises(ValueError):
            study.summarize(self.data | {"sources": {}})

        def fails(change):
            s = deepcopy(self.data["lab"])
            change(s)
            with self.assertRaises(ValueError):
                study.verify(s)

        fails(lambda s: s["headers"][1][2].update(after=True))
        fails(lambda s: s["headers"][0].__setitem__(3, "public"))
        fails(lambda s: s["coupon_return"][-1].append("leaked"))
        fails(lambda s: s["headers"][5].__setitem__(2, s["headers"][1][2]))
        fails(lambda s: s["panels"]["descending"]["stored"].pop())
        fails(lambda s: s["panels"]["flat"]["peaks"][1].__setitem__(0, 771))
        fails(lambda s: s["panels"]["mixed"]["rows"][0].__setitem__(3, 999))
