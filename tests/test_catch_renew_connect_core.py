"""Offline source, watch and private cart boundaries. No buyer or network calls."""

import io
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from tools import offerwatch_renew_connect as source
from tools import offerwatch_renew_connect_agent as agent
from tools import offerwatch_renew_connect_claim as guard
from tools import offerwatch_renew_connect_cli as cli
from tools import offerwatch_renew_connect_woo as woo

START = 1798761600
OPEN = "2027-01-01T00:00:00Z"
CLOSE = "2027-01-01T00:00:03Z"
SPAN = OPEN + "/" + CLOSE
HEADER = "id\tprice\tsale_price\tsale_price_effective_date\tavailability\tshipping\n"
ROW = f"MUG\t110000 KRW\t95000 KRW\t{SPAN}\tin_stock\tKR:::5000 KRW\n"
TERMS = (110000, 95000, START, START + 3, "in_stock", 5000)
KEY = agent.event_id("MUG", TERMS)


def data(obj):
    return json.dumps(obj).encode()


def krw(x):
    return {"amountMicros": str(x * 1000000), "currencyCode": "KRW"}


def merchant(**changes):
    return {
        "offerId": "MUG",
        "feedLabel": "KR",
        "contentLanguage": "ko",
        "productAttributes": {
            "availability": "IN_STOCK",
            "price": krw(110000),
            "salePrice": krw(95000),
            "salePriceEffectiveDate": {"startTime": OPEN, "endTime": CLOSE},
            "shipping": [{"country": "KR", "price": krw(5000)}],
            **changes,
        },
    }


def woo_csv(**changes):
    fields = {
        "ID": "3",
        "Type": "simple",
        "SKU": "MUG",
        "Published": "1",
        "Visibility in catalog": "visible",
        "Date sale price starts": "2027-01-01 9:00:00",
        "Date sale price ends": "2027-01-01 09:00:03",
        "Tax status": "none",
        "In stock?": "1",
        "Backorders allowed?": "0",
        "Sale price": "95000.00",
        "Regular price": "110000",
        "Shipping class": "",
        "Name": "unused",
        **changes,
    }
    return (",".join(fields) + "\r\n" + ",".join(fields.values()) + "\r\n").encode()


