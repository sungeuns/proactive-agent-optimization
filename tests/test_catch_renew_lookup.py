"""Private selection, fixed-cost callbacks and anonymized store replay."""

import itertools
import json
import os
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from optional import catch_renew_lookup as trial
from tools import offerwatch_renew_lookup as scan
from tools import offerwatch_renew_lookup_mcp as mcp

ROOT = Path(__file__).resolve().parents[1]
FAIL = (ValueError, TypeError, RecursionError, OSError, RuntimeError)
HEADER = scan.calendar.HEADER + "\n"
PREFIX = HEADER + "A,1,2,150,100\nB,1,2,150,110\nA,3,4,150,100\nB,3,4,150,150\n"
NEXT = "A,5,6,150,100\nB,5,6,150,110\n"


def panel(matrix):
    lines = [scan.calendar.HEADER]
    for t, values in enumerate(zip(*matrix, strict=True)):
        for ix, unit in enumerate(values):
            name = chr(65 + ix)
            regular = -unit if unit < 0 else 500
            lines.append(f"{name},{t * 2 + 1},{t * 2 + 2},{regular},{abs(unit)}")
    return ("\n".join(lines) + "\n").encode()


class Strategies(unittest.TestCase):
    def test_all_short_price_paths_and_budget_boundaries(self):
        # 4 states / 3 scans: equal repeated discount, other discount,
        # normal above final, normal below. Include order-changing ties.
        for history in itertools.product((75, 100, -90, -130), repeat=3):
            matrix = [
                [100, *history, 100],
                [70, *reversed(history), 100],
                [100, -140, 110, 100, 110],
                [100, 110, 110, -140, 120],
            ]
            raw = panel(matrix)
            facts = []
            for name, p in zip("ABCD", matrix, strict=True):
                look = p[-2:0:-1]
                end = next((i + 1 for i, n in enumerate(look) if n < 0), len(look))
                seen = look[:end]
                runs = sum(int(i == 0 or v != seen[i - 1]) for i, v in enumerate(seen))
                facts.append((name, end, runs, -seen[-1] > p[-1]))
            for cap in range(13):
                out = scan.compare(raw, slots=2, reads=cap)
                for mode, cost in (("scan", 1), ("changes", 2), ("index", None)):
                    spent = 0
                    picked = []
                    for row in facts:
                        spent += row[cost] if cost else 1
                        if spent > cap:
                            break
                        if row[3]:
                            picked.append(row[0])
                        if len(picked) == 2:
                            break
                    self.assertEqual(
                        out[mode], {"check": picked, "reads": min(spent, cap)}
                    )
                tasks = sorted(
                    (depth, k) for k, n, _, _ in facts for depth in range(1, n + 1)
                )
                answers = []
                seen = 0
                for depth, k in tasks[:cap]:
                    seen += 1
                    _, total, _, ok = facts[ord(k) - 65]
                    if depth == total and ok:
                        answers.append(k)
                    if len(answers) == 2:
                        break
                self.assertEqual(
                    out["round"], {"check": sorted(answers), "reads": seen}
                )
                self.assertEqual(out["seller"]["check"], out["full"]["check"])

    def test_earliest_latest_and_registration(self):
        data = panel([[70, -200, -95, 100], [70, -140, -120, 90], [-100, -140, 90, 85]])
        self.assertEqual(scan.compare(data)["full"]["check"], ["B"])
        packet = scan.calendar.pack(data)
        self.assertEqual(
            scan.from_packet(packet, since=2, slots=4)["check"], ["C", "B"]
        )
        self.assertEqual(scan.from_packet(packet, since=3, slots=4)["check"], ["B"])
        self.assertEqual(scan.from_packet(packet, since=5, slots=4)["check"], [])
        self.assertEqual(
            scan.from_packet(packet, since=2, slots=4, watched=[])["check"], []
        )
        self.assertEqual(
            scan.from_packet(packet, since=2, slots=4, watched=["B"])["check"], ["B"]
        )
        for bad in (["D"], ["B", "B"], ["A", 1], "B"):
            with self.assertRaises(FAIL):
                scan.from_packet(packet, since=2, slots=4, watched=bad)

    def test_no_middle_no_reentry(self):
        for key in ("full", "changes", "scan", "round", "index", "seller"):
            self.assertEqual(
                scan.compare(PREFIX.encode())[key], {"reads": 0, "check": []}
            )

    def test_budget_cannot_be_exceeded_and_no_skips(self):
        trace = []

        def read(k, i):
            trace.append((k, i))
            return "more" if i < 2 else "take"

        result = scan.walk("AB", read, slots=1, reads=4, rotate=True)
        self.assertEqual(result, {"reads": 4, "check": []})
        self.assertEqual(trace, [("A", 0), ("B", 0), ("A", 1), ("B", 1)])
        with self.assertRaises(ValueError):
            scan.walk("A", lambda *_: None, slots=1, reads=1)
        for args in [(0, 1), (11, 1), (1, 5001), (1, -1), (True, 0), (4, False)]:
            with self.assertRaises(ValueError):
                scan.budget(*args)

    def test_merchant_price_rank_is_not_alphabetic(self):
        raw = panel([[70, -200, 120], [70, -190, 100], [70, -120, 100]])
        self.assertEqual(scan.compare(raw, slots=2)["seller"]["check"], ["B", "C"])

    def test_two_versions_share_calendar_examples(self):
        for example in ("brief", "shift"):
            data = (
                ROOT / "examples" / "renew-calendar" / (example + ".csv")
            ).read_bytes()
            out = scan.compare(data, slots=2, reads=16)
            self.assertEqual(len(out["seller"]["check"]), 2)
            self.assertEqual(out["full"]["check"], out["index"]["check"])

    def test_cli_errors_and_cutoffs(self):
        packet = scan.calendar.pack((PREFIX + NEXT).encode())
        for args, data, ok in (
            (["--reads", "0"], PREFIX.encode(), True),
            (["--since-ms", "2", "--watch", "B"], packet, True),
            (["--since-ms", "2", "--reads", "2"], packet, False),
            (["--since-ms", "5"], packet, False),
            (["--watch", "B"], PREFIX.encode(), False),
            (["--since-ms", "2"], b"[" * 1600, False),
            ([], b" " * 524289, False),
        ):
            p = subprocess.run(
                [sys.executable, "-B", "-m", "tools.offerwatch_renew_lookup", *args],
                input=data,
                check=False,
                capture_output=True,
                timeout=10,
                cwd=ROOT,
            )
            self.assertEqual(p.returncode, 0 if ok else 2)
            self.assertEqual(p.stderr, b"")
            self.assertEqual(json.loads(p.stdout)["status"] == "hold", not ok)


