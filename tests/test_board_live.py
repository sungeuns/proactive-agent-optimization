import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import board_live as live
from optional import board_replay as replay
from tools import board, publish_board
from tools.sale_times import Invalid
from tools.woo_watch import Invalid as InputError


class BoardTrial(unittest.TestCase):
    def test_outcomes(self):
        evidence = json.loads(live.PATH.read_bytes())
        observed = live.verify(evidence)
        self.assertEqual(
            (
                observed["shopper_api"],
                observed["publisher_api"],
                observed["board_reads"],
            ),
            (6, 2, 3),
        )
        self.assertEqual(len(observed["ms"]), 2)
        self.assertGreater(
            evidence["traffic"][6]["at"]
            - 1000 * evidence["traffic"][6]["rows"]["read"],
            120000,
        )

    def test_reject_unconfirmed_screens_and_reused_evidence(self):
        for path, bad in [
            (("checks", 1, "state", "plan", "screened"), True),
            (("checks", 2, "state", "displayed"), []),
            (("checks", 2, "frames", -1, 1), "blank"),
            (("checks", 0, "frames", 1, 1), "other"),
            (("confirmed", 0, "cart", "total"), 96000),
            (("stop", "stored"), ["plan"]),
            (("traffic", 6, "rows", "read"), 1),
            (("traffic", 1, "cookie"), True),
            (
                ("traffic", 5, "rows", 0, "extensions", "offerwatch-delivery", "check"),
                "x" * 32,
            ),
            (("traffic", 3, "path"), "/offerwatch-board.json?limit=100000"),
            (("traffic", 7, "authorization"), True),
        ]:
            with self.subTest(path=path), self.assertRaises(Invalid):
                report = json.loads(live.PATH.read_bytes())
                obj = report
                for name in path[:-1]:
                    obj = obj[name]
                obj[path[-1]] = bad
                live.verify(report)

    def test_six_rounds(self):
        report = json.loads(replay.OUT.read_bytes())
        results = replay.verify(report)
        self.assertEqual(
            [x["eligible"] for x in results.values()], [0, 2, 31, 62, 60, 56]
        )
        self.assertEqual(
            [x["late_misses"] for x in results.values()], [0, 2, 31, 62, 60, 56]
        )
        self.assertEqual(results["stock"]["board"], 123)
        self.assertEqual(results["shipping"]["direct"], 162)
        self.assertEqual(results["shipping"]["board"], 124)
        self.assertEqual(report["results"]["shipping"]["20"]["board"]["hits"], 1240)

    def test_ongoing_and_enrollment_costs(self):
        report = json.loads(replay.OUT.read_bytes())
        result = replay.hour(report, 1)
        a, b = result["direct"], result["board"]
        self.assertEqual(
            [a["dynamic"], b["dynamic"], a["client"], b["client"]],
            [6102, 564, 6102, 6104],
        )
        self.assertEqual(b["hits"], 2)
        self.assertGreater(b["bytes"], a["bytes"] * 5)
        self.assertEqual(b["api"] * 28 + b["published"] * 721, 259672)
        self.assertEqual(a["api"] * 28, 165256)
        self.assertEqual(replay.hour(report, 1, minutes=15)["board"]["published"], 8640)
        report["results"]["shipping"]["5"]["board"]["wrongAmount"] = 1
        with self.assertRaises(Invalid):
            replay.verify(report)

    def test_anonymous_publisher_limits(self):
        with patch("tools.publish_board.socket.create_connection") as network:
            for host, items in [
                ("x.example\n", "1"),
                ("a.example:84", "1"),
                ("x@a.example", "1"),
                ("a.example", "01"),
                ("a.example", "1,1"),
                ("x.example", "1&limit=1"),
                ("x.example", ",".join(map(str, range(1, 102)))),
            ]:
                with (
                    self.subTest(host=host, items=items),
                    self.assertRaises(InputError),
                ):
                    publish_board.read_once(host, items, 443, None)
            network.assert_not_called()

    def test_three_public_files_and_no_partial_staging_on_bad_target(self):
        v = replay.prepare()["shipping"]["board"]
        v["read"] = int(time.time())
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root).resolve()
            sentinel = folder / "private"
            sentinel.write_text("keep")
            path = folder / board.NAME
            path.symlink_to(sentinel)
            with self.assertRaises(InputError):
                publish_board.replace(folder, v)
            self.assertEqual(
                sorted(p.name for p in folder.iterdir()), [board.NAME, "private"]
            )
            self.assertEqual(sentinel.read_text(), "keep")
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root).resolve()
            publish_board.replace(folder, v)
            expected = {
                board.NAME: board.encode(v),
                "offerwatch-board.html": board.visible(v),
                "offerwatch-board.txt": board.visible(v, False),
            }
            self.assertEqual(
                {p.name: p.read_bytes() for p in folder.iterdir()}, expected
            )
            v["read"] -= 20
            with self.assertRaises(InputError):
                publish_board.replace(folder, v)
            self.assertEqual(
                {p.name: p.read_bytes() for p in folder.iterdir()}, expected
            )
