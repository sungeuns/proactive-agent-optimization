"""Recheck-budget replay, including timestamp ties and late or out-of-order arrivals."""

import base64
import hmac
import json
import unittest
from contextlib import nullcontext
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

from optional import retime_policy as r
from tools import retime as host


def run_case(
    family, method, *, duration=30, budget=2, arrivals=None, x=192, active=False
):
    edits = r.series(family, x)
    if arrivals is None:
        arrivals = next(r.arrangements(edits, True))[0]
    return r.trial(edits, arrivals, duration, budget, method, active=active)


class Correction(unittest.TestCase):
    def test_last_read(self):
        self.assertEqual(run_case("moved", "retime", budget=1)[1], [601])
        self.assertEqual(run_case("moved", "allowlast", budget=1)[1], [193])
        self.assertEqual(run_case("back", "retime", budget=1)[0][0], 1)
        self.assertEqual(run_case("back", "allowlast", budget=1)[0][0], 0)

    def test_same_second_chain_and_reverse_delivery(self):
        a, b = r.series("tie", 192)
        self.assertEqual(a.read, b.read)
        self.assertEqual(run_case("tie", "retime")[1], [193])
        self.assertEqual(
            run_case("tie", "slow", arrivals=[(16, b), (17, a), (18, a)])[1][0], 397
        )
        self.assertEqual(
            run_case("tie", "revision", arrivals=[(16, b), (17, a)])[1], [193]
        )

    def test_ttl_and_equality(self):
        e = r.series("moved", 192)[0]
        self.assertTrue(r.accept("retime", e, e.read + 59, 600, 0, 0, 0, 2))
        self.assertFalse(r.accept("retime", e, e.read + 60, 600, 0, 0, 0, 2))
        self.assertFalse(r.accept("retime", e, 17, 600, e.read, 0, 0, 2))
        self.assertFalse(r.accept("retime", e, 17, 590, 0, 0, 0, 2))

    def test_grace_needs_two_and_open_window(self):
        e = r.series("tight", 192)[0]
        for now in (192, 194):
            self.assertTrue(r.accept("late2", e, now, 600, 0, 0, 0, 2))
            self.assertFalse(r.accept("late2", e, now, 600, 0, 0, 0, 1))
        self.assertFalse(r.accept("late2", e, 195, 600, 0, 0, 0, 2))
        self.assertEqual(
            run_case("tight", "late2", duration=8, arrivals=[(194, e)])[0][0], 1
        )
        self.assertEqual(
            run_case("tight", "late2", duration=7, arrivals=[(194, e)])[0][:3],
            (0, 1, 1),
        )

    def test_grant_spacing_can_push_past_deadline(self):
        result, reads = run_case("zigzag", "slow")
        self.assertEqual(reads, [193, 223])
        self.assertEqual(result[:3], (0, 2, 1))

    def test_public_recheck_learns_only_what_was_known_then(self):
        a = run_case("middle", "slow")
        b = run_case("twice", "slow")
        self.assertEqual(a[1], b[1])
        self.assertEqual(b[1], [193, 397])
        self.assertEqual((a[0][0], b[0][0]), (1, 0))
        self.assertEqual(run_case("twice", "protected")[1], [193, 601])
        self.assertEqual(run_case("middle", "protected")[0][0], 0)

    def test_cancel_and_resume(self):
        self.assertEqual(run_case("cancel", "revision")[1], [])
        self.assertEqual(run_case("resume", "chain")[1], [])
        self.assertEqual(run_case("resume", "revision")[1], [601])
        self.assertEqual(
            run_case(
                "resume", "revision", arrivals=[(172, r.series("resume", 192)[1])]
            )[1],
            [],
        )

    def test_activation_can_save_original_and_still_lose_against_sleeping(self):
        self.assertEqual(run_case("moved", "agenda", active=True)[1], [194])
        self.assertEqual(run_case("twice", "slowbase", active=True)[0][0], 1)
        self.assertEqual(run_case("twice", "slow", active=True)[0][0], 0)

    def test_single_read_boundary_from_opposing_outcomes(self):
        f = Fraction(1, 2)
        a = Fraction(1, 2)
        diffs = []
        for duration in (30, 540):
            for active in (False, True):
                diffs.append(
                    run_case(
                        "moved", "allowlast", duration=duration, budget=1, active=active
                    )[0][0]
                    - run_case(
                        "moved", "agenda", duration=duration, budget=1, active=active
                    )[0][0]
                )
        self.assertEqual(Fraction(sum(diffs), 4), (1 - f) * (1 - a))
        self.assertEqual(r.retained_threshold(f, a), Fraction(4, 5))
        self.assertEqual(r.retained_threshold(1, 0), 1)


class ProductCheck(unittest.TestCase):
    def test_first_wake_against_host_in_memory(self):
        # Exercise the actual receive function without an account, a store, or a file.
        epoch = 1900000000
        key = {"origin": host.c.LAB, "secret": "a" * 64}
        for method, remaining, delay in (
            ("retime", 1, 2),
            ("retime", 2, 2),
            ("allowlast", 1, 2),
            ("late2", 2, 12),
            ("late2", 2, 13),
        ):
            e = r.series("tight", 192)[0]
            arrival = e.read + delay
            raw = host.c.compact(
                {
                    "action": host.ACTION,
                    "arg": {
                        "product": 11,
                        "sku": "LEAD-B",
                        "previous": epoch + 600,
                        "check_at": epoch + 192,
                        "read": epoch + e.read,
                    },
                }
            )
            signature = base64.b64encode(
                hmac.digest(key["secret"].encode(), raw, "sha256")
            ).decode()
            p = {
                "origin": host.c.LAB,
                "until": epoch + 3000,
                "shipping": 2500,
                "item": [11, "LEAD-B", 100000],
                "interval": 30,
                "cadence": 300,
                "budget": 1,
                "reads": 1 + remaining,
            }
            t = epoch * 1000
            state = {
                "policy": p,
                "next": host.a.plan(p, t, 1, epoch + 600),
                "reads": 1,
                "regular": True,
                "sent": False,
                "last": 0,
                "created": t,
                "clock": t,
                "scanned": t,
                "retime": {
                    "pin": host.pin(key, p),
                    "base": epoch + 600,
                    "version": 1,
                    "read": 0,
                    "last": method == "allowlast",
                    "late": method == "late2",
                },
            }
            with (
                patch.object(host, "credential", return_value=key),
                patch.object(
                    host.memory, "exclusive", side_effect=lambda _: nullcontext()
                ),
                patch.object(host.memory, "save"),
                patch.object(host.a, "state", return_value=state),
                patch.object(host.c, "millis", return_value=(epoch + arrival) * 1000),
            ):
                response = host.receive(Path("unused"), None, raw, signature)
            sim = run_case("tight", method, budget=remaining, arrivals=[(arrival, e)])
            self.assertEqual(response["next"], t + 1000 * sim[1][0])


class Captures(unittest.TestCase):
    def test_pairing_and_holdout(self):
        data = json.loads(r.OUT.read_bytes())
        r.verify(data)
        self.assertEqual(data["source"]["counts"]["usable"], 0)
        self.assertFalse(set(r.TRAIN) & set(r.TEST))
        self.assertEqual(r.boundary(data["results"], False, "slow"), "43/88")
        for f in r.FAMILIES:
            e = r.series(f, 192)
            self.assertEqual(sum(w for _, w in r.arrangements(e, False)), 125)

    def test_broken_denominators(self):
        data = json.loads(r.OUT.read_bytes())
        data["results"][0]["family"]["moved"]["old"][0] += 1
        with self.assertRaises(ValueError):
            r.verify(data)