class Station(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name).resolve() / "public.csv"
        self.path.write_text(PREFIX)
        self.session = mcp.Session(self.path)

    def test_rewrite_refused_and_new_snapshot_recovered(self):
        s = self.session
        s.listeners[None] = 4
        self.path.write_text(PREFIX.replace("150", "160") + NEXT)
        self.assertEqual(s.updates(), [])
        with self.assertRaises(FAIL):
            s.read()
        self.path.write_text(PREFIX + NEXT)
        self.assertEqual(
            s.read(), scan.calendar.pack((PREFIX + NEXT).encode()).decode()
        )
        self.assertEqual(
            s.updates(),
            [
                {
                    "method": "notifications/resources/updated",
                    "jsonrpc": "2.0",
                    "params": {"uri": mcp.URI},
                }
            ],
        )
        self.assertEqual(s.updates(), [])
        self.path.write_text(PREFIX)
        with self.assertRaises(FAIL):
            s.read()

    def test_reject_links_bad_prefix_partial_line_and_new_scope(self):
        for v in (
            (PREFIX + NEXT).rstrip(),
            PREFIX + NEXT.splitlines()[0] + "\n",
            PREFIX + NEXT + "C,5,6,150,105\n",
        ):
            self.path.write_text(v)
            with self.assertRaises(FAIL):
                self.session.read()
        self.path.write_text(PREFIX)
        link = self.path.with_suffix(".link")
        link.symlink_to(self.path)
        with self.assertRaises(FAIL):
            mcp.Session(link)
        os.link(self.path, self.path.with_suffix(".copy"))
        with self.assertRaises(FAIL):
            self.session.read()

    def test_old_namespace_cannot_reach_new_resource(self):
        s = self.session
        s.phase = "ready"
        for uri in (mcp.protocol.URI, "file:///tmp", mcp.URI + "?watch=A"):
            r = s.handle(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "resources/read",
                    "params": {"uri": uri},
                }
            )
            self.assertIn("error", r)
        self.assertEqual(
            s.handle({"jsonrpc": "2.0", "id": "t", "method": "resources/list"})[
                "result"
            ]["resources"],
            [mcp.RESOURCE],
        )


class Recorded(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(trial.FILE.read_bytes())
        cls.results = trial.verify(cls.doc)

    def test_full_reverse_seller_and_local_index(self):
        for name, full in (("summer", 448), ("autumn", 376)):
            row = self.results[name]["open"]
            for key in ("scan", "changes", "index", "seller"):
                self.assertEqual((row[key]["hits"], row[key]["equal"]), (full, 120))
            self.assertLess(row["round"]["kept"], full)

    def test_bundled_agent_and_mcp_from_an_empty_folder(self):
        from optional import catch_renew_lookup_kit as kit

        data = kit.package()
        self.assertEqual(kit.package(), data)
        result = kit.verify(data)
        self.assertEqual(result["bytes"], len(data))
        self.assertEqual(result["name"], "OfferWatch-Lookup.zip")

    def test_mutations(self):
        doc = deepcopy(self.doc)
        doc["data"]["summer"]["sets"][0][0] += 1
        with self.assertRaises(FAIL):
            trial.verify(doc)
        doc = deepcopy(self.doc)
        doc["scores"]["autumn"]["16"]["index"]["hits"] += 1
        with self.assertRaises(FAIL):
            trial.verify(doc)

    def test_gap_clears_old_price_and_newer_witness_still_unknown(self):
        self.assertEqual(trial.rank_record([20, -100, 0, 10, 20], 0, 4), [2, 2, 0, 0])
        self.assertEqual(trial.rank_record([20, 0, -100, 10, 20], 0, 4), [2, 2, 1, 0])
        self.assertEqual(trial.rank_record([20, -100, -10, 10, 20], 0, 4), [2, 2, 0, 1])
        self.assertEqual(trial.rank_record([20, -100, 10, 10, 20], 0, 4), [3, 2, 1, 1])
