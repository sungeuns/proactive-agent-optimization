"""Independent replay of the recorded issuer, cart, checkpoints and Chromium frames."""

import hashlib
import json
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
METHODS = ["price", "change", "bit", "gap", "item", "stamp", "json", "full"]
MARKET = ["shop", "day", "KRW", "special"]
COLUMNS = {
    "P": "Item Price",
    "B": "Item Price Dirty",
    "I": "Item Price LastChange Dirty",
    "S": "Item Price LastFeeChange",
    "F": "Item Price Shipping",
}
STYLES = dict(zip(METHODS, "PPBBISSF", strict=True))
BUDGET = 10000


def digest(plan):
    return hashlib.sha256((ROOT / "research" / plan).read_bytes()).hexdigest()


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate key in recorded trial")
    return dict(pairs)


def planned_items(swapped, turn):
    roles = (
        ["paid", "free", "quiet", "flash", "price", "restock", "gain", "loss"]
        if swapped
        else ["gain", "loss", "flash", "quiet", "restock", "price", "paid", "free"]
    )
    free = [{"loss", "free"}, {"gain", "flash", "free"}, {"gain", "restock", "free"}][
        turn
    ]
    rows = []
    for i, role in enumerate(roles, 34):
        price = 9700
        if turn == 2:
            if role in ("gain", "loss", "restock", "paid", "free"):
                price += 1
            elif role == "price":
                price -= 1
        absent = turn == 1 and role == "restock"
        rows.append(
            [
                f"X{i}",
                None if absent else str(price),
                None if absent else "11000",
                role in free,
            ]
        )
    return rows


def series(case, sku):
    values = []
    for _, _, sample in case["samples"]:
        _, raw, _, member = next(row for row in sample["items"] if row[0] == sku)
        if raw is None:
            values.append((None, None))
            continue
        unit = int(raw)
        standard, discount, minimum = sample["zones"]["63122"]
        fee = 0 if unit >= minimum else discount if member else standard
        values.append((unit, fee))
    return values


def document(case, rev, method):
    """Derive both revision fields by scanning the seller's own observations."""
    kind = STYLES[method]
    at, _, sample = case["samples"][rev - 1]
    rows = []
    for sku, *_ in sample["items"]:
        history = series(case, sku)[:rev]
        unit, fee = history[-1]
        change = max(
            i + 1 for i, x in enumerate(history) if not i or x != history[i - 1]
        )
        charge = max(
            i + 1 for i, (_, f) in enumerate(history) if not i or f != history[i - 1][1]
        )
        dirty = int(charge == rev)
        tail = {"P": [], "B": [dirty], "I": [change, dirty], "S": [charge], "F": [fee]}[
            kind
        ]
        rows.append([sku, unit, *tail])
    end = case["until"]
    if method == "json":
        return json.dumps(
            ["stamp-1", kind, MARKET, rev, at, end, rows], separators=(",", ":")
        )
    header = f"stamp-1 {kind} shop day KRW special {rev} {at} {end}"
    lines = [" ".join("-" if v is None else str(v) for v in row) for row in rows]
    return "<pre>" + "<br>".join([header, COLUMNS[kind], *lines]) + "</pre>"


def should_query(method, rev, history):
    unit, fee = history[rev - 1]
    if unit is None or unit > BUDGET:
        return False
    if method == "full":
        return unit + fee <= BUDGET
    if rev == 1 or method in ("price", "gap"):
        return True
    previous, cached = history[0]
    if method == "change":
        return previous != unit
    dirty = {
        "bit": history[1][1] != fee,
        "item": len(set(history)) > 1,
        "stamp": len({q[1] for q in history}) > 1,
        "json": len({q[1] for q in history}) > 1,
    }
    return dirty[method] or unit + cached <= BUDGET


class StampScreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(
            (ROOT / "results/measured/stamp-screen.json").read_bytes(),
            object_pairs_hook=unique,
        )
        cls.stores = cls.data["stores"]
        cls.cases = [c for s in cls.stores for c in s["cases"]]

    def ordered(self, *times):
        self.assertTrue(all(type(t) is int for t in times))
        self.assertEqual(list(times), sorted(times))

    def test_plans_two_fresh_orders_of_observation_and_holdback(self):
        self.assertEqual(self.data["plan"], digest("stamp-screen-plan.ko.md"))
        self.assertEqual(self.data["main"], digest("stamp-plan.ko.md"))
        self.assertEqual([s["swapped"] for s in self.stores], [False, True])
        previous = 0
        for s in self.stores:
            self.assertEqual(s["orders"], 0)
            self.assertTrue(s["versions"]["woocommerce"])
            self.assertTrue(s["browser"])
            expected_roles = ["paid", "gain"] if s["swapped"] else ["gain", "paid"]
            self.assertEqual([c["role"] for c in s["cases"]], expected_roles)
            for c, item in zip(s["cases"], ["X34", "X40"], strict=True):
                self.assertEqual(c["item"], item)
                self.assertEqual(
                    c["methods"], METHODS[::-1] if s["swapped"] else METHODS
                )
                self.assertEqual(c["until"] - c["start"], 2500)
                (a, b, _), (d, e, _), (f, g, _) = c["samples"]
                m, n, o = [m["built"] for m in c["messages"]]
                first, recovery, replay = (
                    c[k] for k in ("first", "recovered", "replay")
                )
                for stage in (first, recovery, replay):
                    self.assertEqual(len(stage["devices"]), 8)
                    for v in stage["devices"]:
                        self.ordered(
                            stage["start"], v["started"], v["finished"], c["until"] - 1
                        )

                def last(stage):
                    return max(v["finished"] for v in stage["devices"])

                self.ordered(
                    previous,
                    a,
                    b,
                    c["until"] - 10000,
                    m,
                    first["start"],
                    last(first),
                    d,
                    e,
                    f,
                    g,
                    n,
                    o,
                    c["start"] - 101,
                    c["start"],
                    recovery["start"],
                    last(recovery),
                    replay["start"],
                    last(replay),
                    c["until"],
                )
                self.assertLess(c["until"] - a, 30000)
                previous = c["start"] + max(x["last"] for x in c["screens"])

    def test_three_publications_all_eight_rows_and_fields(self):
        for s in self.stores:
            for c in s["cases"]:
                for i, (_, _, raw) in enumerate(c["samples"]):
                    self.assertEqual(raw["items"], planned_items(s["swapped"], i))
                    self.assertEqual(
                        raw["zones"],
                        {"63122": [301, 0, 20000], "default": [301, 301, 20000]},
                    )
                    expected = {name: document(c, i + 1, name) for name in METHODS}
                    self.assertEqual(c["messages"][i]["docs"], expected)

    def test_carts_spending_before_each_query_and_stopping_on_replay(self):
        total = 0
        for c in self.cases:
            item, end = c["item"], c["until"]
            history = series(c, item)
            self.assertEqual(len(c["carts"]), 2)
            for batch, rev in enumerate((1, 3)):
                wanted = {m for m in METHODS if should_query(m, rev, history)}
                self.assertEqual(set(c["carts"][batch]), wanted)
            for i, m in enumerate(c["methods"]):
                spent = 0
                done = False
                for j, (stage, rev) in enumerate([("first", 1), ("recovered", 3)]):
                    self.assertFalse(done)
                    v = c[stage]["devices"][i]
                    ask = should_query(m, rev, history)
                    spent += int(ask)
                    self.assertLessEqual(spent, 2)
                    saves = v["writes"]
                    self.assertEqual(len(saves), 1 + int(ask))
                    self.ordered(v["started"], saves[0]["at"], v["finished"])
                    self.assertEqual(
                        saves[0],
                        {
                            "at": saves[0]["at"],
                            "spent": spent,
                            "rev": rev,
                            "done": False,
                        },
                    )
                    if not ask:
                        self.assertEqual((v["outcome"], v["events"]), ("held", []))
                        continue
                    total += 1
                    start, stop, row = c["carts"][j][m]
                    p, fee = history[rev - 1]
                    self.assertEqual(row, [item, p, p + fee, fee])
                    done = row[2] <= BUDGET
                    self.assertEqual(v["outcome"], "reported" if done else "over")
                    self.assertEqual(
                        [e["type"] for e in v["events"]],
                        ["quote", "report"] if done else ["quote"],
                    )
                    q = v["events"][0]
                    self.assertEqual(
                        q["payload"],
                        {"item": item, "market": MARKET, "rev": rev, "before": end},
                    )
                    self.assertEqual(q["cart"], {"at": stop, "row": row})
                    self.assertGreater(end - q["at"], 80)
                    saved = saves[1]["at"]
                    self.ordered(
                        saves[0]["at"],
                        q["at"],
                        q["received"],
                        start,
                        stop,
                        q["returned"],
                        saved,
                        v["finished"],
                    )
                    self.assertEqual(
                        saves[1],
                        {"at": saved, "rev": rev, "spent": spent, "done": done},
                    )
                    if done:
                        report = v["events"][1]
                        self.assertEqual(
                            report["payload"],
                            {
                                "localId": "one",
                                "item": item,
                                "rev": rev,
                                "unit": p,
                                "total": row[2],
                                "shipping": fee,
                                "before": end,
                            },
                        )
                        self.ordered(
                            saved,
                            report["at"],
                            report["received"],
                            report["returned"],
                            v["finished"],
                        )
                again = c["replay"]["devices"][i]
                self.assertEqual(
                    again["outcome"], "closed" if done or spent == 2 else "duplicate"
                )
                self.assertEqual((again["events"], again["writes"]), ([], []))
        self.assertEqual(total, 50)

    def test_screen_writes_visible_intervals_deadline_and_eligible_misses(self):
        missed = Counter()
        scores = Counter()
        eligible = 0
        for c in self.cases:
            devices = c["recovered"]["devices"]
            fit = sum(series(c, c["item"])[2]) <= BUDGET
            for m, v, x in zip(c["methods"], devices, c["screens"], strict=True):
                eligible += int(fit)
                self.assertEqual((x["late"], x["remaining"]), (0, 0))
                self.ordered(0, x["first"], x["maxGap"], 200)
                self.ordered(2440, x["cleared"], 2499, 2620, x["last"])
                self.assertGreaterEqual(x["frames"] * x["maxGap"], x["last"])
                if v["outcome"] != "reported":
                    self.assertEqual((x["writes"], x["runs"]), ([], []))
                    if fit:
                        missed[m] += 1
                    continue
                self.assertTrue(fit)
                report = v["events"][-1]
                _, _, (sku, _, total, _) = c["carts"][1][m]
                text = f"{total:,}원"
                [(key, amount, t)] = x["writes"]
                self.assertEqual((key, amount), (sku, text))
                self.ordered(report["received"], c["start"] + t, report["returned"])
                [(key, amount, a, b, frames)] = x["runs"]
                self.assertEqual((key, amount), (sku, text))
                self.ordered(0, x["first"], t, a, b, x["cleared"])
                self.assertTrue(2 <= frames <= x["frames"])
                self.assertLessEqual(b - a, (frames - 1) * x["maxGap"])
                self.assertLessEqual(a - t, x["maxGap"])
                self.assertLessEqual(x["cleared"] - b, x["maxGap"])
                for ms in (200, 500, 1000):
                    scores[ms] += int(b - a >= ms and c["start"] + b < c["until"])
        self.assertEqual(eligible, 16)
        self.assertEqual(missed, {"bit": 2})
        self.assertEqual(scores, {200: 14, 500: 14, 1000: 14})


if __name__ == "__main__":
    unittest.main()
