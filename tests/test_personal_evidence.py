"""Reconstruct the paired 16-shopper experiment offline from the saved observations."""

import hashlib
import json
import re
import unittest
from copy import deepcopy
from datetime import datetime, timezone

from optional.woo import personal_reader, personal_trial
from optional.woo.screen import decode
from pilot.display import grade
from tools.sale_times import render as announcement
from tools.zone_offer import render as shipping

# Freeze the design independently of the experimenter's selection/eligibility code.
METHODS = (
    "individual",
    "shared",
    "forecast",
    "forecast_data",
    "current",
    "current_data",
)
PANEL = {
    "P01": ("KR", "save10", 90000),
    "P02": ("KR", "save10", 89999),
    "P03": ("JP", "save10", 105000),
    "P04": ("JP", "save10", 104999),
    "P05": ("KR", "none", 100000),
    "P06": ("KR", "none", 99999),
    "P07": ("JP", "none", 100000),
    "P08": ("JP", "none", 99999),
    "P09": ("KR", "one", 99999),
    "P10": ("KR", "one", 99998),
    "P11": ("JP", "one", 114999),
    "P12": ("JP", "one", 114998),
    "P13": ("KR", "save10", 120000),
    "P14": ("JP", "save10", 120000),
    "P15": ("JP", "save10", 90000),
    "P16": ("KR", "save10", 105000),
}
DISCOUNTS = {"none": 0, "save10": 10000, "one": 1}


def expected_cart(country, coupon, *, initial=False, flipped=False):
    price = 150000 if initial else 100000
    discount = DISCOUNTS[coupon]
    # Only a discounted sale cart in the post-coupon zone pays shipping.
    paid_zone = "KR" if flipped else "JP"
    fee = 15000 if not initial and discount and country == paid_zone else 0
    return {
        "status": "ready",
        "sku": "UTC",
        "currency": "KRW",
        "decimals": 0,
        "count": 1,
        "coupon_applied": coupon != "none",
        "shipping": fee,
        "discount": discount,
        "tax": 0,
        "total": price - discount + fee,
    }


def body(view, typed):
    page = shipping(view["terms"], typed=typed)
    note = announcement(
        {"sku": "UTC", "validFrom": view["when"]}, "markup" if typed else "plain"
    )
    return page.replace("</body>", note + "</body>")


