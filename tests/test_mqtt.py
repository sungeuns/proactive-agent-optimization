"""Recompute both screen experiments, group deliveries and the complete local chain."""

import io
import json
import subprocess
import sys
import unittest
import zipfile
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import mqtt_evidence as lab
from optional import mqtt_group as group
from optional import mqtt_page as page
from optional.woo import mqtt_journey as journey
from tools import mqtt_demo, mqtt_kit


class Measured(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.initial = json.loads(lab.p.RESULT.read_bytes())["rows"]
        cls.repaired = json.loads(lab.p.FIX_RESULT.read_bytes())["rows"]

    def test_traces(self):
        a, b = lab.load(), lab.load(True)
        for rows, expected, values, checks, unresolved in (
            (
                a,
                16,
                {
                    "html": 8,
                    "typed": 8,
                    "twice": 12,
                    "live": 6,
                    "last": 8,
                    "item": 12,
                    "queue": 13,
                    "guard": 15,
                },
                91,
                1,
            ),
            (
                b,
                11,
                {
                    "html": 4,
                    "typed": 4,
                    "twice": 7,
                    "item": 3,
                    "guard": 8,
                    "repair": 9,
                    "queue": 5,
                    "both": 10,
                },
                59,
                0,
            ),
        ):
            self.assertEqual(sum(r["eligible"] for r in rows), expected)
            d = lab.summary(rows)
            self.assertEqual({k: v["confirmed"] for k, v in d.items()}, values)
            self.assertEqual(sum(v["bad"] for v in d.values()), 0)
            self.assertEqual(sum(v["unknown"] for v in d.values()), unresolved)
            self.assertEqual(sum(v["checks"] for v in d.values()), checks)
            self.assertTrue(
                all(
                    r["by"]["typed"]["confirmed"] == r["by"]["html"]["confirmed"]
                    for r in rows
                )
            )
        self.assertEqual(
            [
                i
                for i, r in enumerate(b)
                if r["eligible"] and not r["by"]["both"]["confirmed"]
            ],
            [9],
        )
        self.assertEqual(a[17]["by"]["queue"]["checks"], 1)
        self.assertEqual(a[17]["by"]["queue"]["saved"], 0)

    def test_missing_replayed_and_ineligible_messages(self):
        for number, table, name, change in (
            (1, "messages", "item", lambda x: x[0][2].update({"sku": "OTHER"})),
            (3, "wire", "queue", lambda x: x[-1].__setitem__(5, 0)),
            (1, "read", "last", lambda x: x["seen"][0].__setitem__(3, True)),
            (17, "events", "twice", lambda x: x[-1].__setitem__(3, 200)),
            (1, "receipts", "item", lambda x: x.update(total=80000)),
            (0, "read", "guard", lambda x: x["calls"][0]["quote"].update(total=90000)),
        ):
            row = deepcopy(self.initial[number])
            change(row[table][name])
            with self.assertRaises(ValueError):
                lab.audit(row, number)

    def test_journal_waits_for_retry_and_drops_old_revisions(self):
        for n in (2, 4, 6):
            row = deepcopy(self.repaired[n])
            record = row["journal"][-1]
            if n == 4:
                record[2] = True
            else:
                record[-1][-1] = record[0]
            with self.assertRaises(ValueError):
                lab.audit(row, n, True)

    def test_group(self):
        rows = group.rows()
        self.assertEqual(len(rows), 24)
        for r in rows:
            if r["mode"] == "shared":
                self.assertEqual(r["seen"], 0 if r["early"] else 1)
            else:
                self.assertEqual(r["matched"], r["expected"])
                self.assertEqual(r["seen"], r["size"])
        for a, _, b in zip(rows[::3], rows[1::3], rows[2::3], strict=True):
            self.assertEqual(a["clients"], b["clients"] * a["size"])
        self.assertEqual([r["bytes"] for r in rows[-3:]], [27959, 16795, 400])
        self.assertEqual(group.route(8, "local", [[2, 2]])["shortlist"], [0, 1, 4, 5])
        self.assertEqual(
            group.route(8, "individual", [[2]] * 8), group.route(8, "local", [[2]])
        )
        self.assertEqual(group.route(8, "local", [[]])["seen"], 0)

    def test_journey(self):
        data = json.loads(journey.OUT.read_bytes())
        self.assertEqual(
            journey.audit(data),
            {"deliveries": 11, "rechecks": 2, "screens": 2, "orders": 0},
        )
        for field, index, change in (
            ("events", 7, lambda r: r.__setitem__(3, 95000)),
            ("origin", 4, lambda r: r[-1].update(amount=95000)),
            ("transport", 4, lambda r: r.__setitem__(2, True)),
            ("screens", 1, lambda r: r.__setitem__(3, data["calibration"][0])),
        ):
            altered = deepcopy(data)
            change(altered[field][index])
            with self.assertRaises(ValueError):
                journey.audit(altered)

    def test_offline_package_and_page(self):
        self.assertEqual(page.page(), page.PAGE.read_text())
        self.assertEqual(page.evidence(), json.loads(page.SAMPLE.read_bytes()))
        raw = mqtt_kit.package()
        self.assertEqual(raw, mqtt_kit.package())
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(
                set(z.namelist()), {"__main__.py", "tools/__init__.py", *mqtt_kit.FILES}
            )
            for file in mqtt_kit.FILES:
                self.assertEqual(z.read(file), (mqtt_kit.ROOT / file).read_bytes())
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.zip"
            path.write_bytes(raw)
            results = json.loads(
                subprocess.check_output(
                    [sys.executable, "-I", "-B", str(path)], cwd=tmp
                )
            )
            self.assertEqual(results, mqtt_demo.run())
            self.assertFalse(results["stale_accepted"])
            self.assertEqual(
                [item["private_checks_needed"] for item in results["sent"]],
                [0, 64, 0, 0],
            )
            self.assertEqual(list(Path(tmp).iterdir()), [path])
