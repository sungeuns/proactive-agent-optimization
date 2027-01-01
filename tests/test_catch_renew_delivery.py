"""Public-price handoff to a private watch. Synthetic clock, carts and local receipts."""

import json
import stat
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

from tests.test_catch_renew import FIRST, LAST, STORE, Fixture, cart, renew
from tools import offerwatch_renew_calendar as calendar
from tools import offerwatch_renew_delivery as d

REJECT = (ValueError, TypeError, KeyError)


def packet(read, prior=14000, *, discounted=(), regular=120000):
    """Create an actual seller export. Never include the private set of watched SKUs."""
    lines = [calendar.HEADER]
    for sku, _ in read.scope:
        unit = 95000 if sku in discounted else regular
        lines.append(f"{sku},{prior},{prior + 20},{regular},{unit}")
    for product in json.loads(read.raw):
        prices = product["prices"]
        lines.append(
            f"{product['sku']},{read.requested_ms},{read.observed_ms},"
            f"{prices['regular_price']},{prices['price']}"
        )
    return calendar.pack(("\n".join(lines) + "\n").encode())


class Handoff(Fixture):
    def setUp(self):
        super().setUp()
        for product in self.products:
            product["extensions"].pop(renew.EXT)
        self.first = self.fetch()
        self.latest = self.fetch(LAST)
        self.data = packet(self.first)
        self.more = packet(self.latest)


class PublicBinding(Handoff):
    def test_add_only_verified_prices_keep_request_and_identity(self):
        before = self.first.raw
        linked = d.bind(self.first, self.data, **self.live)
        self.assertEqual(self.first.raw, before)
        self.assertEqual(replace(linked, raw=before), self.first)
        products = json.loads(linked.raw)
        for x, y in zip(products, json.loads(before), strict=True):
            proof = x["extensions"].pop(renew.EXT)
            self.assertEqual(
                proof, {"id": x["id"], "from_ms": 14000, "to_ms": 14020, "unit": 120000}
            )
            self.assertEqual(x, y)
        self.assertEqual(self.approved.keys(), {x["sku"] for x in products})
        self.assertNotIn(b"registered", self.data)
        self.assertNotIn(b"cap", self.data)

    def test_match_existing_record_or_reject_conflict(self):
        linked = d.bind(self.first, self.data, **self.live)
        again = d.bind(linked, self.data, **self.live)
        self.assertEqual(json.loads(again.raw), json.loads(linked.raw))
        for different in (
            packet(self.first, 13000),
            packet(self.first, regular=130000),
            packet(self.first, discounted=["A"]),
        ):
            with self.assertRaises(REJECT):
                d.bind(linked, different, **self.live)

    def test_packet_cannot_change_current_quote_scope_order_or_clock(self):
        bad = []
        for index, value in ((0, 19999), (1, 20021), (1, True)):
            x = json.loads(self.data)
            x[index] = value
            bad.append(x)
        for index, value in (
            (0, "0"),
            (1, 121000),
            (2, 95100),
            (3, 1),
            (4, FIRST),
            (5, False),
        ):
            x = json.loads(self.data)
            x[2][0][index] = value
            bad.append(x)
        a, b, rows = json.loads(self.data)
        for replacement in (
            rows[:-1],
            rows[::-1],
            [rows[0]] + rows,
            rows + [["D", 120000, 95000]],
        ):
            bad.append([a, b, replacement])
        for invalid in bad:
            with self.subTest(invalid=invalid), self.assertRaises(REJECT):
                d.bind(
                    self.first,
                    json.dumps(invalid, separators=(",", ":")).encode(),
                    **self.live,
                )
        for context in (
            {"store": "other"},
            {"origin_current": False},
            {"origin_current": 1},
        ):
            with self.assertRaises(REJECT):
                d.bind(self.first, self.data, **(self.live | context))

    def test_empty_evidence_means_no_candidate(self):
        linked = d.bind(
            self.first, packet(self.first, discounted=self.approved), **self.live
        )
        result = renew.select(linked, **self.opts, **self.live, now_ms=FIRST + 20)
        self.assertEqual(result["check"], [])
        self.assertEqual(result["deferred"], [])

    def test_observation_length_limit_applies_after_csv_import(self):
        first, last, rows = json.loads(self.data)
        for width in (1000, 1001):
            rows[0][4] = rows[0][3] + width
            data = json.dumps([first, last, rows], separators=(",", ":")).encode()
            self.assertIn("A", calendar.inspect(data, 5000, FIRST)["check"])
            if width == 1000:
                d.bind(self.first, data, **self.live)
            else:
                with self.assertRaises(ValueError):
                    d.bind(self.first, data, **self.live)

    def test_unobserved_product_in_the_same_group_fails_closed(self):
        self.products[2]["is_in_stock"] = False
        unavailable = self.fetch()
        self.assertIsNotNone(unavailable)
        with self.assertRaises(ValueError):
            d.bind(unavailable, self.data, **self.live)