class ConnectInputs(unittest.TestCase):
    def test_consistent_signed_offsets_and_formats(self):
        bom = ("\ufeff" + HEADER + ROW).replace("\n", "\r\n")
        cols = (
            bom.replace("\t", ",")
            .replace("shipping", "shipping(country:price)")
            .replace("KR:::", "KR:")
        )
        cols = cols.replace(OPEN, "2027-01-01T09:00+0900").replace(
            CLOSE, "2026-12-31T19:00:03-05:00"
        )
        for raw in (
            bom.encode(),
            cols.encode(),
            data([merchant()]),
            woo.convert(woo_csv(), 5000),
        ):
            self.assertEqual(source.feed(raw), {"MUG": TERMS})

    def test_quoted_metadata_never_enters_the_product(self):
        raw = (
            HEADER.rstrip()
            + "\ttitle\n"
            + ROW.rstrip()
            + '\t"private ""title""\nsecond line"\n'
        )
        self.assertEqual(source.feed(raw.encode()), {"MUG": TERMS})
        with self.assertRaises(ValueError):
            source.inspect(raw[:-2].encode())

    def test_duplicate_ids_invalidate_every_copy_even_if_one_was_bad(self):
        first = ROW.replace("in_stock", "unknown")
        raw = (
            HEADER + first + ROW.replace("MUG", "Mug") + ROW + ROW.replace("MUG", "B")
        ).encode()
        products, errors = source.inspect(raw)
        self.assertEqual(products, {"B": TERMS})
        self.assertEqual(errors, {1: "duplicate", 2: "duplicate", 3: "duplicate"})
        with self.assertRaises(ValueError):
            source.feed(raw)

    def test_column_and_json_structural_failures(self):
        for raw in (
            b"",
            b"[]",
            b"[1]",
            b'[{"offerId":"x","offerId":"y"}]',
            b"[NaN]",
            b"\0",
            b"\xff",
            HEADER.encode(),
            (HEADER + ROW + "missing\n").encode(),
            (HEADER.replace("id", "id\tID") + ROW).encode(),
            (
                HEADER.replace("shipping", "shipping\tshipping(country:price)") + ROW
            ).encode(),
        ):
            with self.subTest(raw=raw[:24]), self.assertRaises(ValueError):
                source.inspect(raw)
        with patch.object(source, "MAX_ROWS", 1), self.assertRaises(ValueError):
            source.inspect((HEADER + ROW * 2).encode())
        with patch.object(source, "MAX_BYTES", 2), self.assertRaises(ValueError):
            source.inspect(data([merchant()]))

    def test_no_invented_window_or_shipping(self):
        no_dates = source.feed((HEADER + ROW.replace(SPAN, "")).encode())
        self.assertIsNone(no_dates["MUG"][2])
        self.assertFalse(agent.applicable(no_dates["MUG"], 200000))
        for field, changed, reason in [
            (SPAN, OPEN, "time"),
            (SPAN, CLOSE + "/" + OPEN, "time"),
            (SPAN, OPEN + "/" + OPEN, "time"),
            (OPEN, OPEN[:-1], "time"),
            (OPEN, OPEN[:-1] + "-00:00", "time"),
            (OPEN, OPEN[:-1] + ".5Z", "time"),
            (OPEN, "2027-02-29T00:00:00Z", "time"),
            ("95000 KRW", "", "time"),
            ("in_stock", "preorder", "stock"),
            ("95000", "110000", "price"),
            ("95000", "95000.01", "price"),
            ("110000", "999999999999", "price"),
            ("95000 KRW", "95000 USD", "price"),
            ("KR:::", "US:::", "fee"),
            ("5000 KRW\n", "-1 KRW\n", "fee"),
        ]:
            raw = (HEADER + ROW.replace(field, changed)).encode()
            with self.subTest(changed=changed):
                self.assertEqual(source.inspect(raw), ({}, {1: reason}))

    def test_google_currency_precision_and_missing_attributes(self):
        rates = merchant()["productAttributes"]["shipping"]
        for row in (
            merchant(price=krw(110000) | {"amountMicros": "110000000001"}),
            merchant(price=krw(110000) | {"amountMicros": True}),
            merchant(price=krw(110000) | {"currencyCode": "USD"}),
            merchant(shipping=[]),
            merchant(shipping=rates * 2),
            merchant(shipping=[rates[0] | {"country": "US"}]),
            merchant(salePriceEffectiveDate={"startTime": OPEN}),
            merchant(availability=None),
            merchant(salePrice=None),
            merchant(membershipPrice=krw(1)),
            merchant() | {"feedLabel": "US"},
        ):
            with self.subTest(row=row), self.assertRaises(ValueError):
                source.feed(data([row]))

    def test_domestic_woo_rejects_ambiguous_terms(self):
        for changes in (
            {"Published": "0"},
            {"Type": "variable"},
            {"In stock?": "onbackorder"},
            {"Backorders allowed?": "1"},
            {"Shipping class": "remote"},
            {"Tax status": "taxable"},
            {"Visibility in catalog": "hidden"},
            {"Date sale price starts": "2027-01-01"},
            {"Date sale price ends": ""},
            {"Sale price": "90000.50"},
            {"SKU": " 1"},
            {"Sale price": ""},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                woo.convert(woo_csv(**changes), 5000)
        for fee in (-1, True, 10**9):
            with self.assertRaises(ValueError):
                woo.convert(woo_csv(), fee)
        for change in ({"SKU": "B"}, {"ID": "4", "SKU": "mug"}):
            with self.assertRaises(ValueError):
                woo.convert(
                    woo_csv() + woo_csv(**change).splitlines(keepends=True)[1], 5000
                )
        raw = woo.convert(woo_csv(Type='"simple, virtual"'), 5000)
        self.assertEqual(source.feed(raw)["MUG"][-1], 0)
        self.assertNotIn(b"unused", raw)

    def test_limits_and_exact_integer_consent(self):
        items = [[f"X{i}", 100000] for i in range(agent.MAX_WATCH)]
        self.assertEqual(
            agent.private(data({"until": CLOSE, "items": items})), (START + 3, items)
        )
        for invalid in (
            items + [["MUG", 1]],
            [["A", 1], ["a", 2]],
            [["A", False]],
            [["A", 1.0]],
            [["A", 0]],
            [["A", 10**12]],
            [["bad id", 1]],
        ):
            with self.assertRaises(ValueError):
                agent.private(data({"until": START, "items": invalid}))
        for raw in (
            b'{"until":1,"until":2,"items":[]}',
            b'{"until":true,"items":[]}',
            b'{"until":12,"items":[],"user":"secret"}',
            b" " * 131073,
        ):
            with self.assertRaises(ValueError):
                agent.private(raw)


class LocalConnect(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.seller = self.root / "prices.tsv"
        self.owner = self.root / "watch.json"
        self.ledger = self.root / "events.db"
        self.t = START
        self.body, self.consent = cli.demo_files(START)
        self.seller.write_text(self.body)
        self.owner.write_text(self.consent)
        self.local = self.restart()
        self.quote = {
            "slot": 1,
            "key": KEY,
            "id": "MUG",
            "stock": True,
            "total": 100000,
            "seen": START * 1000,
            "expires": START * 1000 + 10000,
        }

    def replace(self, path, text):
        new = path.with_suffix(".next")
        new.write_text(text)
        new.replace(path)

    def restart(self):
        return agent.Local(self.seller, self.owner, lambda: self.t)

    def state(self):
        return json.loads(self.local.read())

    def claim(self, quote=None, clock=None):
        return guard.claim(
            self.local,
            self.ledger,
            self.quote if quote is None else quote,
            clock or (lambda: self.t * 1000),
        )

    def test_time_only_transitions_until_exclusive_deadlines(self):
        self.t = START - 1
        self.assertEqual(self.state()["next"], START)
        self.assertEqual(self.state()["review"], [])
        self.t = START
        self.assertEqual(self.state()["review"], [[1, KEY, START + 3]])
        self.assertEqual(self.local.read(), self.restart().read())
        self.t = START + 3
        self.assertEqual(self.state()["review"], [])
        self.t = START + 5
        self.assertEqual(self.state(), {"state": "stopped", "review": [], "next": None})
        self.assertEqual((self.local.loads, self.local.evaluations), (1, 4))

    def test_replaced_file_same_size_and_timestamp(self):
        before = self.seller.stat()
        self.assertTrue(self.state()["review"])
        self.replace(self.seller, self.body.replace("5000 KRW\n", "5001 KRW\n"))
        os.utime(self.seller, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertEqual(before.st_size, self.seller.stat().st_size)
        self.assertEqual(self.state()["review"], [])
        self.assertEqual(self.local.loads, 2)
        with self.assertRaises(ValueError):
            self.claim()

    def test_cache_dedupes_irrelevant_edits_but_not_cart_changes(self):
        old = self.state()
        n = self.local.at
        self.replace(self.seller, self.body.replace("91000", "90000"))
        self.assertEqual(self.state(), old)
        self.assertEqual(self.local.at, n)
        self.replace(self.seller, self.body.replace("95000", "90000"))
        self.assertEqual(self.state()["review"], old["review"])
        self.assertNotEqual(old["edition"], self.state()["edition"])
        with self.assertRaises(ValueError):
            self.claim()
        self.assertEqual(self.claim(self.quote | {"total": 95000})["action"], "show")

    def test_holds_corrupt_file_then_recovers_on_replacement(self):
        self.assertTrue(self.state()["review"])
        for path, original in ((self.owner, self.consent), (self.seller, self.body)):
            self.replace(path, "{")
            self.assertEqual(
                self.state(), {"state": "hold", "review": [], "next": None}
            )
            loads = self.local.loads
            self.assertEqual(self.state()["state"], "hold")
            self.assertEqual(self.local.loads, loads)
            self.replace(path, original)
            self.assertTrue(self.state()["review"])
        self.owner.unlink()
        self.assertEqual(self.state()["state"], "hold")

    def test_symlink_and_shared_input_are_never_snapshots(self):
        other = self.root / "other"
        other.symlink_to(self.seller)
        self.assertEqual(
            json.loads(agent.Local(other, self.owner).read())["state"], "hold"
        )
        other.unlink()
        os.link(self.seller, other)
        self.assertEqual(self.state()["state"], "hold")
        with self.assertRaises(ValueError):
            agent.Local(self.seller, self.seller)

    def test_withdrawal_during_parse_cannot_publish_stale_candidate(self):
        real = source.inspect

        def revoke(raw):
            self.replace(self.owner, agent.encode({"items": [], "until": START + 4}))
            return real(raw)

        with patch.object(source, "inspect", side_effect=revoke):
            self.assertEqual(self.state()["state"], "hold")
        self.assertEqual(self.state()["state"], "stopped")
        with self.assertRaises(ValueError):
            self.claim()

    def test_moved_schedule_budget_and_removed_row_cancel_review(self):
        self.assertTrue(self.state()["review"])
        self.replace(self.seller, self.body.replace(OPEN, cli.iso(START + 2)))
        self.assertEqual(self.state()["next"], START + 2)
        self.assertEqual(self.state()["review"], [])
        self.t += 2
        self.assertTrue(self.state()["review"])
        self.replace(self.owner, self.consent.replace("100000", "99999"))
        self.assertEqual(self.state()["review"], [])
        self.replace(self.seller, self.body.replace(ROW, ""))
        self.replace(self.owner, self.consent)
        self.assertEqual(self.state()["review"], [])
        with self.assertRaises(ValueError):
            self.claim()

    def test_read_does_not_consume_another_clients_wakeup(self):
        self.t = START - 1
        session = agent.Session(self.seller, self.owner, lambda: self.t)
        protocol = agent.origin
        meta = {protocol.PROTOCOL: protocol.CURRENT, protocol.CAPS: {}}

        def call(key, method, **params):
            return session.handle(
                {
                    "jsonrpc": "2.0",
                    "id": key,
                    "method": method,
                    "params": {"_meta": meta, **params},
                }
            )

        for k in (1, 2):
            call(
                k,
                "subscriptions/listen",
                notifications={"resourceSubscriptions": [protocol.URI]},
            )
        self.assertEqual(session.updates(), [])
        self.t = START
        reply = call(3, "tools/call", name=agent.TOOL, arguments={})
        self.assertEqual(
            json.loads(reply["result"]["content"][0]["text"])["review"],
            [[1, KEY, START + 3]],
        )
        for value in ("MUG", "OTHER", "100000", str(self.owner)):
            self.assertNotIn(value, json.dumps(reply))
        updates = session.updates()
        self.assertCountEqual(
            [r["params"]["_meta"][protocol.SUB_ID] for r in updates], [1, 2]
        )
        self.assertEqual(session.updates(), [])
        self.assertIn(
            "error", call(4, "tools/call", name=agent.TOOL, arguments={"slot": 1})
        )
        session.handle(
            {
                "jsonrpc": "2.0",
                "method": "notifications/cancelled",
                "params": {"requestId": 1},
            }
        )
        self.t = START + 3
        self.assertEqual(
            [r["params"]["_meta"][protocol.SUB_ID] for r in session.updates()], [2]
        )

    def test_cached_read_cannot_survive_mid_read_consent_withdrawal(self):
        self.assertTrue(self.state()["review"])
        # No new time boundary or changed signature at the start of this read.
        ticks = 0

        def clock():
            nonlocal ticks
            ticks += 1
            if ticks == 2:
                self.replace(
                    self.owner, agent.encode({"items": [], "until": START + 4})
                )
            return START

        self.local.clock = clock
        self.assertEqual(self.state(), {"state": "hold", "review": [], "next": None})
        self.assertEqual(self.state()["state"], "stopped")

    def test_cached_read_keeps_latest_clock_sample(self):
        self.assertTrue(self.state()["review"])
        ticks = iter([START, START + 1, START])
        self.local.clock = lambda: next(ticks)
        self.assertTrue(self.state()["review"])
        self.assertEqual(self.state()["state"], "hold")

    def test_post_commit_cart_check_rechecks_latest_consent(self):
        self.assertTrue(self.state()["review"])
        samples = 0

        def clock():
            nonlocal samples
            samples += 1
            if samples == 2:
                self.replace(
                    self.owner, agent.encode({"items": [], "until": START + 4})
                )
            return START * 1000

        with self.assertRaises(ValueError):
            self.claim(clock=clock)
        self.assertEqual(samples, 2)
        self.assertEqual(self.state()["state"], "stopped")
        # The recorded handoff is deliberately consumed even if the final check fails.
        self.replace(self.owner, self.consent)
        self.local = self.restart()
        self.assertEqual(self.claim(), {"action": "skip"})

    def test_clock_reversal_and_elapsed_boundary_during_read(self):
        self.assertTrue(self.state()["review"])
        self.t -= 1
        self.assertEqual(self.state()["state"], "hold")
        ticks = iter([START, START, START + 3])
        local = agent.Local(self.seller, self.owner, lambda: next(ticks))
        self.assertEqual(json.loads(local.read())["state"], "hold")

    def test_ledger_bindings_and_permissions(self):
        for path in (self.seller, self.owner):
            with self.assertRaises(ValueError):
                guard.claim(self.local, path, self.quote, lambda: START * 1000)
        self.claim()
        self.assertEqual(self.ledger.stat().st_mode & 0o077, 0)
        other = self.root / "separate.json"
        other.write_text(self.consent)
        with self.assertRaises(ValueError):
            guard.claim(
                agent.Local(self.seller, other, lambda: START),
                self.ledger,
                self.quote,
                lambda: START * 1000,
            )
        self.ledger.chmod(0o644)
        with self.assertRaises(ValueError):
            self.claim()

    def test_no_stale_future_wrong_slot_or_unapproved_cart(self):
        now = START * 1000
        for change in (
            {"slot": 0},
            {"slot": 2},
            {"slot": True},
            {"slot": 3},
            {"stock": False},
            {"stock": 1},
            {"id": "mug"},
            {"key": "wrong"},
            {"total": 99999},
            {"total": 100001},
            {"total": 100000.0},
            {"seen": now - 1},
            {"seen": now + 1},
            {"expires": now},
            {"unauthorized": True},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.claim(self.quote | change)
        with self.assertRaises(ValueError):
            self.claim(clock=lambda: now + 2500)
        result = self.claim(clock=lambda: now + 2499)
        self.assertEqual(result["before_ms"], now + 2500)
        self.assertNotIn("MUG", json.dumps(result))

    def test_deadline_is_earliest_of_cart_sale_age_and_consent(self):
        now = START * 1000
        self.replace(self.owner, self.consent.replace(str(START + 5), str(START + 1)))
        self.assertEqual(
            guard.check(self.local, self.quote, lambda: now)["before_ms"], now + 1000
        )
        self.assertEqual(
            guard.check(self.local, self.quote | {"expires": now + 200}, lambda: now)[
                "before_ms"
            ],
            now + 200,
        )
        with self.assertRaises(ValueError):
            self.claim(clock=lambda: now + 1000)
        self.replace(self.owner, self.consent)
        self.t = START + 2
        self.assertEqual(
            self.claim(self.quote | {"seen": now + 2000})["before_ms"], now + 3000
        )

    def test_claim_does_not_escape_after_revocation_during_handoff(self):
        def revoke():
            self.replace(self.owner, agent.encode({"items": [], "until": START + 4}))
            return START * 1000

        with self.assertRaises(ValueError):
            self.claim(clock=revoke)
        self.assertEqual(self.state()["state"], "stopped")

    def test_restart_slot_move_same_event_and_distinct_next_sale(self):
        self.assertEqual(self.claim()["action"], "show")
        self.local = self.restart()
        self.assertEqual(self.claim(), {"action": "skip"})
        self.replace(
            self.owner,
            agent.encode({"until": START + 5, "items": [["X", 5], ["MUG", 100000]]}),
        )
        self.assertEqual(self.claim(self.quote | {"slot": 2}), {"action": "skip"})
        self.t += 1
        self.replace(self.seller, self.body.replace(OPEN, cli.iso(self.t)))
        new_key = self.state()["review"][0][1]
        self.assertNotEqual(new_key, KEY)
        with self.assertRaises(ValueError):
            self.claim(self.quote | {"slot": 2})
        self.assertEqual(
            self.claim(self.quote | {"slot": 2, "key": new_key, "seen": self.t * 1000})[
                "action"
            ],
            "show",
        )

    def test_concurrent_independent_clients_have_at_most_one_handoff(self):
        count = 8
        gate = Barrier(count, timeout=10)

        def race(_):
            local = self.restart()
            gate.wait()
            return guard.claim(local, self.ledger, self.quote, lambda: START * 1000)[
                "action"
            ]

        with ThreadPoolExecutor(max_workers=count) as clients:
            results = list(clients.map(race, range(count)))
        self.assertCountEqual(results, ["show"] + ["skip"] * (count - 1))

    def test_cli_reports_row_numbers_not_skus_and_limits_diagnostics(self):
        self.replace(self.seller, HEADER + ROW + ROW.replace("MUG", "bad key") * 24)
        report = cli.inspect(self.seller)
        self.assertEqual(
            (report["usable"], report["scheduled"], report["held"]), (1, 1, 24)
        )
        self.assertEqual(report["reasons"], {"id": 24})
        self.assertEqual(len(report["firstIssues"]), 20)
        self.assertNotIn("MUG", json.dumps(report))
        self.assertNotIn("bad key", json.dumps(report))

    def test_cli_error_is_private_and_machine_readable(self):
        self.replace(self.seller, "broken private input")
        out, err = io.StringIO(), io.StringIO()
        with (
            patch("sys.argv", ["offerwatch", "inspect", str(self.seller)]),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            self.assertEqual(cli.main(), 2)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(json.loads(err.getvalue())["action"], "hold")
        self.assertNotIn(str(self.root), err.getvalue())
        self.assertNotIn("broken private input", err.getvalue())
