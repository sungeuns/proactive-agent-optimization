"""The latest price can outlive a sale. Verify renewal, impact and negative controls."""

import json
from unittest import TestCase

from optional import catch_renew_rejoin as lab
from optional import catch_renew_rejoin_live as live


class Rejoin(TestCase):
    def test_no_change_means_no_repetition(self):
        for kind in ("latest", "history", "dated", "seller", "tail", "slow"):
            self.assertEqual(live.selections(kind, 1, 1), [])
        self.assertEqual(live.selections("history", 1, 4), [2, 3, 4])
        self.assertEqual(live.selections("dated", 1, 4), [4])
        self.assertEqual(live.selections("tail", 1, 4), [])

    def test_remaining_offer_boundary_and_slow_clock(self):
        local = {10: ("CL-01", 100000)}
        page = {
            "v": 1,
            "at": 145,
            "items": [[10, "CL-01", 120000, 95000, 5000, True, 95000, 144, 148]],
            "next": None,
            "more": False,
        }
        event = live.frame("dated", 2, page)
        self.assertTrue(live.matches("dated", event, 2, local, 147999))
        self.assertFalse(live.matches("dated", event, 2, local, 148000))
        self.assertTrue(live.matches("slow", event, 2, local, 149999))
        self.assertFalse(live.matches("slow", event, 2, local, 150000))
        self.assertFalse(live.matches("dated", event, 2, {}, 147999))
        self.assertNotEqual(
            live.frame("seller", 2, page, 147999), live.frame("seller", 2, page, 148000)
        )
        self.assertEqual(live.frame("seller", 2, page, 148000), b"id: 2\ndata: []\n\n")

    def test_reject_invalid_expiry_and_sequence(self):
        for wire in (
            b"id: 7\ndata: []\n\n",
            b'id: 1\ndata: [[10,"CL-01",100000,true]]\n\n',
            b'id: 1\ndata: [[10,"CL-01",100000]]\n\n',
            b"id: 1\ndata: []\n",
            b"id: 1\ndata: {}\n\n",
        ):
            with self.assertRaises(ValueError):
                live.matches("dated", wire, 1, {10: ("CL-01", 100000)}, 10)

    def test_results_include_both_stores(self):
        result = lab.digest()
        self.assertEqual(result, json.loads(lab.OUT.read_bytes()))
        self.assertEqual(
            [result["pooled"][k]["shown"] for k in live.KINDS], [7, 10, 6, 8, 12]
        )
        self.assertEqual(sum(v["shown"] for v in result["controls"].values()), 0)
        self.assertEqual({v["resume_gets"] for v in result["pooled"].values()}, {24})

    def test_filter_at_the_source_avoids_stale_signals(self):
        rows = lab.audit("compare", lab.raw("compare"))
        totals = lab.summary(rows)
        self.assertEqual([totals[k]["shown"] for k in live.COMPARISON], [5, 2, 6, 6, 2])
        self.assertLess(
            totals["seller"]["signal_bytes"], totals["dated"]["signal_bytes"]
        )
        for r in rows:
            if r["case"] == "expired":
                self.assertEqual(
                    [
                        r["results"][k]["trigger"]
                        for k in ("latest", "dated", "seller", "slow")
                    ],
                    [2, 3, 3, 2],
                )

    def test_restarted_process_restores_progress(self):
        for mutate in (
            lambda row: row["initial"]["dated"].update(saved=0),
            lambda row: row["logs"]["history"].update(cursor=0),
            lambda row: row["logs"]["latest"].update(
                pid=row["initial"]["latest"]["pid"]
            ),
            lambda row: row["logs"]["dated"].update(saved=1),
            lambda row: row["logs"]["tail"].update(boot=row["stopped"]),
            lambda row: row["connections"].pop(),
        ):
            data = lab.raw("first")
            mutate(data["rows"][0])
            with self.assertRaises(ValueError):
                lab.audit("first", data)

    def test_expired_first_event_must_not_trigger(self):
        data = lab.raw("first")
        row = data["rows"][0]
        self.assertEqual(
            [row["logs"][k]["trigger"] for k in ("history", "latest", "dated")],
            [2, 2, 3],
        )
        row["logs"]["dated"]["trigger"] = 2
        with self.assertRaises(ValueError):
            lab.audit("first", data)

    def test_trace_integrity(self):
        for mutate in (
            lambda row: row["logs"]["dated"]["events"].pop(),
            lambda row: row["logs"]["dated"]["events"][0].__setitem__(2, True),
            lambda row: row["logs"]["dated"]["notice"].__setitem__(3, 100001),
            lambda row: row["saves"][1][1]["items"][0].__setitem__(8, row["base"] + 1),
            lambda row: row["frames"][-1].__setitem__(5, "exact"),
            lambda row: row["logs"]["tail"]["reads"].append(
                row["logs"]["tail"]["reads"][0]
            ),
        ):
            data = lab.raw("first")
            mutate(data["rows"][0])
            with self.assertRaises(ValueError):
                lab.audit("first", data)

    def test_queued_does_not_establish_display(self):
        data = lab.raw("first")
        for frame in data["rows"][0]["frames"]:
            frame[5] = "unknown"
        self.assertFalse(lab.audit("first", data)[0]["results"]["dated"]["shown"])

    def test_no_leak_or_withdrawn_interest(self):
        data = lab.raw("controls")
        data["audit"][0][3].append("cookie")
        with self.assertRaises(ValueError):
            lab.audit("controls", data)
        data = lab.raw("controls")
        row = next(r for r in data["rows"] if r["case"] == "withdraw")
        row["logs"]["dated"]["pending"] = 1
        with self.assertRaises(ValueError):
            lab.audit("controls", data)