class PrivateWatch(Handoff):
    def setUp(self):
        super().setUp()
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "watch.db"
        self.stamp = 18000
        self.base = {"store": STORE, "scope": "fixture", "clock": lambda: self.stamp}
        self.grant = self.base | {"consent": True}
        self.options = self.grant | {"kr_single": True, "origin_current": True}

    def start(self, **changes):
        args = self.grant | {
            "kr_single": True,
            "approved": self.approved,
            "watches": {"A": self.watches["A"]},
            "until_ms": 34000,
        }
        return d.open_watch(self.path, **(args | changes))

    def claim(self, first=None, data=None, limit=1, **changes):
        first = self.first if first is None else first
        data = self.data if data is None else data
        return d.claim(self.path, first, data, limit=limit, **(self.options | changes))

    def reserve(self):
        self.start()
        self.stamp = FIRST + 25
        row = self.claim()
        self.assertEqual(row["check"], ["A"])
        self.assertTrue(row["ticket"])
        return row["ticket"]

    def arm(self, ticket, **changes):
        args = self.options | {"ticket": ticket, "entries": {"A": cart("A")}}
        return d.arm(
            self.path, self.first, self.data, self.latest, self.more, **(args | changes)
        )

    def approved_ticket(self):
        ticket = self.reserve()
        self.stamp = LAST + 25
        decision = self.arm(ticket)["A"]
        self.assertEqual((decision["status"], decision["total"]), ("matched", 99000))
        self.assertLess(self.stamp, decision["start_before_ms"])
        return ticket

    def once(self, ticket, sku="A", **changes):
        return d.once(self.path, ticket=ticket, sku=sku, **(self.grant | changes))

    def finish(self, ticket, **changes):
        row = {"first_ms": 20400, "last_ms": 23400, "clear_ms": 23410, "total": 99000}
        args = self.grant | {"ticket": ticket, "receipts": {"A": row}}
        return d.finish(self.path, **(args | changes))

    def revisit(self, at=24000, prior=14000):
        now = self.fetch(at=at)
        self.stamp = now.observed_ms
        return self.claim(now, packet(now, prior))

    def race(self, action):
        barrier = Barrier(2, timeout=5)

        def contender():
            barrier.wait()
            try:
                return [action()]
            except ValueError:
                return []

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(contender) for _ in range(2)]
            results = [v for task in futures for v in task.result(timeout=10)]
        self.assertEqual(len(results), 1)
        return results[0]


