"""Offline interop, privacy boundaries and missing-first replay checks."""

import unittest
from io import BytesIO
from unittest.mock import patch

from optional import catch_absence as absence
from optional import catch_wire as lab
from tools import offerwatch_catch_wire as api


class WireTests(unittest.TestCase):
    def test_role_examples(self):
        for role, count in (("seller", 10), ("agent", 29)):
            raw = api.command(["cases", role])
            out = BytesIO()
            self.assertEqual(api.command([role], BytesIO(raw), out), b"")
            replies = out.getvalue()
            summary = api.command(["verify", role], BytesIO(replies))
            self.assertEqual(api.decode(summary), {"role": role, "passed": count})
            self.assertEqual(len(replies.splitlines()), count)
            for invalid in (
                replies + api.REJECT + b"\n",
                replies.split(b"\n", 1)[1],
                b"",
            ):
                with self.assertRaises(ValueError):
                    api.command(["verify", role], BytesIO(invalid))

    def test_reject_extra_private_fields_and_noncanonical_body(self):
        for role in api.ROLES:
            out = BytesIO()
            api.command([role], BytesIO(api.command(["cases", role])), out)
            original = out.getvalue()
            if role == "agent":
                bad = original.replace(
                    b'{"status":"stored"}', b'{"status":"stored","cap":100000}', 1
                )
                duplicate = original.replace(
                    b'{"status":"stored"}', b'{"status":"stored","status":"stored"}', 1
                )
                with self.assertRaises(ValueError):
                    api.command(["verify", role], BytesIO(duplicate))
            else:
                bad = original.replace(b",", b", ", 1)
            self.assertNotEqual(bad, original)
            with self.assertRaises(ValueError):
                api.command(["verify", role], BytesIO(bad))

    def test_drain_and_resume(self):
        with patch.object(api, "MAX_LINE", 5):
            self.assertEqual(
                list(api.lines(BytesIO(b"1234567890\n1\n12345\n\n2"))),
                [b"", b"1", b"12345", b"", b"2"],
            )
        for role in api.ROLES:
            for line in (
                b"[]",
                b'{"series":"SECRET","series":"SECRET"}',
                b"\xff",
                b"{",
                b"[" * 30000,
            ):
                self.assertEqual(api.answer(role, line), api.REJECT)

    def test_rejected_event_keeps_pending(self):
        first, last, peek, _, _, take, *_ = api.vectors("agent")[0]["input"]["events"]
        user = lab.WATCH | {"wait": True, "mode": "run"}
        old, _ = api.submit(None, user, first)
        state, _ = api.submit(old, user, last)
        snapshot = api.encode(state)
        for event in (
            [*last[:3], last[3] + " "],
            ["take", 3, 1],
            ["peek", 2, 2],
            ["sync", False, 1, "?"],
        ):
            with self.assertRaises(ValueError):
                api.submit(state, user, event)
            self.assertEqual(api.encode(state), snapshot)
        state, v = api.submit(state, user, peek)
        state, w = api.submit(state, user, take)
        self.assertEqual(v, w)
        self.assertEqual(v["over_at"], 2)
        self.assertEqual(api.submit(state, user, take)[1]["status"], "empty")

    def test_current_only_can_join_across_missing_price(self):
        class Local:
            @staticmethod
            def body(tables):
                return lab.client.publish("run", "Store", tables).decode()

            def agent(self, events, replies, watch):
                res = api.inspect({"watch": watch, "events": events})
                self.status = res["results"][2]["status"]

        local = Local()
        self.assertEqual(
            lab.window(local, [120, 0, 99, 99], 100), (False, False, True, None)
        )
        self.assertEqual(local.status, "empty")
        self.assertEqual(
            lab.window(local, [99, 120, 99, 99], 100), (True, True, False, 1)
        )
        self.assertEqual(local.status, "review")
        self.assertEqual(
            lab.window(local, [0, 120, 99, 99], 100), (True, False, False, 1)
        )
        self.assertEqual(local.status, "empty")

    def test_replay_counts_and_timing_guardrails(self):
        doc = lab.read()
        replay = doc["replay"]
        self.assertEqual(replay["comparisons"], {"seller": 24473, "agent": 29151})
        self.assertEqual(
            [replay["synthetic"][k]["found"] for k in ("3", "4", "5")],
            [2336, 2688, 2872],
        )
        self.assertEqual(
            sum(replay[year]["current_unsupported"] for year in ("2014", "2015")), 94
        )
        doc["timing"]["rows"][0]["shared_us"][0] = 0
        with self.assertRaises(ValueError):
            lab.check(doc)

    def test_separate_absence_analysis(self):
        result = absence.read()["results"]
        self.assertEqual(result["synthetic"], {"cases": 4854, "found": 1050})
        self.assertEqual(
            sum(result[y]["distinct_extra_entries"] for y in ("2014", "2015")), 422
        )
        self.assertEqual(sum(result[y]["found"] for y in ("2014", "2015")), 490)
