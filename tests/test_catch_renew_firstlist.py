import json
import unittest
from copy import deepcopy
from random import Random

from optional import catch_renew_firstlist as s
from optional import catch_renew_firstlist_audit as audit
from tools import offerwatch_renew_firstlist_follow as client

app = s.app
RUN = "0123456789abcdef"


def stamp(end):
    return {"run": RUN, "end": end}


class Reader(unittest.TestCase):
    def test_suffix(self):
        r = Random(537)
        for n in (0, 1, 63, 64, 65, 127, 128, 129, 4095, 4096, 4097, 4160, 4161, 8900):
            history = [r.randrange(1, 500) for _ in range(n)]
            files = s.files(RUN, history)
            for start in {
                0,
                n,
                n // 2,
                max(0, n - 64),
                max(0, n - 65),
                max(0, n - 4096),
            }:
                for mode in ("head", "tail", "hybrid"):
                    watches = list(range(1, 499, 27))
                    d = app.choose(watches, stamp(start), files.__getitem__, mode)
                    missing = start // 64 < (n - 1) // 64 - 63 or (
                        mode == "tail" and n - start > 64
                    )
                    expected = (
                        watches
                        if missing
                        else sorted(set(history[start:]) & set(watches))
                    )
                    self.assertEqual(
                        (d["checkpoint"], d["check"]), (stamp(n), expected)
                    )

    def test_concurrent_append(self):
        raw = s.files(RUN, [10] * 64 + [74])
        raw[RUN + "-1.json"] = s.files(RUN, [10] * 64 + [74, 11])[RUN + "-1.json"]
        self.assertEqual(app.choose([11, 74], stamp(64), raw.get)["check"], [74])

    def test_wrong_run_reset(self):
        files = s.files(RUN, [10])
        for old in (None, {}, stamp(2), stamp(True), {"run": "bad", "end": 0}):
            self.assertEqual(app.choose([10, 11], old, files.get)["check"], [10, 11])

    def test_partial_and_wrong_fragment(self):
        data = s.files(RUN, [10] * 64 + [74])
        path = RUN + "-0.json"
        for wrong in (
            "",
            None,
            data["tail.json"],
            data[RUN + "-1.json"],
            data[path].replace(RUN, "b" * 16),
            data[path] + "\n",
        ):
            wrong_files = data | {path: wrong}
            d = app.choose([10, 11], stamp(0), wrong_files.get)
            self.assertEqual((d["kind"], d["check"]), ("repair", [10, 11]))

    def test_hybrid_overlap_disagreement(self):
        data = s.files(RUN, [10] * 64 + [74])
        data[RUN + "-0.json"] = s.files(RUN, [11] * 64)[RUN + "-0.json"]
        d = app.choose([10, 11], stamp(0), data.get, "hybrid")
        self.assertEqual(d["kind"], "repair")

    def test_bad_path_blocked(self):
        for k in ("../uploads", "a" * 17, "A" * 16, None, 2):
            seen = []

            def read(path, bad=k, log=seen):
                log.append(path)
                return json.dumps({"run": bad, "end": 1}, separators=(",", ":"))

            self.assertEqual(app.choose([10], stamp(0), read)["kind"], "offline")
            self.assertEqual(seen, ["head.json"])

    def test_strict(self):
        for raw in (
            '{"run":"0123456789abcdef","end":0,"end":1}',
            "{}",
            "a" * 2049,
            "null",
        ):
            with self.assertRaises(ValueError):
                app.decode(raw, "head")
        for fake in (True, 0, -1, 1.5, "11", 10**15):
            with self.assertRaises(ValueError):
                app.decode(s.files(RUN, [fake])["tail.json"], "tail")

    def test_demo(self):
        self.assertEqual(app.demo()["head"]["check"], [10])
        self.assertEqual(app.demo()["tail"]["check"], [10, 22])


def watch(pid):
    return {"sku": f"A{pid}", "id": pid, "cap": 110000, "enabled": True}