class RestartAndDeduplication(PrivateWatch):
    def test_pending_status_and_release_without_external_actions(self):
        ticket = self.reserve()
        expected = {"confirmed": 0, "blocked": 0, "pending": True}
        self.assertEqual(d.status(self.path, **self.base), expected)
        with self.assertRaises(REJECT):
            self.once(ticket)
        with self.assertRaises(REJECT):
            self.finish(ticket)
        self.assertEqual(
            self.finish(ticket, receipts={}), expected | {"pending": False}
        )
        self.assertEqual(self.claim()["check"], ["A"])

    def test_atomic_mixed_results_and_no_reuse_of_old_ticket(self):
        self.start(watches=self.watches)
        self.stamp = FIRST + 25
        ticket = self.claim(limit=2)["ticket"]
        self.stamp = LAST + 25
        self.arm(ticket, entries={sku: cart(sku) for sku in ("A", "B")})
        self.once(ticket, "A")
        self.once(ticket, "B")
        self.stamp = 23420
        bad = {"first_ms": 20400, "last_ms": 23400, "clear_ms": 23410, "total": 96000}
        with self.assertRaises(ValueError):
            self.finish(ticket, receipts={"B": bad})
        self.assertEqual(
            d.status(self.path, **self.base),
            {"confirmed": 0, "blocked": 0, "pending": True},
        )
        self.assertEqual(
            self.finish(ticket, receipts={"B": bad | {"total": 99000}}),
            {"confirmed": 1, "blocked": 1, "pending": False},
        )
        self.assertEqual(self.revisit(prior=23500)["check"], ["B"])
        with self.assertRaises(ValueError):
            self.finish(ticket, receipts={})

    def test_exact_same_offer_can_return_after_another_normal(self):
        ticket = self.approved_ticket()
        self.assertIs(self.once(ticket), True)
        self.stamp = 23420
        self.finish(ticket)
        # The private record must outlive the first watcher process.
        script = """
import sys
from pathlib import Path
from tests.test_catch_renew_delivery import PrivateWatch
x=PrivateWatch()
x.setUp()
try:
    x.path=Path(sys.argv[1])
    assert x.revisit()['check']==[]
    assert x.revisit(24200,prior=20400)['check']==[]
    x.products[0]['extensions']['offerwatch_notice']['start']=12
    assert x.revisit(24400)['check']==[]
    x.products[0]['extensions']['offerwatch_notice']['start']=10
    assert x.revisit(25000,prior=24600)['check']==['A']
finally:
    x.doCleanups()
"""
        subprocess.run(
            [sys.executable, "-B", "-c", script, str(self.path)],
            cwd=Path(__file__).resolve().parents[1],
            check=True,
            timeout=10,
        )
        self.stamp = 25100
        self.assertTrue(d.status(self.path, **self.base)["pending"])

    def test_private_cutoffs_caps_and_limit_do_not_change_seller_bytes(self):
        first_watch = self.watches["A"]
        original = self.data
        for index, (changes, expected) in enumerate(
            (
                ({"registered_ms": 14000}, ["B"]),
                ({"registered_ms": 14010}, ["B"]),
                ({"registered_ms": 13999}, ["A", "B"]),
                ({"last_shown_ms": 14001}, ["B"]),
                ({"cap": 98999}, ["B"]),
            )
        ):
            self.path = self.path.with_name(f"{index}.db")
            self.stamp = 18000
            self.start(watches=self.watches | {"A": first_watch | changes})
            self.stamp = 20030
            choice = self.claim(limit=1)
            self.assertEqual(choice["check"], expected[:1])
            self.assertEqual(choice["deferred"], expected[1:])
            self.assertEqual(original, self.data)
            self.assertNotIn("C", choice["check"] + choice["deferred"])

    def test_abandoned_before_issue_is_retryable(self):
        ticket = self.approved_ticket()
        self.stamp = 23420
        self.finish(ticket, receipts={})
        self.assertEqual(self.revisit()["check"], ["A"])

    def test_missing_display_proof_quarantines_only_attempted_sku(self):
        self.start(watches=self.watches)
        self.stamp = FIRST + 25
        row = self.claim(limit=2)
        self.assertEqual(row["check"], ["A", "B"])
        self.stamp = LAST + 25
        ticket = row["ticket"]
        self.arm(ticket, entries={s: cart(s) for s in ("A", "B")})
        self.once(ticket)
        self.stamp = 23420
        self.finish(ticket, receipts={})
        self.assertEqual(self.revisit(prior=23500)["check"], ["B"])

    def test_crash_between_issue_and_receipt_never_rearms(self):
        ticket = self.approved_ticket()
        self.once(ticket)
        self.stamp = 20400
        with self.assertRaises(ValueError):
            self.once(ticket)
        with self.assertRaises(ValueError):
            self.revisit()
        with self.assertRaises((FileExistsError, ValueError)):
            self.start()
        self.assertTrue(d.status(self.path, **self.base)["pending"])

    def test_invalid_receipts_never_count_as_shown(self):
        ticket = self.approved_ticket()
        self.once(ticket)
        self.stamp = 23420
        good = {"first_ms": 20400, "last_ms": 23400, "clear_ms": 23410, "total": 99000}
        for change in (
            {"first_ms": 20300},
            {"last_ms": 23399},
            {"clear_ms": 23399},
            {"clear_ms": 23421},
            {"total": 95000},
            {"total": True},
            {"extra": 1},
        ):
            with self.subTest(change=change), self.assertRaises(REJECT):
                self.finish(ticket, receipts={"A": good | change})
        with self.assertRaises(REJECT):
            self.finish(ticket, receipts={"B": good})
        self.finish(ticket)
        with self.assertRaises(ValueError):
            self.finish(ticket)
        self.assertEqual(self.revisit()["check"], [])


