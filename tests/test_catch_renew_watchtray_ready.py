"""Reconstruct the 36 controlled restart pairs independently of the scoring code."""

import hashlib
import itertools
import json
import random
import re
import unittest
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from optional.catch_renew_watchtray_ready import move

ROOT = Path(__file__).resolve().parents[1]
MEASURED = ROOT / "results/measured"
MAIN = "4ebd6fdff9d2fc311ec1fce9a5142785fcd4ef183972c9d33de4f3d9e0fceb97"
READY = "d2f4da409b7184178128a80d1836f53d0e7688c0f9af1ed0d70d7f383b30d468"
MODES = ("start", "ready", "after")
STOPS = ("opening", "reserve", "paint", "finish")
AMOUNTS = {"same": [279400], "lower": [271720], "inside": [277480, 279400]}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(name, pin):
    raw = (MEASURED / f"catch-renew-watchtray{name}.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != pin:
        raise ValueError(name)
    return json.loads(raw)


class CheckReady(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = load("-ready", READY)
        cls.pairs = cls.doc["runs"]
        cls.original = {
            trial["route"]: trial
            for trial in load("", MAIN)["trials"]
            if trial["cut"] == "saved" and trial["route"] in AMOUNTS
        }

    def test_grid_and_source(self):
        self.assertEqual(self.doc["source"], MAIN)
        self.assertEqual(
            self.doc["worker"],
            digest(ROOT / "optional/catch_renew_watchtray_ready_worker.py"),
        )
        expected = list(itertools.product(MODES, STOPS, AMOUNTS))
        random.Random(34423).shuffle(expected)
        self.assertEqual(
            [(r["mode"], r["cut"], r["route"]) for r in self.pairs], expected
        )
        self.assertEqual(len(self.pairs), 36)
        self.assertEqual(set(self.original), set(AMOUNTS))
        for key, r in self.original.items():
            self.assertEqual(
                [m["q"]["quote"]["basket_minor"] for m in r["middle"]], AMOUNTS[key]
            )
            self.assertEqual(r["back"]["seen"]["shown"], AMOUNTS[key][-1])
            self.assertIs(r["back"]["seen"]["banner"], False)

    def test_independent_banner_count(self):
        counts = defaultdict(Counter)
        for pair in self.pairs:
            first, back = pair["first"], pair["back"]
            self.assertEqual((first["exit"], first["stop"]["signal"]), (-9, "SIGKILL"))
            self.assertEqual(
                (back["exit"], back["stop"]["exit"], back["stop"]["signal"]),
                (0, 0, None),
            )
            self.assertLessEqual(first["done"], back["start"])
            total = 0
            for visit, expected in [
                (first, 279400),
                (back, AMOUNTS[pair["route"]][-1]),
            ]:
                blank = visit["open"]["first"]
                self.assertEqual(
                    (
                        blank["status"],
                        blank["shown"],
                        blank["priceText"],
                        blank["alertText"],
                        blank["banner"],
                    ),
                    ("waiting", None, "", "", False),
                )
                if "seen" not in visit:
                    self.assertIs(visit, first)
                    self.assertIn(pair["cut"], ("opening", "reserve"))
                    self.assertNotIn("ack", visit)
                    continue
                screen = visit["seen"]
                self.assertEqual(
                    (screen["foreground"], screen["status"]), ("visible", "card")
                )
                self.assertEqual(
                    (screen["shown"], screen["priceText"]),
                    (expected, f"{expected:,}원"),
                )
                self.assertLessEqual(screen["stamp"], visit["ack"])
                self.assertLess(visit["ack"] - visit["start"], 2000)
                self.assertEqual(
                    screen["alertText"], "새 할인 알림" if screen["banner"] else ""
                )
                self.assertIs(screen["banner"], visit["events"][0]["view"]["alert"])
                total += int(screen["banner"])
            counts[pair["mode"]][total] += 1
        # Bins are zero, one or two visible banners for the same uninterrupted offer.
        self.assertEqual(
            counts,
            {
                "start": Counter({0: 6, 1: 6}),
                "ready": Counter({0: 3, 1: 9}),
                "after": Counter({1: 9, 2: 3}),
            },
        )
        self.assertEqual(
            [(counts[k][1] + counts[k][2], counts[k][2]) for k in MODES],
            [(6, 0), (9, 0), (12, 3)],
        )

    def test_save_order_and_rollback(self):
        ack = defaultdict(list)
        paint = defaultdict(list)
        saved = Counter()
        for r in self.pairs:
            mode, stop = r["mode"], r["cut"]
            first, back = r["first"], r["back"]
            prepared = mode == "start" or stop != "opening"
            committed = prepared and (mode != "after" or stop == "finish")
            displayed = stop in ("paint", "finish")
            self.assertEqual("seen" in first, displayed)
            self.assertIs(back["seen"]["banner"], not committed)
            entry = self.original[r["route"]]["first"]["published"]["rev"]
            self.assertEqual(back["state"]["announced"], entry)
            self.assertEqual(first["state"]["announced"], entry if committed else 0)
            if not committed:
                self.assertEqual(first["state"], r["initial"])
            else:
                saved[mode] += 1
            for visit, policy in [(first, mode), (back, "ready")]:
                events = visit["events"]
                opening = visit["open"]["first"]["stamp"]
                self.assertLessEqual(visit["start"], opening)
                self.assertLessEqual(opening, visit["stop"]["stamp"])
                self.assertLessEqual(visit["stop"]["stamp"], visit["done"])
                phases = (
                    ["prepared", "saved"]
                    if visit is back or committed
                    else ["prepared"]
                    if prepared
                    else []
                )
                self.assertEqual([e["phase"] for e in events], phases)
                if not events:
                    continue
                begin = events[0]["at"]
                issued = events[0]["view"]["until"] - 60000
                self.assertLessEqual(visit["start"], issued)
                self.assertLessEqual(issued, begin)
                self.assertLessEqual(begin, visit["stop"]["stamp"])
                if policy != "start":
                    self.assertLessEqual(opening, issued)
                if "seen" in visit:
                    self.assertLessEqual(begin, visit["seen"]["stamp"])
                    self.assertLessEqual(visit["ack"], visit["stop"]["stamp"])
                if len(events) < 2:
                    continue
                finish = events[1]["at"]
                self.assertEqual(events[1]["view"], events[0]["view"])
                self.assertLessEqual(begin, finish)
                self.assertLessEqual(finish, visit["stop"]["stamp"])
                if policy == "start":
                    self.assertLessEqual(finish, opening)
                if "seen" in visit:
                    if policy == "after":
                        self.assertLessEqual(visit["ack"], finish)
                    else:
                        self.assertLessEqual(finish, visit["seen"]["stamp"])
                    if visit is first:
                        ack[mode].append(visit["ack"] - finish)
                        paint[mode].append(visit["seen"]["stamp"] - finish)
        self.assertEqual(saved, Counter(start=12, ready=9, after=3))
        self.assertEqual(
            [sorted(ack[k]) for k in MODES],
            [[261, 276, 277, 288, 293, 295], [34, 37, 42, 42, 43, 44], [-37, -9, -5]],
        )
        self.assertEqual(
            [sorted(paint[k]) for k in MODES],
            [[260, 274, 276, 287, 292, 294], [33, 36, 41, 41, 42, 43], [-38, -11, -6]],
        )

    def test_price_and_time_replay(self):
        for r in self.pairs:
            source = self.original[r["route"]]
            entry = source["first"]["published"]["rev"]
            for phase, probe in [
                ("initial", source["setup"]),
                ("first", source["lost"]["probe"]),
                ("back", source["back"]["probe"]),
            ]:
                visit = r[phase]
                events = visit.get("events", [])
                if phase == "first" and not events:
                    continue
                original = probe["event"]
                old = original["quote"]
                at = (
                    events[0]["view"]["until"] - 60000
                    if events
                    else visit["watch"]["at"]
                )
                self.assertGreater(at, old["at"])
                expected = old | {
                    "at": at,
                    "until": at + 60000,
                    "quote": old["quote"]
                    | {
                        "day": datetime.fromtimestamp(at / 1000, timezone.utc)
                        .date()
                        .isoformat()
                    },
                }
                self.assertEqual(
                    move(probe, at), {"article": original["article"], "quote": expected}
                )
                rev = int(re.search(r"Revision (\d+) /", original["article"])[1])
                amount = old["quote"]["basket_minor"]
                if events:
                    view = events[0]["view"]
                    self.assertEqual(
                        (view["rev"], view["entry"], view["amount"]),
                        (rev, entry, amount),
                    )
                    if len(events) == 1:
                        continue
                w = (visit if phase == "initial" else visit["state"])["watch"]
                prior = (
                    source["registered"]
                    if phase == "initial"
                    else source["lost" if phase == "first" else "back"]["state"]
                )["watch"]
                self.assertEqual(w["row"], prior["row"])
                self.assertEqual(
                    (w["key"], w["baseline"], w["cap"]),
                    (prior["key"], prior["baseline"], 280000),
                )
                self.assertEqual(
                    (w["row"]["rev"], w["row"]["amount"], w["at"]), (rev, amount, at)
                )
                self.assertLessEqual(at, w["now"])
                self.assertLess(w["now"], at + 60000)
                if events:
                    self.assertEqual(
                        w["pending"], {"entry": entry, "rev": rev, "until": at + 60000}
                    )
        # Exercise a date boundary separately. Recorded visits happened on the same day.
        base = self.original["inside"]["back"]["probe"]
        shifted = move(base, 1893456000000)
        self.assertEqual(shifted["quote"]["quote"]["day"], "2030-01-01")
        self.assertEqual(shifted["article"], base["event"]["article"])
