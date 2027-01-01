"""Validate one-shot alert audits from anonymous repeated campaign evidence."""

import json
import subprocess
import sys
import unittest
from itertools import product
from pathlib import Path

from tools.turns_audit import LIMIT, audit, parse

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "examples" / "turns"


def event(state, checks=(), shown=(), unknown=(), **extra):
    return {
        "budget": len(checks),
        "eligibility": state,
        "checks": list(checks),
        "shown": list(shown),
        "uncertain": list(unknown),
        **extra,
    }


def record(*events):
    return {"owners": [1], "events": list(events)}


class TurnsAudit(unittest.TestCase):
    def test_presets_and_live_assignments(self):
        subjects = []
        for name, watches, users, first, skipped, escaped in (
            ("fifo", 6, 4, 1, 28, [9, 10, 11, 12]),
            ("rotate", 10, 8, 1, 14, []),
            ("owners", 9, 7, 3, 17, [9]),
        ):
            data = json.loads((FIXTURES / (name + ".json")).read_bytes())
            r = audit(data)
            self.assertEqual(
                [r[k] for k in ("eligible_watches", "eligible_owners")], [10, 8]
            )
            self.assertEqual(
                [
                    r[k]
                    for k in (
                        "reached_watches",
                        "reached_owners",
                        "first_hits",
                        "skipped",
                        "repeated_skips",
                    )
                ],
                [watches, users, first, skipped, escaped],
            )
            self.assertFalse(r["issues"])
            subjects.append(
                (data["owners"], [e["eligibility"] for e in data["events"]])
            )
            # Reconstruct assignments without inspecting Y/N until after selection.
            last = {}
            audience = {}
            closed = set()
            order = 0
            owners = data["owners"]
            for e in data["events"]:
                waiting = {
                    i for i, s in enumerate(e["eligibility"], 1) if s != "R"
                } - closed
                for idx in e["checks"]:
                    i = min(
                        waiting,
                        key=lambda a: (
                            audience.get(owners[a - 1], 0) if name == "owners" else 0,
                            last.get(a, 0) if name != "fifo" else 0,
                            a,
                        ),
                    )
                    self.assertEqual(i, idx)
                    order += 1
                    last[i] = audience[owners[i - 1]] = order
                    waiting.remove(i)
                self.assertEqual(
                    e["shown"],
                    [i for i in e["checks"] if e["eligibility"][i - 1] == "Y"],
                )
                closed.update(e["shown"])
        self.assertEqual(subjects[0], subjects[1])
        self.assertEqual(subjects[0], subjects[2])

    def test_faults(self):
        r = parse((FIXTURES / "faults.json").read_bytes())
        self.assertEqual(r["unresolved"], [4, 5, 7, 8])
        self.assertEqual(r["repeated_skips"], [4, 8])
        self.assertEqual(
            (r["reached_watches"], r["reached_owners"], r["first_hits"]), (3, 2, 1)
        )
        self.assertEqual((r["unknown"], r["uncertain"]), (3, 2))
        self.assertEqual(
            r["flags"],
            {
                "duplicate": 3,
                "ineligible_display": 1,
                "over_budget": 1,
                "closed_check": 1,
                "wrong": 1,
                "revoked_check": 1,
                "revoked_display": 1,
                "unverified_display": 1,
                "repeat_check": 1,
                "late": 1,
                "unchecked_display": 1,
            },
        )
        self.assertIn([2, 0, "over_budget", 1], r["issues"])
        self.assertEqual(r["cells"][1], ["uncertain", "skip", "hit", "closed"])

    def test_unknown_and_revocation(self):
        r = audit(record(event("?", [1], unknown=[1]), event("R", [1], [1])))
        self.assertEqual(
            (r["eligible_watches"], r["reached_watches"], r["skipped"]), (0, 0, 0)
        )
        self.assertEqual(r["flags"], {"revoked_check": 1, "revoked_display": 1})
        self.assertEqual((r["unknown"], r["uncertain"]), (1, 1))
        missing = audit(record(event("Y"), event("R")))
        self.assertEqual(missing["unresolved"], [1])
        self.assertEqual(missing["repeated_skips"], [])

    def test_check_and_display_in_same_window(self):
        r = audit(record(event("Y", [1]), event("Y", shown=[1]), event("Y", [1], [1])))
        self.assertEqual(r["cells"], [["miss", "skip", "hit"]])
        self.assertEqual((r["reached_watches"], r["first_hits"]), (1, 0))
        self.assertEqual(r["flags"], {"unchecked_display": 1, "duplicate": 1})

    def test_one_watch_at_most_one_hit(self):
        for states, reads, displays in product(
            product("YN?", repeat=2),
            product([False, True], repeat=2),
            product(range(3), repeat=2),
        ):
            data = record(
                *(
                    event(s, [1] * c, [1] * d)
                    for s, c, d in zip(states, reads, displays, strict=True)
                )
            )
            r = audit(data)
            seen = any(
                s == "Y" and c and d
                for s, c, d in zip(states, reads, displays, strict=True)
            )
            self.assertEqual(r["reached_watches"], int(seen))
            self.assertEqual(r["eligible_owners"], int("Y" in states))
            self.assertEqual(r["flags"].get("duplicate", 0), max(0, sum(displays) - 1))

    def test_malformed_records(self):
        base = record(event("Y"))
        for payload in (
            None,
            {},
            [],
            base | {"email": "rejected"},
            base | {"owners": [False]},
            base | {"owners": [129]},
            base | {"owners": [1, 1]},
            base | {"owners": []},
            base | {"events": []},
            base | {"events": [event("N")] * 65},
            record(event("R"), event("N")),
            record(event("Y", budget=2.0)),
            record(event("N", budget=-1)),
            record(event("y")),
            record(event("Z")),
            record(event("Y", shown=[0])),
            record(event("Y", wrong=[2])),
            record(event("Y", extra=[])),
            record(event("N", checks=[True])),
            record(event("Y", checks=[1] * 1025)),
            record(event("Y", late=None)),
        ):
            with self.subTest(payload=str(payload)[:60]), self.assertRaises(ValueError):
                audit(payload)
        raw = json.dumps(base).encode()
        for bad in (b'{"owners":[1],' + raw[1:], b"\xff", b" " * LIMIT + raw):
            with self.assertRaises(ValueError):
                parse(bad)

    def test_cli(self):
        p = FIXTURES / "rotate.json"
        saved = subprocess.run(
            [sys.executable, "-B", "-m", "tools.turns_audit", str(p)],
            cwd=ROOT,
            capture_output=True,
            check=True,
            timeout=10,
        )
        self.assertEqual(json.loads(saved.stdout), parse(p.read_bytes()))