class IdentityAndTiming(PrivateWatch):
    def test_first_deadline_crossed_before_claim_uses_reserved_next_product(self):
        self.products[0]["extensions"]["offerwatch_notice"]["end"] = 25
        self.first = self.fetch(20800)
        self.data = packet(self.first)
        self.latest = self.fetch(21200)
        self.more = packet(self.latest)
        self.start(watches=self.watches)
        self.stamp = 21001
        choice = self.claim(limit=1)
        self.assertEqual(choice["check"], ["B"])
        self.stamp = 21230
        ticket = choice["ticket"]
        with self.assertRaises(ValueError):
            self.arm(ticket)
        bill = cart("B")
        bill["bill"]["checked_ms"] = 21110
        self.assertEqual(
            self.arm(ticket, entries={"B": bill})["B"]["status"], "matched"
        )
        self.assertTrue(self.once(ticket, "B"))

    def test_reject_future_or_invalid_registration(self):
        for i, options in enumerate(
            (
                {"consent": 0},
                {"kr_single": False},
                {"until_ms": 18000},
                {"watches": {"A": self.watches["A"] | {"registered_ms": 18001}}},
                {"watches": {"A": self.watches["A"] | {"last_shown_ms": 18001}}},
                {"watches": {"A": self.watches["A"] | {"last_shown_ms": 4000}}},
                {"watches": {"D": self.watches["A"]}},
            )
        ):
            self.path = self.path.with_name(f"bad{i}.db")
            with self.subTest(options=options), self.assertRaises(REJECT):
                self.start(**options)
            self.assertFalse(self.path.exists())
            self.assertFalse(self.start()["pending"])

    def test_valid_registration_does_not_replace_an_existing_empty_file(self):
        self.path.touch(mode=0o600)
        with self.assertRaises(FileExistsError):
            self.start()
        self.assertEqual(self.path.read_bytes(), b"")

    def test_claim_uses_private_approved_ids_not_just_matching_sku_names(self):
        self.start(approved=self.approved | {"A": 100})
        self.stamp = FIRST + 30
        with self.assertRaises(ValueError):
            self.claim()
        self.assertFalse(d.status(self.path, **self.base)["pending"])

    def test_replacing_first_read_or_packet_before_cart_review(self):
        ticket = self.reserve()
        self.stamp = LAST + 25
        original = self.data
        self.data = packet(self.first, prior=15000)
        with self.assertRaises(ValueError):
            self.arm(ticket)
        self.data = original
        read = self.first
        self.first = self.fetch()
        self.assertNotEqual(read.raw, self.first.raw)
        with self.assertRaises(ValueError):
            self.arm(ticket)
        self.first = read
        self.assertEqual(self.arm(ticket)["A"]["status"], "matched")

    def test_arm_must_complete_within_first_read_budget(self):
        ticket = self.reserve()
        self.stamp = FIRST + 1001
        with self.assertRaises(ValueError):
            self.arm(ticket)
        self.assertTrue(d.status(self.path, **self.base)["pending"])

    def test_arm_forbids_preclaim_quote_even_after_first_read(self):
        ticket = self.reserve()
        self.stamp = LAST + 25
        early = cart("A")
        early["bill"]["checked_ms"] = FIRST + 21
        self.assertEqual(
            self.arm(ticket, entries={"A": early}), {"A": {"status": "hold"}}
        )
        with self.assertRaises(REJECT):
            self.once(ticket)

    def test_authentication_scope_deadline_bounds_the_display(self):
        self.start(until_ms=24800)
        self.stamp = FIRST + 25
        ticket = self.claim()["ticket"]
        self.stamp = LAST + 25
        decision = self.arm(ticket)["A"]
        self.assertEqual(decision["remove_by_ms"], 24800)
        self.assertEqual(decision["start_before_ms"], 24800 - d.DISPLAY)
        self.stamp = decision["start_before_ms"] - 1
        self.assertTrue(self.once(ticket))

    def test_sqlite_serializes_four_distinct_operations(self):
        self.start()
        self.stamp = FIRST + 25
        ticket = self.race(self.claim)["ticket"]
        self.stamp = LAST + 25
        out = self.race(lambda: self.arm(ticket))
        self.assertEqual(out["A"]["status"], "matched")
        self.assertIs(self.race(lambda: self.once(ticket)), True)
        self.stamp = 23420
        self.race(lambda: self.finish(ticket))
        self.assertEqual(self.revisit()["check"], [])

    def test_private_location_and_identity(self):
        self.start()
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        for key in ("store", "scope"):
            with self.assertRaises(ValueError):
                d.status(self.path, **(self.base | {key: "other"}))
        link = self.path.with_suffix(".link")
        link.symlink_to(self.path)
        with self.assertRaises(ValueError):
            d.status(link, **self.base)
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):
            d.status(self.path, **self.base)

    def test_permission_must_still_exist_at_issue(self):
        ticket = self.approved_ticket()
        for change in (
            {"consent": False},
            {"consent": 1},
            {"sku": "B"},
            {"scope": "elsewhere"},
        ):
            with self.subTest(change=change), self.assertRaises(REJECT):
                self.once(ticket, **change)
        self.assertTrue(self.once(ticket))

    def test_cancellation_irreversible_for_open_ticket(self):
        ticket = self.approved_ticket()
        d.cancel(self.path, **self.base)
        with self.assertRaises((ValueError, OSError)):
            self.once(ticket)
        with self.assertRaises((ValueError, OSError)):
            self.revisit()

    def test_rejected_reads_do_not_reserve_the_watch(self):
        self.start()
        self.stamp = FIRST + 25
        for change in (
            {"consent": False},
            {"kr_single": False},
            {"origin_current": False},
            {"limit": True},
        ):
            with self.subTest(change=change), self.assertRaises(REJECT):
                self.claim(**change)
        with self.assertRaises(REJECT):
            self.claim(data=self.more)
        self.assertEqual(self.claim()["check"], ["A"])

    def test_clock_cannot_rewind_past_a_confirmed_transaction(self):
        ticket = self.approved_ticket()
        self.stamp -= 1
        with self.assertRaises(ValueError):
            self.once(ticket)
        self.stamp = 34000
        with self.assertRaises(ValueError):
            self.once(ticket)

    def test_expired_start_guard(self):
        ticket = self.reserve()
        self.stamp = LAST + 25
        self.stamp = self.arm(ticket)["A"]["start_before_ms"]
        try:
            result = self.once(ticket)
        except ValueError:
            return
        self.assertIs(result, False)

    def test_failed_or_outdated_cart_blocks_delivery(self):
        ticket = self.reserve()
        self.stamp = LAST + 25
        old = cart("A")
        old["bill"]["checked_ms"] = FIRST + 19
        with self.assertRaises(REJECT):
            self.arm(ticket, consent=False)
        result = self.arm(ticket, entries={"A": old})
        self.assertNotEqual(result["A"]["status"], "matched")
        with self.assertRaises(REJECT):
            self.once(ticket)

    def test_changed_public_record_cannot_reuse_original_approval(self):
        ticket = self.reserve()
        self.stamp = LAST + 25
        self.more = packet(self.latest, 15000)
        result = self.arm(ticket)
        self.assertEqual(result["A"]["status"], "hold")
        with self.assertRaises(REJECT):
            self.once(ticket)

    def test_new_shipping_terms_after_checkout(self):
        ticket = self.reserve()
        self.products[0]["extensions"]["offerwatch_fare"]["kr_guest"] = 0
        self.latest = self.fetch(LAST)
        self.stamp = LAST + 25
        decision = self.arm(ticket)
        self.assertNotEqual(decision["A"]["status"], "matched")
        with self.assertRaises(REJECT):
            self.once(ticket)
