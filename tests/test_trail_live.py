"""Audit real screen traces for short offers with suppressed store updates."""

import hashlib
import json
import unittest
from copy import deepcopy

from optional import pulse_live, trail_live

# Measured before changes, then with four and sixteen rows respectively.
OLD = (
    "8be70cc6850bd509733b07d654b6fa189576468e734e4fbdb5fd36eabd71f0ba",
    "259ab43d2bae34433395d2853bbbeba32c3f093632331fe5c060d29bd54277a5",
    "369629fc214048acddeac606ff3fd217c049d96d515eb147be9b3985d7753778",
)
# Keep archived traces independently verifiable across new publisher builds.
FILES = {
    "pulse-live-first.json": "d720dc172477778e79035ed43fbb642970dbf376d7c41584f975dda8426fa950",
    "pulse-live-four.json": "9e2a1c97202facc9cf69d25c31ed229ec711e1ffb794e0153306c5f12439e6f0",
    "pulse-live-sixteen.json": "5c9a2835939a7fa39098696f86237abbc54d7003fe0113c9dff72b30dbe971eb",
    "trail-live-single.json": "c3e0848323dded6084df6408d78b083bafce15559060abece2bcb01f104b23bc",
}


def archived(filename):
    content = trail_live.PATH.with_name(filename).read_bytes()
    if hashlib.sha256(content).hexdigest() != FILES[filename]:
        raise ValueError("unexpected prior trial")
    return json.loads(content)


class TimedStore(unittest.TestCase):
    def test_fee_only_regressions_in_three_older_builds(self):
        for i, code in enumerate(("first", "four", "sixteen")):
            with self.subTest(release=code):
                d = archived("pulse-live-" + code + ".json")
                result = pulse_live.verify(d, archived_publisher=OLD[i])
                self.assertEqual(result["quiet"], 94)
                self.assertLess(result["after_fee_ms"], 60000)

    def test_single_and_two_step_runs(self):
        for d, release in (
            (archived("trail-live-single.json"), OLD[-1]),
            (json.loads(trail_live.PATH.read_bytes()), None),
        ):
            out = trail_live.verify(d, archived_publisher=release)
            self.assertIsNone(out["old"])
            for k in ("direct", "frequent", "changes"):
                self.assertGreater(out[k]["left_ms"], 60000)
                self.assertLess(out[k]["wait_ms"], 60000)
            clients = d["clients"]
            self.assertEqual(
                [len(r["traffic"]) for r in clients.values()], [6, 9, 10, 8]
            )
            self.assertEqual(
                len(clients["frequent"]["seller"]), len(clients["changes"]["seller"])
            )
            self.assertEqual(
                len(clients["changes"]["traffic"][4]["rows"]["rows"]),
                1 if release else 2,
            )

    def test_revoked_interval_quiet_round_and_amount(self):
        d = json.loads(trail_live.PATH.read_bytes())
        for path, wrong in [
            (["clients", "changes", "checks", 2, "frames", -1, 1], "blank"),
            (["clients", "old", "checks", 4, "frames", -1, 1], "expected"),
            (["clients", "changes", "traffic", 4, "rows", "via"], "a" * 32),
            (["clients", "changes", "traffic", 4, "rows", "rows", 0, 2], 97000),
            (["clients", "changes", "traffic", -1, "referrer"], True),
            (["clients", "direct", "stop", "stored"], ["plan"]),
            (["clients", "frequent", "checks", 1, "state", "plan", "applied"], True),
            (
                [
                    "clients",
                    "changes",
                    "checks",
                    2,
                    "state",
                    "plan",
                    "events",
                    0,
                    "receipt",
                ],
                "failed",
            ),
            (["lower", "total"], 100001),
            (["restore_start"], d["discount"] + 60000),
            (["orders"], 1),
            (["held", 0], False),
        ]:
            with self.subTest(path=path):
                altered = deepcopy(d)
                node = altered
                for key in path[:-1]:
                    node = node[key]
                node[path[-1]] = wrong
                with self.assertRaises(ValueError):
                    trail_live.verify(altered)
