"""Independent shelf oracles, deletion ambiguity and invalid publication tests."""

import itertools
import unittest
from copy import deepcopy

from optional import catch_renew_firststock_history as study

source, codec = study.source, study.codec
archive = source.data
IN = (archive.ON, 100)
OUT = (archive.OFF, 110)
UNSURE = (archive.MAYBE, 150)


def stock(v):
    if v is None or v[0] != archive.ON or not v[1]:
        return None
    return v[1]


class Inventory(unittest.TestCase):
    def test_qualification(self):
        candidates = (
            IN,
            (archive.ON, 103),
            (archive.ON, 99),
            (archive.ON, 0),
            OUT,
            (archive.OFF, 0),
            UNSURE,
            None,
        )
        histories = {}
        for i, mid in enumerate(itertools.product(candidates, repeat=3)):
            histories[i] = [IN, *mid, IN]
        tables = [
            {k: values[i] for k, values in histories.items() if values[i] is not None}
            for i in range(5)
        ]
        trial = codec.Trial()
        for tab in tables:
            trial.add(tab)
        a = source.analyze(tables, [2, 3, 5, 8, 12])["gaps"]
        b = trial.result()["gaps"]
        for gap in (2, 4):
            total, blind, loss = [0] * 4, [0] * 4, [0] * 4
            fake = unverified = 0
            for h in histories.values():
                for i in range(len(h) - gap):
                    first, now = stock(h[i]), stock(h[i + gap])
                    if not first or not now or now > first:
                        continue
                    inside = h[i + 1 : i + gap]
                    high = any(stock(x) and stock(x) > first for x in inside)
                    off = any(x and x[0] == archive.OFF for x in inside)
                    missing = any(stock(x) is None for x in inside)
                    last = inside[-1]
                    total[int(high) + 2 * int(off)] += 1
                    blind[int(high) + 2 * int(missing)] += 1
                    loss[
                        int(bool(stock(last) and stock(last) > first))
                        + 2 * int(bool(last and last[0] == archive.OFF))
                    ] += 1
                    fake += not high and any(
                        x and x[0] == archive.OFF and x[1] > first for x in inside
                    )
                    unverified += missing and not off
            row = a[str(gap)]
            self.assertEqual(row["observed"], total)
            self.assertEqual(row["latestOnly"], loss)
            self.assertEqual(sum(row["detail"]["soldHigh"]), fake)
            self.assertEqual(sum(row["detail"]["assumedReturn"]), unverified)
            self.assertEqual(
                b[str(gap)], {"explicit": total, "marked": total, "assume": blind}
            )
        self.assertEqual(a["4"]["spans"], {"10": 512})
        self.assertEqual(
            a["4"]["complete"],
            [2**3, 3**3 - 2**3, 4**3 - 2**3, 5**3 - 4**3 - 3**3 + 2**3],
        )

    def test_page_boundaries(self):
        first = {k: IN for k in range(100)}
        for x, at in ((OUT, 1), (UNSURE, 2), (None, 2)):
            last = first.copy()
            if x is not None:
                last[55] = x
            else:
                last.pop(55)
            r = source.analyze([first, last], [1, 2])
            for width in (1, 10, 100, 1000):
                observed = r["sizes"][str(width)]["ready"]
                self.assertEqual(observed[at], min(width, 100) - 1)
                self.assertEqual(observed[0], 200 - min(width, 100))
                self.assertEqual(sum(observed), 199)

    def test_join(self):
        trial = codec.Trial()
        for v in (OUT, IN, OUT, UNSURE, IN, IN, UNSURE, IN):
            trial.add({7: v})
        self.assertEqual(
            trial.flags, [set(), set(), set(), set(), {1}, set(), set(), set()]
        )
        self.assertEqual(trial.readers["list"].items, {1: 100})
        self.assertEqual(trial.readers["updates"].items, {1: 100})
        r = trial.result()["sizes"]
        self.assertEqual(r["marked"]["bytes"], r["updates"]["bytes"] + 2)

    def test_stream_boundaries(self):
        receiver = codec.Reader("marked")
        receiver.read(b"[1,2,[[1,100],[2,101]]]")
        for raw in (
            b"[1,2,[]]",
            b"[3,2,[]]",
            b"[2,1,[]]",
            b"[2,2,[[1,101],[1,102]]]",
            b"[2,2,[[1,101],[2,true]]]",
            b"[2,2,[[1,100]]]",
            b"[2,2,[[1,0]]]",
            b"[2,2,[[1,103,1]]]",
            b"[2,3,[[3,100,1]]]",
            b"[2,2,[[2,111],[1,99]]]",
            b"[2,2,[[2,false]]]",
            b"[2,2,[[1,null,1]]]",
            b"[2,2,[[3,111]]]",
            b"[2,2,[[1,99.0]]]",
        ):
            with self.assertRaises(ValueError):
                receiver.read(raw)
            self.assertEqual(receiver.items, {1: 100, 2: 101})
            self.assertEqual(receiver.step, 1)
        receiver.read(b"[2,2,[[1,null]]]")
        with self.assertRaises(ValueError):
            receiver.read(b"[3,2,[[1,100,true]]]")
        self.assertEqual(receiver.read(b"[3,2,[[1,100,1]]]"), ({1}, 1))
        for mode in ("updates", "explicit", "list"):
            with self.assertRaises(ValueError):
                codec.Reader(mode).read(b"[1,1,[[1,100,1]]]")

    def test_verified(self):
        r = study.check()
        self.assertEqual((r["sourceRows"], r["pairsCompared"]), (4710986, 6772111))
        a = r["groups"]["colesDaily-0"]["gaps"]["8"]
        self.assertEqual(
            a["wholePageUpperBound"], {"1": 28248, "10": 10828, "100": 0, "1000": 0}
        )
        self.assertEqual(a["assumedReturnUnsupported"], 88794)
        self.assertEqual(a["offPriceFalseDiscount"], 6)

    def test_reject_tamper(self):
        raw, other = study.frozen()
        for path in (
            ("gaps", "8", "observed", 1),
            ("sizes", "10", "ready", 2),
            ("counts", "unknown"),
            ("gaps", "4", "pages", "100", "out", 1),
        ):
            altered = deepcopy(raw)
            field = altered["markets"]["colesDaily"]["stores"]["0"]
            for k in path[:-1]:
                field = field[k]
            field[path[-1]] += 1
            with self.assertRaises(ValueError):
                study.summarize(altered, other)
        other["markets"]["colesDaily"]["0"]["sizes"]["marked"]["bytes"] -= 2
        with self.assertRaises(ValueError):
            study.summarize(raw, other)