class PersonalEvidence(unittest.TestCase):
    def check_public(self, t):
        case, method = t["spec"]
        base = t["base"]
        self.assertEqual(base, (t["enrolled"] // 1000 + 3) * 1000)
        self.assertLess(t["ready"], base)
        due = base + 4150
        self.assertEqual(t["reviewed"]["due"], due)
        first_cart = min(r["from"] for r in t["applied"].values())
        self.assertGreaterEqual(first_cart, due)

        # Each publication precedes its observed read. The final read is optional.
        stages = [
            (8, t["enrolled"], t["prime"], 0, t["ready"]),
            (4, base + 550, t["reviewed"]["reads"], base + 1500, t["withdrawal"]),
            (
                4,
                max(base + 2250, t["withdrawal"]),
                t["decision"]["reads"],
                due,
                first_cart,
            ),
        ]
        self.assertEqual(len(t["history"]), len(stages))
        prior = None
        typed = method.endswith("_data")
        scopes = set(PANEL) if method == "individual" else {"public"}
        for i, (offset, earliest, reads, wake, deadline) in enumerate(stages):
            event = t["history"][i]
            self.assertTrue(
                earliest <= event["from"] <= event["published"] < base + 4000
            )
            start = base // 1000 + offset
            self.assertEqual(
                event["saved"],
                {"sku": "UTC", "price": 100000, "first": start, "end": start + 5},
            )
            free_before = "JP" if i == 2 and case == "flip" else "KR"
            zones = {
                c: {"fee": 15000, "minimum": 100000, "before_coupon": c == free_before}
                for c in ("KR", "JP")
            }
            view = {
                "terms": {"sku": "UTC", "price": 100000, "stock": True, "zones": zones},
                "when": datetime.fromtimestamp(start, timezone.utc).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                ),
            }
            self.assertEqual(event["view"], view)
            if i == 2 and not method.startswith("current"):
                self.assertEqual(reads, {})
                continue
            self.assertEqual(set(reads), scopes)
            plain, structured = body(view, False), body(view, True)
            self.assertEqual(
                re.sub(r"<script[^>]*>.*?</script>\n?", "", structured), plain
            )
            raw = (structured if typed else plain).encode("utf8")
            tag = '"' + hashlib.sha256(raw).hexdigest() + '"'
            for r in reads.values():
                self.assertTrue(
                    max(wake, event["published"]) <= r["from"] <= r["to"] <= deadline
                )
                self.assertEqual(
                    r,
                    {
                        "from": r["from"],
                        "to": r["to"],
                        "url": "/offer" if typed else "/notice",
                        "prior": prior,
                        "tag": tag,
                        "view": view,
                        "status": 304 if prior == tag else 200,
                        "bytes": 0 if prior == tag else len(raw),
                    },
                )
            prior = tag

    def check_screen(self, screen, total, eligible, sent):
        self.assertEqual(screen["total"], total)
        self.assertIs(screen["eligible"], eligible)
        frames = decode(screen["frames"])
        self.assertLess(frames[0][0], 0)
        self.assertGreaterEqual(frames[-1][0], 9000)
        samples = []
        for when, value in frames:
            if value in ("blank", "unknown"):
                samples.append((when, value))
            else:
                self.assertIsNotNone(sent)
                self.assertGreaterEqual(when, sent)
                self.assertEqual(value, str(total))
                samples.append((when, "exact"))
        score = grade(
            samples=samples, start=4000, end=9000, eligible=eligible, max_gap=100
        )
        score["confirmed"] = (
            score["outcome"] == "hit" and score["coverage"] and not score["flags"]
        )
        self.assertEqual(screen["score"], score)

    def check_trial(self, t):
        case, method = t["spec"]
        base = t["base"]
        self.check_public(t)
        for field in ("initial", "screens", "audit"):
            self.assertEqual(set(t[field]), set(PANEL))
        profiles = dict(PANEL)
        if case == "sparse":
            for k, (country, coupon, _) in PANEL.items():
                if k not in ("P01", "P13", "P14"):
                    profiles[k] = (country, coupon, 80000)
        self.assertEqual(personal_reader.profiles(case == "sparse"), profiles)
        flipped = case == "flip"
        carts = {
            c + "." + n: expected_cart(c, n, flipped=flipped)
            for c in ("KR", "JP")
            for n in DISCOUNTS
        }
        self.assertEqual(set(t["oracle"]), set(carts))
        for label, expected in carts.items():
            ref = t["oracle"][label]
            self.assertEqual(ref["cart"], expected)
            self.assertTrue(base + 6500 <= ref["from"] <= ref["to"] < base + 9000)

        knows_change = flipped and method.startswith("current")
        estimates = {
            k: expected_cart(c, n, flipped=knows_change)["total"]
            for k, (c, n, _) in profiles.items()
            if k != "P13"
        }
        selected = [
            k
            for k, guess in estimates.items()
            if method in ("individual", "shared") or guess <= profiles[k][2]
        ]
        self.assertEqual(t["decision"]["estimates"], estimates)
        self.assertEqual(t["decision"]["selected"], selected)
        self.assertIn("P14", selected)
        self.assertEqual(set(t["applied"]), set(selected))
        for k, (country, coupon, limit) in profiles.items():
            initial = t["initial"][k]
            self.assertTrue(initial["from"] <= initial["to"] <= t["enrolled"])
            self.assertEqual(
                initial["cart"], expected_cart(country, coupon, initial=True)
            )
            self.assertGreater(initial["cart"]["total"], limit)

            cart = carts[country + "." + coupon]
            total = cart["total"]
            revoked = k in ("P13", "P14")
            eligible = not revoked and total <= limit
            recorded = eligible and k in selected
            status = "revoked" if revoked else ("complete" if recorded else "active")
            self.assertEqual(t["audit"][k], [status, int(recorded)])
            sent = None
            if k in selected:
                r = t["applied"][k]
                self.assertEqual(r["key"], k)
                self.assertEqual(r["cart"], cart)
                self.assertTrue(
                    base + 4150 <= r["from"] <= r["to"] <= r["at"] < base + 9000
                )
                self.assertLess(r["at"], (r["from"] // 1000 + 4) * 1000)
                if k == "P14":
                    self.assertTrue(r["to"] <= r["revoked"] <= r["at"])
                    self.assertEqual(r["decision"], "inactive")
                else:
                    self.assertIsNone(r["revoked"])
                    self.assertEqual(
                        r["decision"], "recorded" if recorded else "ineligible"
                    )
                if recorded:
                    self.assertEqual(r["delivered"], total)
                    self.assertTrue(r["at"] <= r["sent"] < base + 9000)
                    sent = r["sent"] - base
                else:
                    self.assertIsNone(r["delivered"])
                    self.assertIsNone(r["sent"])
            self.check_screen(t["screens"][k], total, eligible, sent)

    def test_saved_trials(self):
        report = json.loads(personal_trial.REPORT.read_bytes())
        self.assertEqual(report["orders"], 0)
        self.assertEqual(report["versions"]["timezone"], "Asia/Seoul")
        self.assertEqual(
            report["versions"]["woocommerce"], report["versions"]["db_schema"]
        )
        trials = report["trials"]
        expected = [
            [case, method]
            for case, shift in (("stable", 0), ("flip", 2), ("sparse", 4))
            for method in METHODS[shift:] + METHODS[:shift]
        ]
        self.assertEqual([t["spec"] for t in trials], expected)
        previous_end = 0
        for t in trials:
            with self.subTest(spec=t["spec"]):
                first = min(r["from"] for r in t["initial"].values())
                self.assertGreaterEqual(first, previous_end)
                self.check_trial(t)
                previous_end = t["base"] + 9500

    def test_reject_altered_inputs_decisions_and_screens(self):
        rows = {
            tuple(t["spec"]): t
            for t in json.loads(personal_trial.REPORT.read_bytes())["trials"]
        }
        stable = rows["stable", "current_data"]
        stale = rows["flip", "forecast"]
        for source, path, value in (
            (stable, ("history", 1, "saved", "first"), 0),
            (stable, ("prime", "public", "bytes"), 428),
            (stable, ("reviewed", "reads", "public", "prior"), None),
            (stable, ("reviewed", "due"), stable["base"] + 8150),
            (stable, ("decision", "reads", "public", "status"), 200),
            (stable, ("decision", "reads", "public", "from"), stable["base"] + 4149),
            (stable, ("decision", "reads", "public", "tag"), None),
            (stable, ("decision", "reads", "public", "bytes"), 1),
            (
                stable,
                ("decision", "selected"),
                [*stable["decision"]["selected"], "P13"],
            ),
            (stable, ("oracle", "KR.one", "cart", "discount"), 0),
            (stable, ("withdrawal",), stable["base"] + 4150),
            (stable, ("applied", "P03", "key"), "P01"),
            (stable, ("applied", "P14", "revoked"), 0),
            (stable, ("applied", "P14", "delivered"), 105000),
            (stable, ("audit", "P13"), ["active", 0]),
            (stable, ("screens", "P01", "frames", "states", 1, 1), "105000"),
            (stable, ("screens", "P01", "score", "confirmed"), None),
            (stale, ("decision", "estimates", "P01"), 105000),
            (stale, ("applied", "P01", "cart"), stable["applied"]["P01"]["cart"]),
            (stale, ("screens", "P15", "eligible"), False),
        ):
            row = deepcopy(source)
            node = row
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(AssertionError):
                self.check_trial(row)
