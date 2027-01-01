import gzip
import hashlib
import itertools
import json
import os
import unittest
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from optional import handoff_history as history


def independent(path):
    """Deliberately unpacked day-second dictionaries and direct interval selection."""
    prices = defaultdict(dict)
    end = 0
    with gzip.open(path, "rb") as raw:
        next(raw)
        for line in raw:
            fields = line.rsplit(b",", 2)[0].split(b",")
            if fields[1] not in {b"view", b"purchase", b"cart"}:
                continue
            dt = datetime.fromisoformat(fields[0][:19].decode())
            s = dt.toordinal() * 86400 + dt.hour * 3600 + dt.minute * 60 + dt.second
            end = max(end, s)
            if fields[1] != b"view":
                continue
            p = Decimal(fields[-1].decode()) * 100
            value = int(p) if p > 0 and p == int(p) else 0
            record = prices[fields[2]]
            record[s] = value if record.get(s, value) == value else 0
    result = Counter()
    for record in prices.values():
        ts = sorted(record)
        for earlier, t in itertools.pairwise(ts):
            value = record[t]
            if not (
                t + 3660 <= end
                and t - earlier <= 86400
                and 0 < 100 * value <= 95 * record[earlier]
            ):
                continue
            result["n"] += 1
            for delay in [60, 300, 1800, 3600]:
                values = {
                    price
                    for stamp, price in record.items()
                    if t < stamp <= t + delay and price
                }
                result[delay, "clean"] += bool(values)
                result[delay, "other"] += bool(values - {value})
                due = t + delay
                before = record.get(
                    max(
                        (s for s in record if t < s < due and s >= due - 60), default=-1
                    )
                )
                after = record.get(
                    min((s for s in record if due <= s < due + 60), default=-1)
                )
                result[delay, "wrong"] += bool(after and after != value)
                result[delay, "stopped"] += bool(
                    before and before != value and after and after != value
                )
                result[delay, "lost"] += bool(before != value and after == value)
    return result


