"""Private device ledger. All HTTP, cart and display events are local test inputs."""

import json
import stat
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

from tools import offerwatch_catch_seen as seen

SAMPLE = Path(__file__).resolve().parents[1] / "results/measured/catch-echo-start.json"


class Watch(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "private.sqlite"
        doc = json.loads(SAMPLE.read_bytes())
        self.ms = doc["t"] + 1000
        self.expires = self.ms + 120000
        self.ids = doc["ids"]
        self.names = sorted(self.ids)[:3]
        self.samples = doc["entries"]
        # Reuse the measured public structure. Extend the synthetic offers to allow
        # several complete display cycles without sleeping or querying a store.
        self.products = {p["sku"]: p for p in json.loads(doc["last"]["raw"])}
        for item in self.products.values():
            item["extensions"]["offerwatch_notice"]["end"] = self.expires // 1000
        self.base = {"store": "lab", "scope": "test", "clock": lambda: self.ms}
        self.ok = self.base | {
            "consent": True,
            "origin_current": True,
            "kr_single": True,
        }

    def watch(self, **changes):
        args = self.base | {
            "approved": self.ids,
            "watches": self.names,
            "cap": 100000,
            "until_ms": self.expires,
            "budget": 20,
            "consent": True,
            "kr_single": True,
            "retry_missed": True,
        }
        return seen.open_watch(self.path, **(args | changes))

    def read(self):
        def fetch(path, headers, deadline):
            rows = deepcopy(list(self.products.values()))
            for p in rows:
                p["extensions"]["offerwatch_echo"] = {
                    "check": headers[seen.echo.HEADER]
                }
            return seen.echo.Response(
                "lab", path, 200, "private, no-store", None, json.dumps(rows).encode()
            )

        page = seen.echo.read(
            store="lab",
            approved=self.ids,
            fetch=fetch,
            consent=lambda: True,
            until_ms=self.ms + 500,
            clock=self.base["clock"],
        )
        self.assertIsNotNone(page)
        return page

    def status(self):
        return seen.status(self.path, **self.base)

    def claim(self, limit=100, page=None, **changes):
        return seen.claim(
            self.path,
            self.read() if page is None else page,
            limit=limit,
            **(self.ok | changes),
        )

    def entry(self, sku):
        e = deepcopy(self.samples[sku])
        p = self.products[sku]
        unit = int(p["prices"]["price"])
        fee = p["extensions"]["offerwatch_fare"]["kr_guest"]
        e["bill"].update(checked_ms=self.ms, unit=unit, fee=fee, total=unit + fee)
        e["verified"].update(total=unit + fee, until_ms=self.ms + 6000)
        e["guard"]["until_ms"] = self.ms + 6000
        return e

    def arm(self, claim, entries=None, **changes):
        if entries is None:
            entries = {s: self.entry(s) for s in claim["check"]}
        self.ms += 10
        return seen.arm(
            self.path,
            self.read(),
            ticket=claim["ticket"],
            entries=entries,
            **(self.ok | changes),
        )

    def visible(self, decision):
        return {
            "status": "visible",
            "total": decision["total"],
            "first_ms": self.ms,
            "last_ms": self.ms + 3000,
            "clear_ms": self.ms + 3001,
        }

    def finish(self, claim, outcomes, **changes):
        return seen.finish(
            self.path,
            ticket=claim["ticket"],
            outcomes=outcomes,
            **(self.base | {"consent": True} | changes),
        )

    def display(self):
        claim = self.claim()
        self.assertTrue(claim["check"])
        decisions = self.arm(claim)
        outcomes = {s: self.visible(row) for s, row in decisions.items()}
        self.ms += 3100
        return self.finish(claim, outcomes)


class Registration(Watch):
    def test_scope_and_limits(self):
        for invalid in (
            {"budget": 0},
            {"budget": 201},
            {"budget": True},
            {"kr_single": 1},
            {"consent": False},
            {"retry_missed": 1},
            {"cap": 0},
            {"watches": []},
            {"watches": ["unknown"]},
            {"watches": [self.names[0]] * 2},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.watch(**invalid)
            self.assertFalse(self.path.exists())
        initial = self.watch(budget=200)
        self.assertEqual(
            initial, {"remaining": 200, "visible": 0, "blocked": 0, "pending": False}
        )
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        with self.assertRaises(FileExistsError):
            self.watch()
        self.assertEqual(initial, self.status())

    def test_private_directory_and_file_are_required(self):
        self.path.parent.chmod(0o755)
        with self.assertRaises(ValueError):
            self.watch()
        self.path.parent.chmod(0o700)
        initial = self.watch()
        self.path.chmod(0o640)
        with self.assertRaises(ValueError):
            self.status()
        self.path.chmod(0o600)
        self.assertEqual(initial, self.status())

    def test_read_scope_identity_consent_and_time(self):
        initial = self.watch()
        page = self.read()
        for invalid in (
            {"store": "other"},
            {"scope": "other"},
            {"consent": 0},
            {"origin_current": False},
            {"kr_single": False},
            {"limit": True},
            {"limit": 101},
            {"limit": -1},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.claim(page=page, **invalid)
        for invalid in (
            replace(page, store="other"),
            replace(page, scope=page.scope[:-1]),
            replace(page, requested_ms=self.ms + 1),
            replace(page, observed_ms=self.ms + 1),
        ):
            with self.assertRaises(ValueError):
                self.claim(page=invalid)
        self.ms += 1001
        with self.assertRaises(ValueError):
            self.claim(page=page)
        self.assertEqual(initial, self.status())
        self.assertIsNone(self.claim(0)["ticket"])
        self.assertEqual(initial, self.status())

    def test_watch_deadline_and_exact_price_boundary(self):
        sku = self.names[0]
        self.watch(watches=[sku], cap=99000, until_ms=self.ms + 4500)
        claim = self.claim()
        self.assertEqual(claim["check"], [sku])
        before = self.ms
        decision = self.arm(claim)[sku]
        self.assertEqual(decision["remove_by_ms"], before + 4500)
        self.assertEqual(decision["start_before_ms"], before + 500)

    def test_skip_expensive_or_unknown_and_reserve_only_actual_slots(self):
        self.watch(budget=1, cap=98900)
        self.products[self.names[-1]]["extensions"].pop("offerwatch_fare")
        claim = self.claim()
        self.assertEqual(claim["check"], [self.names[1]])
        self.assertEqual(claim["remaining"], 0)
        self.finish(claim, {})
        self.assertIsNone(self.claim()["ticket"])

    def test_insufficient_time_does_not_consume_budget(self):
        initial = self.watch(until_ms=self.ms + seen.echo.fare.notice.batch.DISPLAY_MS)
        self.assertIsNone(self.claim()["ticket"])
        self.assertEqual(self.status(), initial)


class Ledger(Watch):
    def test_every_three_item_outcome_combination(self):
        # On identical offers the only candidates left should be proven misses
        # when and only when the user allowed retry.
        clock_start = self.ms
        for index, (allow, *labels) in enumerate(
            product((False, True), *[("visible", "missed", "unknown")] * 3)
        ):
            with self.subTest(allow=allow, outcomes=labels):
                self.ms = clock_start
                self.path = self.path.with_name(f"batch-{index}.sqlite")
                self.watch(budget=6, retry_missed=allow)
                claim = self.claim()
                decisions = self.arm(claim)
                outcomes = {}
                retry = []
                for name, label in zip(claim["check"], labels, strict=True):
                    if label == "visible":
                        outcomes[name] = self.visible(decisions[name])
                    elif label == "missed":
                        outcomes[name] = {
                            "status": "missed",
                            "withdrawn": True,
                            "cleared_ms": self.ms + 3010,
                        }
                        if allow:
                            retry.append(name)
                self.ms += 3100
                saved = self.finish(claim, outcomes)
                self.assertEqual(saved["visible"], labels.count("visible"))
                self.assertEqual(
                    saved["blocked"], 3 - len(retry) - labels.count("visible")
                )
                again = self.claim()
                self.assertEqual(again["check"], retry)
                self.assertEqual(again["remaining"], 3 - len(retry))
                self.assertEqual(again["ticket"] is not None, bool(retry))

    def test_pending_claim_survives_a_fresh_interpreter(self):
        self.watch()
        claim = self.claim()
        # The new process has neither the interrupted owner's ticket nor its Python state.
        script = (
            "import json, sys\n"
            "from tools import offerwatch_catch_seen as seen\n"
            "state=seen.status(sys.argv[1],store='lab',scope='test',clock=lambda:int(sys.argv[2]))\n"
            "print(json.dumps(state))\n"
        )
        result = subprocess.run(
            [sys.executable, "-B", "-c", script, str(self.path), str(self.ms)],
            cwd=SAMPLE.parents[2],
            capture_output=True,
            check=True,
            timeout=10,
        )
        state = json.loads(result.stdout)
        self.assertEqual(
            state, {"pending": True, "visible": 0, "blocked": 0, "remaining": 17}
        )
        self.assertNotIn(claim["ticket"].encode(), result.stdout)
        with self.assertRaises(ValueError):
            self.claim()

    def test_price_cycle_a_b_a_and_distinct_shipping_at_same_total(self):
        sku = self.names[0]
        self.watch(watches=[sku])
        product = self.products[sku]
        original = deepcopy(product)
        self.assertEqual(self.display()["visible"], 1)
        self.assertIsNone(self.claim()["ticket"])
        product["extensions"]["offerwatch_fare"]["kr_guest"] = 0
        self.assertEqual(self.display()["visible"], 2)
        self.products[sku] = deepcopy(original)
        self.assertIsNone(self.claim()["ticket"])
        self.products[sku]["prices"].update(price="94000", sale_price="94000")
        self.products[sku]["extensions"]["offerwatch_fare"]["kr_guest"] = 5000
        self.assertEqual(self.display()["visible"], 3)
        self.products[sku] = original
        self.assertIsNone(self.claim()["ticket"])
        self.assertEqual(self.status()["remaining"], 17)

    def test_new_campaign_at_same_price_is_eligible(self):
        sku = self.names[0]
        self.watch(watches=[sku])
        self.display()
        self.products[sku]["extensions"]["offerwatch_notice"]["end"] -= 1
        self.assertEqual(self.display()["visible"], 2)
        self.assertIsNone(self.claim()["ticket"])

    def test_missed_visible_and_unknown_have_different_futures(self):
        self.watch(budget=5)
        claim = self.claim()
        a, b, c = claim["check"]
        decisions = self.arm(claim)
        outcomes = {
            a: self.visible(decisions[a]),
            b: {"status": "missed", "withdrawn": True, "cleared_ms": self.ms + 3001},
        }
        self.ms += 3100
        result = self.finish(claim, outcomes)
        self.assertEqual(
            result, {"remaining": 2, "pending": False, "blocked": 1, "visible": 1}
        )
        self.products[c]["extensions"]["offerwatch_fare"]["kr_guest"] = 0
        retry = self.claim()
        self.assertEqual(retry["check"], [b])
        self.assertEqual(retry["remaining"], 1)
        with self.assertRaises(ValueError):
            self.finish(claim, outcomes)
        self.assertTrue(self.status()["pending"])

    def test_missed_does_not_override_retry_consent(self):
        self.watch(retry_missed=False)
        claim = self.claim()
        self.arm(claim)
        outcomes = {
            s: {"status": "missed", "withdrawn": True, "cleared_ms": self.ms}
            for s in claim["check"]
        }
        self.assertEqual(self.finish(claim, outcomes)["blocked"], 3)
        self.assertFalse(self.claim()["check"])

    def test_interrupted_before_arm_remains_pending(self):
        self.watch()
        claim = self.claim()
        self.assertTrue(self.status()["pending"])
        with self.assertRaises(ValueError):
            self.claim()
        self.assertEqual(self.finish(claim, {})["blocked"], 3)
        self.assertFalse(self.claim()["check"])

    def test_partial_arm_quarantines_omitted_names(self):
        self.watch()
        claim = self.claim()
        sku = claim["check"][0]
        armed = self.arm(claim, {sku: self.entry(sku)})
        self.assertEqual(set(armed), {sku})
        outcome = self.visible(armed[sku])
        self.ms += 3100
        result = self.finish(claim, {sku: outcome})
        self.assertEqual((result["visible"], result["blocked"]), (1, 2))

    def test_new_cart_must_follow_claim_and_still_match_terms(self):
        self.watch()
        claim = self.claim()
        a, b, c = claim["check"]
        entries = {s: self.entry(s) for s in claim["check"]}
        entries[a]["bill"]["checked_ms"] -= 1
        self.products[b]["extensions"]["offerwatch_notice"]["end"] -= 1
        self.products[c]["extensions"]["offerwatch_fare"]["kr_guest"] = 0
        result = self.arm(claim, entries)
        self.assertEqual(
            [result[s]["status"] for s in (a, b, c)], ["hold", "hold", "fare_changed"]
        )
        with self.assertRaises(ValueError):
            self.finish(
                claim,
                {a: {"status": "missed", "withdrawn": True, "cleared_ms": self.ms}},
            )
        self.assertEqual(self.finish(claim, {})["blocked"], 3)


class Lifecycle(Watch):
    def guard(self, claim, sku, **changes):
        return seen.guard(
            self.path,
            ticket=claim["ticket"],
            sku=sku,
            **(self.base | {"consent": True} | changes),
        )

    def test_only_the_matching_claim_can_be_armed_once(self):
        self.watch()
        claim = self.claim(1)
        sku = claim["check"][0]
        wrong = claim | {
            "ticket": "0" * 32 if claim["ticket"] != "0" * 32 else "1" * 32
        }
        outsider = claim["deferred"][0]
        with self.assertRaises(ValueError):
            self.arm(wrong)
        with self.assertRaises(ValueError):
            self.arm(claim, {outsider: self.entry(outsider)})
        with self.assertRaises(ValueError):
            self.guard(claim, sku)
        for field in ("consent", "origin_current", "kr_single"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.arm(claim, **{field: False})
        self.assertEqual(self.arm(claim)[sku]["status"], "matched")
        with self.assertRaises(ValueError):
            self.arm(claim)
        with self.assertRaises(ValueError):
            self.guard(claim, outsider)
        with self.assertRaises(ValueError):
            self.finish(wrong, {})
        self.assertTrue(self.guard(claim, sku))

    def test_live_veto_and_exclusive_start_limit(self):
        self.watch()
        claim = self.claim(1)
        sku = claim["check"][0]
        decision = self.arm(claim)[sku]
        with self.assertRaises(ValueError):
            self.guard(claim, sku, consent=False)
        self.ms = decision["start_before_ms"] - 1
        self.assertTrue(self.guard(claim, sku))
        self.ms += 1
        self.assertFalse(self.guard(claim, sku))
        self.finish(claim, {})
        with self.assertRaises(ValueError):
            self.guard(claim, sku)

    def test_bad_visible_evidence_rolls_back_entire_batch(self):
        self.watch()
        claim = self.claim(2)
        a, b = claim["check"]
        decisions = self.arm(claim)
        a_row, b_row = (self.visible(decisions[s]) for s in (a, b))
        armed = self.ms
        self.ms = decisions[b]["remove_by_ms"] + 1
        last_start = decisions[b]["start_before_ms"]
        invalid = (
            {"first_ms": armed - 1},
            {
                "first_ms": last_start,
                "last_ms": last_start + 3000,
                "clear_ms": last_start + 3001,
            },
            {"last_ms": armed + 2999},
            {"clear_ms": armed + 2999},
            {"clear_ms": decisions[b]["remove_by_ms"]},
            {"total": b_row["total"] + 1},
            {"total": True},
            {"extra": 0},
        )
        before = self.status()
        for change in invalid:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.finish(claim, {a: a_row, b: b_row | change})
            self.assertEqual(self.status(), before)
        result = self.finish(claim, {a: a_row, b: b_row})
        self.assertEqual((result["visible"], result["remaining"]), (2, 18))
        with self.assertRaises(ValueError):
            self.finish(claim, {a: a_row, b: b_row})
        self.assertEqual(self.status(), result)

    def test_missing_or_late_withdrawal_evidence_never_allows_retry(self):
        self.watch()
        claim = self.claim(1)
        sku = claim["check"][0]
        d = self.arm(claim)[sku]
        missed = {"status": "missed", "cleared_ms": self.ms, "withdrawn": True}
        for change in (
            {"withdrawn": False},
            {"withdrawn": 1},
            {"cleared_ms": self.ms - 1},
            {"cleared_ms": self.ms + 1},
            {"status": "sent"},
            {"extra": 0},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.finish(claim, {sku: missed | change})
        self.ms = d["remove_by_ms"]
        with self.assertRaises(ValueError):
            self.finish(claim, {sku: missed | {"cleared_ms": self.ms}})
        with self.assertRaises(ValueError):
            self.finish(claim, {sku: missed}, consent=False)
        self.assertEqual(self.finish(claim, {})["blocked"], 1)
        self.assertNotIn(sku, self.claim()["check"])

    def test_withdrawal_before_and_after_expiry(self):
        self.watch()
        claim = self.claim()
        sku = claim["check"][0]
        self.arm(claim)
        self.assertTrue(self.guard(claim, sku))
        with self.assertRaises(ValueError):
            seen.cancel(self.path, **(self.base | {"scope": "unrelated"}))
        self.assertTrue(self.guard(claim, sku))
        self.assertEqual(seen.cancel(self.path, **self.base), {"status": "cancelled"})
        for call in (
            lambda: self.guard(claim, sku),
            self.status,
            self.claim,
            lambda: self.finish(claim, {}),
        ):
            with self.assertRaises(ValueError):
                call()
        with self.assertRaises(FileExistsError):
            self.watch()
        self.path = self.path.with_name("expiry.sqlite")
        self.watch()
        self.ms = self.expires
        with self.assertRaises(ValueError):
            self.status()
        self.assertEqual(seen.cancel(self.path, **self.base), {"status": "cancelled"})

    def test_clock_rollback_blocks_reads_but_not_cancel(self):
        self.watch()
        self.ms += 100
        self.status()
        self.ms -= 1
        with self.assertRaises(ValueError):
            self.claim()
        self.assertEqual(seen.cancel(self.path, **self.base), {"status": "cancelled"})


class ConcurrentCalls(Watch):
    def race(self, action):
        # Separate sqlite connections inside the public API race for the same watch.
        ready = Barrier(2, timeout=5)

        def worker():
            ready.wait()
            try:
                return action()
            except ValueError:
                return None

        with ThreadPoolExecutor(max_workers=2) as executor:
            jobs = [executor.submit(worker) for _ in range(2)]
            results = [j.result(timeout=10) for j in jobs]
        winners = [r for r in results if r is not None]
        self.assertEqual(len(winners), 1)
        return winners[0]

    def test_only_one_concurrent_claim_arm_and_finish(self):
        self.watch(budget=3)
        page = self.read()
        claim = self.race(lambda: self.claim(1, page=page))
        self.assertEqual(self.status()["remaining"], 2)
        self.assertTrue(self.status()["pending"])
        sku = claim["check"][0]
        entry = self.entry(sku)
        self.ms += 10
        latest = self.read()
        decisions = self.race(
            lambda: seen.arm(
                self.path,
                latest,
                ticket=claim["ticket"],
                entries={sku: entry},
                **self.ok,
            )
        )
        row = self.visible(decisions[sku])
        self.ms += 3100
        result = self.race(lambda: self.finish(claim, {sku: row}))
        self.assertEqual(
            result, {"remaining": 2, "blocked": 0, "pending": False, "visible": 1}
        )
        next_claim = self.claim()
        self.assertNotIn(sku, next_claim["check"])
        self.assertEqual(next_claim["remaining"], 0)

    def test_late_failure_cannot_reopen_a_settled_claim(self):
        self.watch(budget=1, watches=self.names[:1])
        claim = self.claim()
        self.arm(claim)
        sku = claim["check"][0]
        missed = {sku: {"status": "missed", "withdrawn": True, "cleared_ms": self.ms}}
        self.finish(claim, {})
        with self.assertRaises(ValueError):
            self.finish(claim, missed)
        self.assertEqual(self.status()["blocked"], 1)
        self.assertIsNone(self.claim()["ticket"])
