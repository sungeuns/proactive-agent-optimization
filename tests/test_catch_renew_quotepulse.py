"""Exercise QuotePulse through its bytes API and CLI without starting a shop."""

import json
import os
import sqlite3
import stat
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

from tools import offerwatch_renew_quotepulse as q

ROOT = Path(__file__).resolve().parents[1]
T = int(datetime(2026, 12, 30, tzinfo=timezone.utc).timestamp()) * 1000
HIGH, LOW = 192_000, 172_800
B = 97_000


def profile(watches=None):
    if watches is None:
        watches = [("mine", 280_000)]
    return {
        "series": "offer.1",
        "terms": q.TERMS,
        "shop": "ShopA",
        "skus": ["Queen", "Single"],
        "watches": [
            {"id": name, "cap": cap, "fee": 0, "repeat": True} for name, cap in watches
        ],
    }


def frame(rev=1, two=HIGH, at=T, life=1_000):
    return {
        "series": "offer.1",
        "terms": q.TERMS,
        "rev": rev,
        "at": at,
        "until": at + life,
        "quote": {
            "day": datetime.fromtimestamp(at // 1000, timezone.utc).date().isoformat(),
            "shop": "ShopA",
            "skus": ["Queen", "Single"],
            "price_minor": [96_000, B],
            "lines": [["Queen", 2, two], ["Single", 1, B]],
            "basket_minor": two + B,
        },
    }


def event(rev, two, at, *, now=None):
    return {"now": at if now is None else now, "frame": frame(rev, two, at)}


def step(state, row):
    return q.step(state, q.encode(row))


def active():
    state = q.initialize(profile())
    step(state, event(1, HIGH, T))
    step(state, event(2, LOW, T + 1))
    return state


class QuoteStream(unittest.TestCase):
    def test_registration_bounds_and_one_crossing(self):
        state = q.initialize(
            profile(
                [
                    ("z", LOW + B),
                    ("cheap", LOW + B - 1),
                    ("a", HIGH + B - 1),
                    ("already", HIGH + B),
                ]
            )
        )
        start = step(state, event(1, HIGH, T))
        self.assertEqual(
            start,
            {
                "status": "baseline",
                "rev": 1,
                "entered": [],
                "withdrawn": [],
                "inbox": {},
            },
        )
        entered = step(state, event(2, LOW, T + 1))
        self.assertEqual(entered["entered"], ["a", "z"])
        self.assertEqual(
            entered["inbox"],
            {k: {"basket_minor": LOW + B, "until": T + 1001} for k in ["a", "z"]},
        )
        lower = step(state, event(3, LOW - 1, T + 2))
        self.assertEqual(lower["entered"], ["cheap"])
        self.assertEqual(
            lower["inbox"]["z"], {"basket_minor": LOW - 1 + B, "until": T + 1002}
        )
        raised = step(state, event(4, HIGH, T + 3))
        self.assertEqual(raised["withdrawn"], ["a", "cheap", "z"])
        self.assertEqual(raised["inbox"], {})
        self.assertEqual(step(state, event(5, LOW, T + 4))["entered"], ["a", "z"])

    def test_each_measured_quote_against_both_orderings(self):
        data = json.loads(
            (ROOT / "results/measured/catch-renew-quotepulse-plugin.json").read_bytes()
        )
        for shop in data["shops"]:
            ordinary = shop["rows"]
            caps = {280000} | {
                row["carts"][1]["total"] + margin
                for row in ordinary
                for margin in [-1, 0, 1]
            }
            watches = {f"watch_{k}": cap for k, cap in enumerate(sorted(caps))}
            state = q.initialize(profile(watches.items()))
            previous = None
            inbox = set()
            for i, row in enumerate(ordinary):
                candidate = event(i + 1, row["carts"][0]["lines"][0][2], T + i)
                candidate["frame"]["quote"]["price_minor"] = row["units"]
                actual = step(state, candidate)
                truth = row["carts"][1]["total"]
                arrived = {
                    k
                    for k, cap in watches.items()
                    if previous is not None and truth <= cap < previous
                }
                retained = {k for k in inbox if truth <= watches[k]}
                self.assertEqual(actual["entered"], sorted(arrived))
                self.assertEqual(actual["withdrawn"], sorted(inbox - retained))
                inbox = retained | arrived
                self.assertEqual(
                    actual["inbox"],
                    {k: {"basket_minor": truth, "until": T + i + 1000} for k in inbox},
                )
                previous = truth

    def test_dirty_then_old_duplicate_and_reconfirmed(self):
        for source in ("product", "rule"):
            state = active()
            hidden = step(state, {"now": T + 2, "dirty": source})
            self.assertEqual(hidden["withdrawn"], ["mine"])
            self.assertEqual(hidden["status"], "refresh")
            for row in (
                {"now": T + 2, "dirty": source},
                event(1, HIGH, T, now=T + 2),
                event(2, LOW, T + 1, now=T + 2),
                {"now": T + 2},
            ):
                result = step(state, row)
                for key in ("inbox", "entered", "withdrawn"):
                    self.assertFalse(result[key])
            restored = step(state, event(3, LOW - 1, T + 3))
            self.assertEqual(restored["inbox"]["mine"]["basket_minor"], LOW + B - 1)
            self.assertEqual(restored["entered"], [])
            step(state, {"now": T + 4, "dirty": source})
            self.assertFalse(step(state, event(4, HIGH, T + 5))["inbox"])
            self.assertEqual(step(state, event(5, LOW, T + 6))["entered"], ["mine"])

    def test_dirty_same_millisecond_is_ambiguous(self):
        state = active()
        step(state, {"now": T + 30, "dirty": "rule"})
        result = step(state, event(3, LOW, T + 30, now=T + 31))
        self.assertEqual(result["status"], "hold")
        self.assertFalse(result["inbox"])

    def test_pre_dirty_quotation_and_expiration_forget(self):
        state = active()
        step(state, {"now": T + 30, "dirty": "product"})
        too_old = step(state, event(3, LOW, T + 29, now=T + 31))
        self.assertEqual(too_old["status"], "hold")
        self.assertEqual(step(state, event(4, LOW, T + 32))["status"], "baseline")
        state = active()
        self.assertIn("mine", step(state, {"now": T + 1000})["inbox"])
        expiry = step(state, {"now": T + 1001})
        self.assertEqual(expiry["withdrawn"], ["mine"])
        self.assertEqual(expiry["inbox"], {})
        repeated = step(state, event(2, LOW, T + 1, now=T + 1002))
        self.assertEqual(repeated["status"], "repeat")
        self.assertFalse(repeated["inbox"])
        state = q.initialize(profile())
        step(state, event(1, HIGH, T))
        for rev, price, t in [
            (2, LOW, T + 1000),
            (4, HIGH, T + 1001),
            (6, LOW, T + 1002),
        ]:
            result = step(state, event(rev, price, t))
            self.assertEqual(result["status"], "baseline")
            self.assertFalse(result["entered"])

    def test_hold_withdraws_and_requires_new_baseline(self):
        invalid = [
            b"",
            b"\xff",
            b'{"now":0,"now":1}',
            b'{"now":NaN}',
            b"[]",
            b"0" * 65537,
            q.encode({"now": T + 3, "dirty": "unknown"}),
            q.encode(event(2, LOW - 1, T + 1, now=T + 3)),
            q.encode(event(3, HIGH, T + 4, now=T + 3)),
            q.encode(event(3, HIGH, T + 2, now=T + 1002)),
            q.encode(event(3, HIGH, T + 1, now=T + 3)),
        ]
        for field, value in [
            ("terms", "personal"),
            ("series", "different"),
            ("rev", True),
            ("rev", 2**53),
            ("until", T + 2),
            ("until", T + 2 + q.AGE + 1),
            ("user", "private-name"),
        ]:
            row = event(3, HIGH, T + 2)
            row["frame"][field] = value
            invalid.append(q.encode(row))
        for key, value in [
            ("day", "2026-12-29"),
            ("shop", "Elsewhere"),
            ("skus", ["Single", "Queen"]),
            ("basket_minor", 1),
            ("price_minor", [96000, B - 1]),
            ("lines", [["Queen", 2, HIGH], ["Single", 2, B]]),
            ("lines", [["Queen", 2, HIGH], ["Queen", 2, B]]),
            ("customer", "private-name"),
        ]:
            row = event(3, HIGH, T + 2)
            row["frame"]["quote"][key] = value
            invalid.append(q.encode(row))
        for raw in invalid:
            with self.subTest(row=raw[:100]):
                state = active()
                result = q.step(state, raw)
                self.assertEqual(result["status"], "hold")
                self.assertEqual(result["withdrawn"], ["mine"])
                self.assertFalse(result["inbox"])
                self.assertNotIn(b"private-name", q.encode(result))
                baseline = step(state, event(3, LOW, T + 1003))
                self.assertEqual(baseline["status"], "baseline")
                self.assertFalse(baseline["entered"])
                self.assertFalse(baseline["inbox"])

    def test_date_and_lifetime_limits(self):
        for at in (946684800000, T - 1, T, 4102444799998):
            last = min(60000, 4102444799999 - at)
            self.assertEqual(q.inspect(frame(at=at, life=last))[1], HIGH + B)
        for f in (
            frame(at=946684799999),
            frame(life=60001),
            frame(life=0),
            frame(at=4102444799999),
        ):
            with self.assertRaises(ValueError):
                q.inspect(f)
        state = q.initialize(profile())
        step(state, event(1, HIGH, T - 1))
        self.assertEqual(step(state, event(2, LOW, T))["entered"], ["mine"])

    def test_personal_terms_and_unconfirmed_consent_rejected(self):
        for key, value in [
            ("fee", 1),
            ("repeat", 1),
            ("repeat", False),
            ("cap", False),
            ("id", "bad tag"),
            ("account", "private"),
        ]:
            cfg = profile()
            cfg["watches"][0][key] = value
            with self.assertRaises(ValueError):
                q.initialize(cfg)
        for cfg in [
            profile([]),
            profile([("a", 5), ("a", 4)]),
            {**profile(), "terms": "custom"},
            {**profile(), "skus": ["A", "A"]},
        ]:
            with self.assertRaises(ValueError):
                q.initialize(cfg)


class PersistentWatcher(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.db = Path(work.name).resolve() / "private watch.sqlite"

    def init(self, config=None):
        q.init(self.db, q.encode(config if config is not None else profile()))

    def apply(self, row):
        with closing(q.connect(self.db)) as c:
            return q.apply(c, q.encode(row))

    def cli(self, *args, raw=b"", success=True):
        run = subprocess.run(
            [
                sys.executable,
                "-B",
                "-S",
                "-m",
                "tools.offerwatch_renew_quotepulse",
                *args,
            ],
            cwd=ROOT,
            input=raw,
            capture_output=True,
            timeout=12,
            check=False,
        )
        if success:
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stderr, b"")
        else:
            self.assertNotEqual(run.returncode, 0)
            self.assertEqual(run.stderr.strip(), b"hold")
        return run.stdout

    def test_cancel_while_hidden_and_reopen(self):
        self.init(profile([("first", 280000), ("second", 280000)]))
        self.apply(event(1, HIGH, T))
        self.apply(event(2, LOW, T + 1))
        self.apply({"now": T + 2, "dirty": "rule"})
        self.apply({"now": T + 3, "cancel": "second"})
        result = self.apply(event(3, LOW, T + 4))
        self.assertEqual(result["entered"], [])
        self.assertEqual(list(result["inbox"]), ["first"])
        back = self.apply({"now": T, "cancel": "first"})
        self.assertEqual(back["status"], "hold")
        self.assertEqual(back["withdrawn"], ["first"])
        for i, two in enumerate([HIGH, LOW, HIGH, LOW], 4):
            reply = self.apply(event(i, two, T + i + 10))
            self.assertFalse(reply["entered"])
            self.assertFalse(reply["inbox"])

    def test_retirement_removes_private_values_and_prevents_reactivation(self):
        ids = ["PrivateWatch" + "x" * 43 + str(i) for i in range(256)]
        cap = 280123
        self.init(profile([(name, cap) for name in ids]))
        self.assertEqual(stat.S_IMODE(self.db.stat().st_mode), 0o600)
        with closing(q.connect(self.db)) as c:
            self.assertEqual(c.execute("PRAGMA secure_delete").fetchone(), (1,))
            self.assertEqual(c.execute("PRAGMA journal_mode").fetchone(), ("delete",))
        self.apply(event(1, HIGH, T))
        entered = self.apply(event(2, LOW, T + 1))
        self.assertEqual(entered["entered"], sorted(ids))
        self.assertNotIn(str(cap).encode(), q.encode(entered))
        self.assertIn(b"PrivateWatch", self.db.read_bytes())
        self.apply({"now": T + 2, "cancel": ids[-1]})
        self.assertNotIn(q.encode(ids[-1]), self.db.read_bytes())
        retired = self.apply({"now": T + 3, "retire": True})
        self.assertEqual(retired["status"], "retired")
        self.assertEqual(retired["withdrawn"], sorted(ids[:-1]))
        self.assertEqual(retired["inbox"], {})
        raw = self.db.read_bytes()
        self.assertNotIn(b"PrivateWatch", raw)
        self.assertNotIn(str(cap).encode(), raw)
        self.assertEqual(list(self.db.parent.iterdir()), [self.db])
        self.assertFalse(self.apply(event(3, HIGH, T + 4))["inbox"])
        self.assertFalse(self.apply(event(4, LOW, T + 5))["entered"])
        with self.assertRaises(FileExistsError):
            self.init()

    def test_rollback_retire_and_expired_dirty_do_not_resurrect(self):
        self.init()
        self.apply(event(1, HIGH, T))
        self.apply(event(2, LOW, T + 1))
        self.apply({"now": T + 2, "dirty": "product"})
        self.assertFalse(self.apply(event(3, LOW, T + 1001))["inbox"])
        self.apply(event(4, HIGH, T + 1002))
        self.apply(event(5, LOW, T + 1003))
        canceled = self.apply({"now": T, "retire": True})
        self.assertEqual(canceled["withdrawn"], ["mine"])
        self.assertEqual(self.apply(event(6, HIGH, T + 1005))["status"], "hold")
        self.assertFalse(self.apply(event(7, LOW, T + 1006))["entered"])

    def test_concurrent_same_revision_has_one_entry(self):
        self.init()
        self.apply(event(1, HIGH, T))
        gate = Barrier(4)

        def read(_):
            gate.wait(timeout=5)
            return self.apply(event(2, LOW, T + 1))

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(read, range(4)))
        self.assertCountEqual(
            [r["status"] for r in results], ["confirmed"] + ["repeat"] * 3
        )
        self.assertEqual([k for r in results for k in r["entered"]], ["mine"])
        self.assertTrue(all("mine" in r["inbox"] for r in results))

    def test_bad_storage_files_fail_closed(self):
        self.init()
        sym = self.db.with_name("alias")
        sym.symlink_to(self.db)
        with self.assertRaises(ValueError):
            q.connect(sym)
        hard = self.db.with_name("duplicate")
        os.link(self.db, hard)
        with self.assertRaises(ValueError):
            q.connect(self.db)
        hard.unlink()
        self.db.chmod(0o640)
        with self.assertRaises(ValueError):
            q.connect(self.db)
        self.db.chmod(0o600)
        with closing(sqlite3.connect(self.db)) as c:
            c.execute("UPDATE watcher SET checksum=zeroblob(32)")
            c.commit()
        with closing(q.connect(self.db)) as c:
            with self.assertRaises(ValueError):
                q.apply(c, q.encode(event(1, HIGH, T)))
            self.assertFalse(c.in_transaction)
        self.assertEqual(
            self.cli("follow", self.db, raw=q.encode({"now": T}), success=False), b""
        )

    def test_foreign_store_and_wal_rejected(self):
        self.db.touch(mode=0o600)
        with self.assertRaises(ValueError):
            q.connect(self.db)
        with closing(sqlite3.connect(self.db)) as c:
            c.execute(f"PRAGMA application_id={q.APP}")
            self.assertEqual(c.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
        with self.assertRaises(ValueError):
            q.connect(self.db)

    def test_check_cli_only_accepts_public_fields(self):
        f = frame()
        raw = self.cli("check", raw=json.dumps(f).encode() + b"\n")
        self.assertEqual(raw, q.encode(f) + b"\n")
        for bad in [
            q.encode({**f, "cap": 280123}),
            q.encode({"now": T, "frame": f}),
            q.encode(profile()),
            b"not JSON",
            b" " * 65537 + b"\n",
            q.encode({**f, "quote": {**f["quote"], "email": "DO_NOT_ECHO"}}),
        ]:
            self.assertEqual(self.cli("check", raw=bad, success=False), b"")

    def test_cli_state_survives_restarts_and_failed_input(self):
        secret = profile([("local", 280123)])
        self.assertFalse(self.cli("init", self.db, raw=q.encode(secret)))
        self.assertFalse(self.cli("init", self.db, raw=q.encode(secret), success=False))

        def send(*rows):
            text = self.cli(
                "follow", self.db, raw=b"".join(q.encode(r) + b"\n" for r in rows)
            )
            for confidential in (b"280123", b"offer.1", b"Queen", b"ShopA", b"secret"):
                self.assertNotIn(confidential, text)
            return [json.loads(line) for line in text.splitlines()]

        a, b = send(event(1, HIGH, T), event(2, LOW, T + 1))
        self.assertEqual(a["status"], "baseline")
        self.assertEqual(b["entered"], ["local"])
        repeat, hide = send(event(2, LOW, T + 1), {"now": T + 2, "dirty": "product"})
        self.assertEqual(repeat["entered"], [])
        self.assertEqual(hide["withdrawn"], ["local"])
        hidden, restored = send({"now": T + 3}, event(3, LOW, T + 4))
        self.assertFalse(hidden["inbox"])
        self.assertEqual(
            restored["inbox"], {"local": {"basket_minor": LOW + B, "until": T + 1004}}
        )
        rejected, baseline = send(
            {"now": T + 5, "secret": "hidden"}, event(4, HIGH, T + 6)
        )
        self.assertEqual(rejected["withdrawn"], ["local"])
        self.assertEqual(baseline["status"], "baseline")
        entered, withdrawn = send(
            event(5, LOW, T + 7), {"now": T + 8, "cancel": "local"}
        )
        self.assertEqual(entered["entered"], ["local"])
        self.assertEqual(withdrawn["withdrawn"], ["local"])
        self.assertFalse(send({"now": T + 9})[0]["inbox"])


if __name__ == "__main__":
    unittest.main()