class HandoffTest(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(history.REPORT.read_bytes())

    def test_independent_raw(self):
        if not os.environ.get("HANDOFF_ARCHIVES"):
            fake = BytesIO(
                b"header\n"
                + b"".join(
                    b"2019-10-01 "
                    + stamp
                    + b" UTC,view,42,,,,"
                    + price
                    + b",\xff,\xfe\n"
                    for stamp, price in (
                        (b"00:00:00", b"100"),
                        (b"00:00:01", b"95"),
                        (b"00:00:20", b"105"),
                        (b"00:01:01", b"111"),
                        (b"02:00:00", b"111"),
                    )
                )
            )
            with patch.object(gzip, "open", return_value=fake):
                ref = independent(None)
            self.assertEqual(
                (ref["n"], ref[60, "wrong"], ref[60, "stopped"]), (1, 1, 1)
            )
            return
        for month in ("oct", "feb"):
            path = (
                Path(os.environ["HANDOFF_ARCHIVES"])
                / Path(history.src.SOURCES[month][0]).name
            )
            self.assertEqual(
                hashlib.sha256(path.read_bytes()).hexdigest(),
                self.data[month]["sha256"],
            )
            ref = independent(path)
            case = self.data[month]["groups"]["main"]
            self.assertEqual(ref["n"], case["n"])
            for delay in (60, 300, 1800, 3600):
                c = case["windows"][str(delay)]
                self.assertEqual(ref[delay, "clean"], c["clean"])
                self.assertEqual(ref[delay, "other"], c["up"] + c["down"])
                all_sent = history.score(c, delay, "send")
                strict = history.score(c, delay, "match")
                fallback = history.score(c, delay, "hold_different")
                wrong = all_sent["high"] + all_sent["other"]
                self.assertEqual(ref[delay, "wrong"], wrong)
                self.assertEqual(
                    ref[delay, "stopped"], wrong - fallback["high"] - fallback["other"]
                )
                self.assertEqual(ref[delay, "lost"], all_sent["same"] - strict["same"])

    def test_pinned(self):
        self.assertEqual(
            hashlib.sha256(history.REPORT.read_bytes()).hexdigest(), history.EXPECTED
        )
        history.verify(self.data)
        group = history.combine(self.data, "main")
        self.assertEqual(
            (group["n"], group["tail"], group["items"]), (17428, 18, 13138)
        )
        self.assertEqual(
            [c["up"] + c["down"] for c in group["windows"].values()],
            [0, 0, 0, 0, 0, 5, 17],
        )
        hour = group["windows"]["3600"]
        self.assertEqual(
            history.score(hour, 3600, "match"),
            {"same": 3, "other": 0, "high": 0, "unknown": 86},
        )
        self.assertEqual(
            history.score(hour, 3600, "hold_different"),
            {"same": 90, "other": 0, "high": 0, "unknown": 17336},
        )
        self.assertEqual(sum(history.score(hour, 3600, "ttl").values()), 0)

    def test_delivery_table(self):
        rows = list(history.table(self.data))
        self.assertEqual(
            rows[-1],
            [3600, 5292, 17, 1, "90/1/0/17337", "0/0/0/0", "3/0/0/86", "90/0/0/17336"],
        )
        self.assertEqual(rows[-2][-1], "113/1/0/17313")

    def test_supplement(self):
        rows = [v["opportunity"] for v in self.data.values()]
        totals = sum((Counter(row) for row in rows), Counter())
        self.assertEqual(
            min(row["first_min"] for row in rows if "first_min" in row), 504
        )
        self.assertEqual(
            max(row["first_max"] for row in rows if "first_max" in row), 3576
        )
        self.assertEqual(
            [
                totals[field]
                for field in (
                    "send_same",
                    "send_high",
                    "missing",
                    "ttl300_same",
                    "fresh_match_same",
                    "last_match_same",
                    "fresh_differ_high",
                    "last_differ_high",
                )
            ],
            [4760, 5, 12663, 1196, 51, 303, 0, 0],
        )

    def test_same_second_disagreement(self):
        view, second = history.VIEW, history.SECOND
        totals = Counter()
        t, v = history.tape(
            [
                view + 10,
                view + 20,
                second + view + 12,
                second + 13,
                second + view + 12,
                2 * second + view,
                2 * second + view + 11,
            ],
            totals,
        )
        self.assertEqual((t, v), ([0, 1, 2], [0, 12, 0]))
        self.assertEqual(
            (totals["view_conflict"], totals["all_conflict"], totals["view_unknown"]),
            (1, 2, 2),
        )

    def test_no_future_lookup(self):
        # A later return to the same price does not undo an earlier contrary observation.
        windows = history.blank()["main"]["windows"]
        history.grade([0, 4, 5, 15, 31, 120], [90, 90, 110, 90, 0, 125], 0, 95, windows)
        self.assertEqual(windows["5"]["match_high"], 1)
        self.assertEqual(windows["15"]["differ_same"], 1)
        self.assertEqual(windows["15"]["over"], 1)
        self.assertEqual(windows["30"]["match_unknown"], 1)
        self.assertEqual(windows["60"]["none_unknown"], 1)
        self.assertEqual(sum(history.score(windows["60"], 60, "ttl").values()), 1)

    def test_boundaries(self):
        for start, end, n, tail in [
            (86400, 90060, 1, 0),
            (86401, 99999, 0, 0),
            (86400, 90059, 0, 1),
        ]:
            groups = history.blank()
            history.evaluate([0, start], [100, 95], end, groups, Counter())
            self.assertEqual((groups["main"]["n"], groups["main"]["tail"]), (n, tail))
        groups = history.blank()
        history.evaluate([0, 20, 30, 40], [100, 96, 0, 40], 99999, groups, Counter())
        self.assertEqual(groups["all_down"]["n"], 1)
        self.assertEqual(groups["main"]["n"], 0)

    def test_posthoc_not_using_current(self):
        c = Counter()
        history.opportunity([0, 60, 120], [90, 110, 90], 0, 95, c)
        self.assertEqual(
            (c["send_high"], c["ttl60_high"], c["fresh_differ_high"], c["next_else"]),
            (1, 1, 0, 1),
        )
        c = Counter()
        history.opportunity([0, 1, 61, 3601], [90, 90, 110, 110], 0, 95, c)
        self.assertEqual((c["fresh_match_high"], c["next_missing"]), (1, 1))

    def test_changed_totals_rejected(self):
        self.data["nov"]["groups"]["main"]["windows"]["5"]["up"] = 100
        with self.assertRaises(ValueError):
            history.verify(self.data)