class Client(unittest.TestCase):
    def setUp(self):
        self.items = {}
        self.missing = set()
        self.files = s.files(RUN, [])
        self.called = []
        self.stock = True
        self.totals = [0] * 64

    def read(self, path):
        self.called.append(path)
        if path == client.BASE + "counts.txt":
            return "c1 " + "".join(f"{v:08x}" for v in self.totals) + "\n"
        if path.startswith(client.BASE):
            return self.files[path.removeprefix(client.BASE)]
        self.assertTrue(path.startswith(client.PRICE))
        ids = list(map(int, path.removeprefix(client.PRICE).split(",")))
        self.assertLessEqual(len(ids), 100)
        return json.dumps(
            [
                {
                    "id": pid,
                    "sku": f"A{pid}",
                    "is_in_stock": self.stock,
                    "is_purchasable": True,
                    "prices": {
                        "price": str(self.items.get(pid, 118000)),
                        "currency_code": "KRW",
                        "currency_minor_unit": 0,
                    },
                }
                for pid in reversed(ids)
                if pid not in self.missing
            ]
        )

    def test_off(self):
        a = client.Follower([watch(1) | {"enabled": False}], self.read, counts=True)
        self.assertEqual(a.step()["kind"], "off")
        self.assertFalse(self.called)

    def test_partial(self):
        a = client.Follower([watch(i) for i in range(1, 103)], self.read)
        self.assertEqual(a.step()["checked"], 102)
        self.files = s.files(RUN, [1, 2, 102])
        self.missing = {2}
        self.items = {1: 100000, 2: 100000, 102: 100000}
        d = a.step()
        self.assertEqual(
            (d["kind"], d["check_cart"], a.cursor), ("partial", [1, 102], stamp(0))
        )
        self.assertEqual(a.step()["check_cart"], [])
        self.missing.clear()
        self.assertEqual(a.step()["check_cart"], [2])
        self.assertEqual(a.cursor, stamp(3))

    def test_hold(self):
        a = client.Follower([watch(10)], self.read)
        a.step()
        self.files = s.files(RUN, [10])
        self.missing.add(10)
        self.assertEqual(a.step()["kind"], "hold")
        self.assertEqual(a.cursor, stamp(0))

    def test_restock(self):
        a = client.Follower([watch(10)], self.read)
        a.step()
        self.stock = False
        self.items[10] = 105000
        self.files = s.files(RUN, [10])
        self.assertFalse(a.step()["check_cart"])
        self.stock = True
        self.files = s.files(RUN, [10] * 2)
        self.assertEqual(a.step()["check_cart"], [10])
        self.assertFalse(a.step()["check_cart"])

    def test_retry(self):
        a = client.Follower([watch(10)], self.read)
        a.step()
        self.files = s.files(RUN, [10])
        self.assertFalse(a.step()["check_cart"])
        self.items[10] = 105000
        self.assertEqual(a.step()["check_cart"], [10])
        self.assertEqual(a.step()["checked"], 0)

    def test_counts(self):
        a = client.Follower([watch(10), watch(74), watch(20)], self.read, counts=True)
        a.step()
        self.items[10] = 105000
        self.totals[10] = 1
        for _ in range(11):
            self.assertEqual(a.step()["checked"], 0)
        self.assertEqual(
            a.step(), {"kind": "mismatch", "check_cart": [10], "checked": 2}
        )
        self.assertTrue(self.called[-1].endswith("=10,74"))

    def test_wrap(self):
        self.assertEqual(client.compare([2**32 - 1] * 64, [0] * 64, [1] * 64), set())
        with self.assertRaises(ValueError):
            client.tally("c1 " + "0" * 511 + "\n")

    def test_rejection(self):
        for rows in (
            [watch(1)] * 2,
            [watch(True)],
            [watch(1) | {"enabled": "false"}],
            [watch(1) | {"sku": ".."}],
            [],
        ):
            with self.assertRaises(ValueError):
                client.Follower(rows, self.read)
        for port in ("localhost", True, 80, 65536):
            with self.assertRaises(ValueError):
                client.local(port)

    def test_demo(self):
        self.assertEqual([r["check_cart"] for r in client.demo()], [[], [], [10], []])


class Audits(unittest.TestCase):
    def test_tenth(self):
        events = (
            [(0, "interest", 10, 1, 0)]
            + [(1, "up", 1, 0, 0)] * 9
            + [(1, "down", 10, 0, 0), (1, "target", 10, 3601, 4000)]
        )
        for fault in ("list", "both"):
            data = audit.model.simulate(events, fault, 13)["methods"]
            self.assertEqual(data["counts"]["shortLater"], int(fault == "list"))
            self.assertEqual(data["hour"]["shortLater"], 1)

    def test_pinned(self):
        t = deepcopy(audit.check())
        t["none"]["methods"]["hour"]["requests"] += 1
        with self.assertRaises(ValueError):
            audit.validate(t)


class Trial(unittest.TestCase):
    def test_ledger(self):
        self.assertEqual(s.check()["sales"]["arms"]["head"]["timely"], 14)

    def test_screen(self):
        r = json.loads(s.TRACE.read_bytes())["stores"][0]["trials"][0]
        for key, bad in (("shown", r["stop"]), ("text", "wrong"), ("key", "unknown")):
            v = deepcopy(r)
            v["screen"][0][key] = bad
            with self.assertRaises(ValueError):
                s.validate(v)

    def test_charge(self):
        r = json.loads(s.TRACE.read_bytes())["stores"][0]["trials"][0]
        r["visit"]["cart"]["result"]["total"] += 1
        with self.assertRaises(ValueError):
            s.validate(r)
