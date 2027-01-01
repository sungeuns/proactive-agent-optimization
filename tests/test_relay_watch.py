import itertools
import json
import unittest
from pathlib import Path

from tools import relay_watch as rw

QUIET = ": idle\n\n"
ROOT = Path(__file__).resolve().parents[1]


def wire(seq, at, krw=100000, sku="UTC"):
    return (
        f"id: {seq}\ndata: " + json.dumps({"sku": sku, "at": at, "krw": krw}) + "\n\n"
    )


class WatchTests(unittest.TestCase):
    def test_exercise(self):
        data = json.loads((ROOT / "examples/relay/delivery.json").read_bytes())
        out = rw.rehearse(data)
        self.assertEqual([k for k, v in out.items() if v["eligible_quote"]], ["priced"])
        self.assertEqual(
            out["priced"]["checkouts"], [[4, "signal", 105000], [5, "signal", 90000]]
        )
        self.assertEqual(out["reserve"]["checkouts"][-1], [8, "regular", 140000])
        data["totals"][5] = 105000
        self.assertFalse(any(v["eligible_quote"] for v in rw.rehearse(data).values()))
        with self.assertRaises(ValueError):
            rw.rehearse(data | {"changes": [data["changes"][0]] * 2})

    def test_wrong_or_old_signal_cannot_displace_valid(self):
        w = rw.Watch("priced", "UTC", 1, 12, 110000, 9)
        for i, expected, signal in [
            (1, "elsewhere", wire(99, 1, sku="ALT")),
            (2, "expired", wire(96, 3)),
            (3, "expired", wire(96, 1)),
            (4, "above", wire(3, 4, 110001)),
            (5, "duplicate", wire(3, 5)),
            (6, "signal", wire(4, 5, 110000)),
            (7, "signal", wire(5, 7)),
            (8, "stop", wire(6, 8)),
        ]:
            self.assertEqual(w.consider(i, signal), expected)
        self.assertEqual(w.left, 0)

    def test_deny_untrusted_shapes(self):
        ok = wire(1, 1)
        for bad in (
            None,
            "",
            "data: {}\n\n",
            ok * 2,
            ok[:-1],
            ok.replace("id: 1", "id: 01"),
            ok.replace("100000", "false"),
            ok.replace("100000", "NaN"),
            ok.replace("100000", "1.0"),
            ok.replace("100000", '2,"krw":2'),
            ok.replace('"UTC"', '"UTC","url":"file"'),
            ok.replace("UTC", "U/TC"),
            ok.replace("UTC", "A" * 513),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                rw.extract(bad)
        with self.assertRaises(ValueError):
            rw.Watch("both", "UTC", 1, 12, 110000, 9).consider(1, ok)

    def test_closed_watch_cannot_spend(self):
        w = rw.Watch("reserve", "UTC", 1, 10, 110000, 9)
        w.stop()
        self.assertEqual(w.consider(9, wire(1, 9)), "stop")
        w = rw.Watch("reserve", "UTC", 1, 10, 110000, 9)
        self.assertEqual(w.consider(10, wire(1, 10)), "stop")
        self.assertEqual(w.left, 2)

    def test_exhaustive_budget_and_reservation(self):
        for values in itertools.product((0, 100000, 150000), repeat=6):
            for mode in ("priced", "reserve"):
                w = rw.Watch(mode, "UTC", 1, 7, 110000, 4)
                seen = []
                for i, p in enumerate(values, 1):
                    action = w.consider(i, wire(i, i, p) if p else QUIET)
                    if action in ("signal", "regular"):
                        seen.append(i)
                valid = [i for i, p in enumerate(values, 1) if p == 100000]
                if mode == "reserve":
                    expected = (
                        [x for x in valid if x < 4][:1]
                        + [4]
                        + [x for x in valid if x > 4]
                    )[:2]
                else:
                    expected = valid[:2]
                self.assertEqual(seen, expected)
                self.assertEqual(w.left, 2 - len(seen))
