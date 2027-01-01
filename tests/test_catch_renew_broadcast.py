import copy
import io
import json
import unittest
import zipfile

from optional import catch_renew_broadcast as lab
from optional import catch_renew_broadcast_kit as kit

p = lab.p


class Broadcast(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = lab.read()
        cls.main = cls.fixture["main"]
        cls.cases = cls.main["cases"]

    def test_denominator(self):
        rows = lab.audit(self.fixture)
        self.assertEqual(
            [i for i, (goal, _) in enumerate(rows) if goal], [*range(12), 15, 16, 17]
        )
        self.assertEqual(
            [v[0] for v in lab.summary(rows).values()], [0, 0, 14, 14, 14, 3, 8, 14]
        )
        self.assertEqual(sum(len(c["frames"]) for c in self.cases), 67)
        self.assertTrue(
            all(v[0] in ("hit", "hold") for _, scores in rows for v in scores.values())
        )

    def test_revalidate_or_resume(self):
        for c in self.cases:
            logs = lab.recover(c)
            if c["revoked"]:
                self.assertNotIn("visit", logs)
                self.assertTrue(all(len(rows) == 1 for rows in logs.values()))
                continue
            for name in ("plain", "linked"):
                self.assertEqual(logs[name][-1][2], 304)
            for name in ("marked", "visible"):
                self.assertEqual(logs[name][-1][2], 200 if c["mask"] else 304)
            self.assertEqual(logs["journal"][0][1], "1")
            last = [v[3] for v in c["trace"] if v[0] == "journal"]
            self.assertEqual(
                last,
                [None]
                if c["policy"] == "open"
                else [None, None if c["policy"] == "clone" else "1"],
            )

    def test_late_and_revoked(self):
        for c in self.cases:
            logs = lab.recover(c)
            for at, enabled in [(c["at"], False), (c["end"] + 1, True)]:
                if enabled and c["revoked"]:
                    continue
                self.assertFalse(
                    any(p.decide(logs, c["since"], at, c["watch"], enabled).values())
                )

    def test_wrong_or_missing_rows(self):
        c = self.cases[0]
        logs = lab.recover(c)
        at = c["at"]

        def read(q):
            return p.decide(q, c["since"], at, c["watch"], True)

        for mutate in (
            lambda r: r[2].reverse(),
            lambda r: r[2].pop(),
            lambda r: r.__setitem__(1, at + 5),
            lambda r: r[2][0].__setitem__(1, True),
            lambda r: r[2][0].__setitem__(3, at + 1),
        ):
            q = copy.deepcopy(logs)
            raw = json.loads(q["proof"][-1][-1])
            mutate(raw)
            q["proof"][-1][-1] = p.html.encode(raw)
            with self.assertRaises(ValueError):
                read(q)
        q = copy.deepcopy(logs)
        q["journal"].pop()
        self.assertIsNone(read(q)["journal"])
        q = copy.deepcopy(logs)
        q["marked"][-1][2] = 304
        with self.assertRaises(ValueError):
            read(q)

    def test_repeated_version_cannot_rewrite_previous_row(self):
        c = self.cases[16]
        logs = lab.recover(c)
        msg = logs["proof"][-1]
        body = json.loads(msg[-1])
        body[2][0][1] += 1
        msg[-1] = p.html.encode(body)
        with self.assertRaises(ValueError):
            p.decide(logs, c["since"], c["at"], c["watch"], True)

    def test_independent_private_masks(self):
        c = self.cases[1]
        logs = lab.recover(c)
        for mask in [0, 65535, *[1 << i for i in range(16)]]:
            keys = [k for i, k in enumerate(lab.KEYS) if mask & c["mask"] & (1 << i)]
            got = p.decide(logs, c["since"], c["at"], mask, True)
            for mode in p.ARMS:
                self.assertEqual(
                    got[mode],
                    keys[-1] if keys and mode not in ("plain", "linked") else None,
                )

    def test_corruption(self):
        for part in ("amount", "frame", "stamp", "id", "payload", "request", "late"):
            c = copy.deepcopy(self.cases[3])
            key = "proof"
            if part == "amount":
                c["quotes"][key][-1] += 1
            if part == "frame":
                c["frames"][key][1][-1][0] = "incorrect"
            if part == "stamp":
                c["docs"]["2"][2][2][5] = 0
            if part == "id":
                next(r for r in c["trace"] if r[3] == "1")[3] = None
            if part == "payload":
                c["logs"][key][-1][-1] = "incorrect"
            if part == "request":
                c["trace"][0][-1][0][1] += 1
            if part == "late":
                c["post"][0] = c["end"] - 1
            with self.subTest(part=part), self.assertRaises(ValueError):
                lab.verify_case(self.main, c)

    def test_bundle(self):
        raw = kit.build()
        self.assertEqual(lab.sha(raw), kit.verify(raw))
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            for k in z.namelist():
                if not k.startswith("시작"):
                    self.assertEqual(z.read(k), (lab.ROOT / k).read_bytes())
        with self.assertRaises(ValueError):
            kit.verify(raw[:-1])
