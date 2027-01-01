import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from optional.catch_kit import finish_app
from tools import offerwatch_catch_finish as f


class Finish(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.db = self.root / "watch"
        self.watch = {"series": "Store", "sku": "BOOK", "stop": 500, "cap": 100000}
        self.rows = [[100, {"BOOK": 120000}], [110, {"BOOK": 99000}]]
        self.lines = [
            f.ring.pages.publish("Store", rs).decode()
            for rs in (self.rows[:1], self.rows)
        ]
        self.log = "\n".join(self.lines) + "\n"
        self.start = ["hint", 100100, 100, self.lines[0]]
        self.low = ["hint", 110280, 110, self.lines[1]]
        self.take = ["claim", 110300, 110]
        self.check = ["verify", 110400, 110100, 119000, True, self.log]
        self.cart = {
            "sku": "BOOK",
            "currency": "KRW",
            "quantity": 1,
            "stock": True,
            "unit": 95000,
            "fee": 4000,
            "total": 99000,
            "at": 110420,
            "end": 110880,
            "until": 119000,
        }

    def ready(self):
        self.assertEqual(f.handle(self.db, self.start, self.watch), f.view("waiting"))
        self.assertEqual(f.handle(self.db, self.low), f.view("ready"))

    def begin(self):
        self.ready()
        self.assertEqual(f.handle(self.db, self.take), f.view("fetch"))

    def pending(self):
        self.begin()
        result = f.handle(self.db, self.check)
        self.assertEqual(result["status"], "checkout")
        self.assertEqual(
            set(result),
            {
                "request",
                "sku",
                "series",
                "sale",
                "saved",
                "start_before_ms",
                "sent",
                "may_display",
                "scheduled",
                "status",
            },
        )
        return {
            "request": result["request"],
            "series": "Store",
            "saved": 110100,
            "sale": 119000,
            "consent": True,
            "cart": self.cart,
        }

    def read(self):
        with closing(sqlite3.connect(self.db)) as db:
            (raw,) = db.execute("SELECT state FROM device").fetchone()
            return json.loads(raw)

    def test_deadline_includes_padding_and_view_never_sends(self):
        info = self.pending()
        record = self.read()
        state, card = f.step(record, ["finish", 111469, info])
        self.assertEqual(
            card,
            f.view(
                "local_card",
                sku="BOOK",
                currency="KRW",
                total=99000,
                issued_ms=111469,
                start_before_ms=111470,
                duration_ms=3500,
                remove_by_ms=115100,
            ),
        )
        self.assertEqual(state, {"closed": "spent"})
        self.assertEqual(f.handle(self.db, ["finish", 111470, info]), f.view("late"))
        self.assertEqual(self.read(), {"closed": "late"})

    def test_concurrent_claim_verify_and_finish(self):
        self.ready()

        def race(event):
            try:
                return f.handle(self.db, event)
            except ValueError:
                return f.view("hold")

        with ThreadPoolExecutor(max_workers=10) as pool:

            def parallel(event):
                return list(pool.map(race, [event] * 10))

            claims = parallel(self.take)
            self.assertEqual(claims.count(f.view("spent")), 9)
            self.assertEqual(claims.count(f.view("fetch")), 1)
            attempts = parallel(self.check)
            self.assertEqual(attempts.count(f.view("hold")), 9)
            (req,) = [v["request"] for v in attempts if v["status"] == "checkout"]
            info = {
                "request": req,
                "series": "Store",
                "saved": 110100,
                "sale": 119000,
                "consent": True,
                "cart": self.cart,
            }
            results = parallel(["finish", 110900, info])
            self.assertEqual(results.count(f.view("spent")), 9)
            self.assertEqual(sum(r["status"] == "local_card" for r in results), 1)
        self.assertEqual(self.read(), {"closed": "spent"})

    def test_same_second_preverification_quote(self):
        info = self.pending()
        row = self.read()
        old = self.cart | {"at": 110399}
        self.assertEqual(
            f.gate.check(
                row["ticket"],
                old,
                sku="BOOK",
                cap=100000,
                observed=110,
                sale=119000,
                firm=115100,
                now=110900,
                consent=True,
            ),
            "ready",
        )
        self.assertEqual(
            f.step(row, ["finish", 110900, info | {"cart": old | {"at": 110400}}])[1][
                "status"
            ],
            "local_card",
        )
        self.assertEqual(
            f.handle(self.db, ["finish", 110900, info | {"cart": old}]), f.view("cart")
        )
        self.assertEqual(f.handle(self.db, ["finish", 110901, info]), f.view("cart"))

    def test_bound_bad_responses_are_terminal(self):
        info = self.pending()
        state = self.read()
        for changes in (
            {"sku": "PEN"},
            {"quantity": True},
            {"quantity": 2},
            {"country": "KR"},
            {"stock": False},
            {"currency": "USD"},
            {"fee": 4001, "total": 99001},
            {"fee": 3999, "total": 98999},
            {"unit": 94999},
            {"end": 110901},
            {"at": True},
            {"at": 110890},
            {"until": 118999},
        ):
            with self.subTest(changes=changes):
                self.assertEqual(
                    f.step(
                        state, ["finish", 110900, info | {"cart": self.cart | changes}]
                    ),
                    f.close("cart"),
                )
        for changes in ({"sale": 118999}, {"saved": 110101}, {"series": "Other"}):
            self.assertEqual(
                f.step(state, ["finish", 110900, info | changes]), f.close("changed")
            )

    def test_stale_id_and_reverse_clocks_cannot_consume_current_request(self):
        info = self.pending()
        for event in (
            ["finish", 110900, info | {"request": "old"}],
            ["finish", 110900, info | {"cap": 1}],
            ["status", 110399],
            ["status", True],
        ):
            with self.assertRaises(ValueError):
                f.handle(self.db, event)
        self.assertEqual(f.handle(self.db, ["status", 110901]), f.view("pending"))
        with self.assertRaises(ValueError):
            f.handle(self.db, ["finish", 110900, info])
        self.assertEqual(
            f.handle(self.db, ["finish", 110902, info])["status"], "local_card"
        )

    def test_pending_new_observation_cancels_even_a_previously_valid_cart(self):
        info = self.pending()
        self.assertEqual(
            f.handle(self.db, ["hint", 110900, 110, self.lines[1]]), f.view("pending")
        )
        for event in (
            ["hint", 110910, 110, self.lines[1].replace("99000", "99001")],
            ["hint", 111010, 111, self.lines[1]],
        ):
            self.assertEqual(f.step(self.read(), event), f.close("changed"))
        new = f.ring.pages.publish(
            "Store", [self.rows[1], [111, {"BOOK": 130000}]]
        ).decode()
        self.assertEqual(
            f.handle(self.db, ["hint", 111010, 111, new]), f.view("changed")
        )
        self.assertEqual(f.handle(self.db, ["finish", 111020, info]), f.view("changed"))

    def test_first_receipt_bounds_saved_even_after_duplicate(self):
        self.begin()
        self.assertEqual(f.handle(self.db, ["status", 110400]), f.view("claimed"))
        f.handle(self.db, ["hint", 110950, 110, self.lines[1]])
        self.assertEqual(
            f.handle(self.db, ["verify", 111500, 110999, 119000, True, self.log]),
            f.view("changed"),
        )

    def test_import_public_journal_never_credits_past_deal(self):
        event = ["register", 110999, 110, self.log]
        for bad in (self.log[:-1], self.log + self.log, self.log.splitlines(True)[1]):
            with self.assertRaises(ValueError):
                f.handle(self.db, event[:3] + [bad], self.watch)
        self.assertEqual(f.handle(self.db, event, self.watch), f.view("waiting"))
        self.assertEqual(f.handle(self.db, ["claim", 111000, 110]), f.view("waiting"))
        prev = self.rows[1]
        for end, value, result in [(111, 120000, "waiting"), (112, 98000, "ready")]:
            row = [end, {"BOOK": value}]
            line = f.ring.pages.publish("Store", [prev, row]).decode()
            self.assertEqual(
                f.handle(self.db, ["hint", end * 1000 + 1, end, line]), f.view(result)
            )
            prev = row

    def test_recorded_opt_in_before_a_delayed_first_snapshot(self):
        for when, expected in ((99999, "ready"), (100001, "waiting")):
            path = self.db.with_name(str(when))
            self.assertEqual(f.handle(path, ["arm", when], self.watch), f.view("armed"))
            self.assertEqual(f.handle(path, ["status", 100800]), f.view("armed"))
            self.assertEqual(
                f.handle(path, ["hint", 101200, 100, self.lines[0]]), f.view("waiting")
            )
            self.assertEqual(f.handle(path, self.low), f.view(expected))

    def test_consent_before_and_after(self):
        info = self.pending()
        self.assertEqual(
            f.step(self.read(), ["finish", 110900, info | {"consent": 1}]),
            f.close("withdrawn"),
        )
        self.assertEqual(f.handle(self.db, ["withdraw"]), f.view("withdrawn"))
        self.assertEqual(
            f.handle(self.db, ["finish", 110900, info]), f.view("withdrawn")
        )
        self.assertEqual(self.read(), {"closed": "withdrawn"})

    def test_no_consent_no_checkout(self):
        self.begin()
        self.assertEqual(
            f.handle(self.db, self.check[:4] + [False, ""]), f.view("withdrawn")
        )

    def test_early_stop_and_short_sale(self):
        self.watch["stop"] = 114
        self.begin()
        state = self.read()
        self.assertEqual(
            f.step(state, ["verify", 110369, *self.check[2:]])[1]["start_before_ms"],
            110370,
        )
        self.assertEqual(
            f.step(state, ["verify", 110369, 110100, 113999, True, self.log]),
            f.close("late"),
        )
        self.assertEqual(f.handle(self.db, self.check), f.view("late"))

    def test_new_high_or_removal_kills_opportunity(self):
        self.begin()
        for board in ({"BOOK": 100001}, {}):
            suffix = f.ring.pages.publish(
                "Store", [self.rows[1], [111, board]]
            ).decode()
            event = ["verify", 111100, 111000, 119000, True, self.log + suffix + "\n"]
            self.assertEqual(f.step(self.read(), event), f.close("empty"))

    def test_claim_and_entire_history_required(self):
        self.ready()
        with self.assertRaises(ValueError):
            f.handle(self.db, self.check)
        f.handle(self.db, self.take)
        for log in (
            self.log.replace("120000", "120001"),
            self.log.splitlines(True)[0],
            self.log[:-1],
        ):
            with self.assertRaises(ValueError):
                f.handle(self.db, self.check[:-1] + [log])
        self.assertEqual(f.handle(self.db, self.check)["status"], "checkout")

    def test_owner_only_no_reset(self):
        self.ready()
        self.assertEqual(self.db.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            f.handle(self.db, self.start, self.watch)
        self.db.chmod(0o644)
        with self.assertRaises(ValueError):
            f.handle(self.db, self.take)

    def test_zipapp(self):
        app = self.root / "OfferWatch-Finish.pyz"
        app.write_bytes(finish_app())

        def run(*args, data=""):
            return subprocess.run(
                [sys.executable, "-I", "-B", "-S", str(app), *args],
                input=data,
                check=False,
                capture_output=True,
                cwd=self.root,
                text=True,
                timeout=10,
            )

        self.assertEqual(json.loads(run("demo").stdout), f.sample())
        self.assertEqual(
            run("publish", "Store", data=json.dumps(self.rows)).stdout, self.log
        )
        for data in ("[[]]", "[]", "{}", '[[1,{"BOOK":1,"BOOK":2}]]'):
            result = run("publish", "Store", data=data)
            self.assertEqual(
                (result.returncode, result.stdout, result.stderr), (2, "", "hold\n")
            )
