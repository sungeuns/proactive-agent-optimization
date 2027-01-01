import concurrent.futures
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from optional import catch_origin as lab
from tools import offerwatch_catch_origin as app


def code(board):
    return board["offers"][0]["episode"]


class Origin(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.path = self.dir / "seller.db"
        self.first = app.sample("first")
        self.next = app.sample("second")

    def enroll(self, mode="native"):
        return app.transact(self.path, "open", self.first, mode=mode)

    def review(self, p):
        return app.transact(self.path, "review", p)

    def publish(self, p, decisions=None):
        return app.transact(self.path, "publish", p, decisions)

    def answer(self, p, **values):
        return {"token": self.review(p)["token"], "decisions": values}

    def test_baseline_and_pause(self):
        self.assertEqual(
            app.example(),
            {
                "sent": False,
                "reason": ["resume"],
                "statuses": ["local_card", "repeat", "quiet", "repeat"],
            },
        )

    def test_legacy_number_reappears(self):
        a = self.enroll()
        b = self.publish(self.next)
        c = app.sample("third")
        c["benefits"][0]["benefit"]["benefit_no"] = 3
        group = self.review(c)["groups"][0]
        self.assertEqual(group["reasons"], ["return"])
        self.assertEqual(group["choices"], ["new", "keep", "restore"])
        with self.assertRaises(ValueError):
            self.publish(c)
        self.assertNotEqual(code(a), code(b))
        self.assertEqual(
            code(self.publish(c, self.answer(c, **{"3": "restore"}))), code(a)
        )

    def test_pin_decision_and_allow_replay(self):
        initial = self.enroll("review")
        self.assertEqual(self.review(self.next)["groups"][0]["reasons"], ["unseen"])
        answer = self.answer(self.next, **{"4": "keep"})
        with self.assertRaises(ValueError):
            self.publish(self.next)
        for field in ("benefit_start_date", "benefit_end_date"):
            wrong = copy.deepcopy(self.next)
            b = wrong["benefits"][0]["benefit"]
            b[field] = b[field][:-8] + "12+09:00"
            with self.assertRaises(ValueError):
                self.publish(wrong, answer)
        for bad in ({"9": "new"}, {"4": "delete"}, {"4": "restore"}, {"4": True}):
            with self.assertRaises(ValueError):
                self.publish(self.next, dict(answer, decisions=bad))
        result = self.publish(self.next, answer)
        self.assertEqual(result, self.publish(self.next, answer))
        self.assertEqual(code(result), code(initial))
        with self.assertRaises(ValueError):
            self.publish(app.sample("third"), answer)
        third = app.sample("third")
        self.assertNotEqual(
            code(result), code(self.publish(third, self.answer(third, **{"4": "new"})))
        )

    def test_concurrent_redelivery(self):
        self.enroll()
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as workers:
            boards = list(workers.map(self.publish, [self.next] * 24))
        self.assertEqual(len({code(b) for b in boards}), 1)
        other = copy.deepcopy(self.next)
        other["benefits"][0]["benefit"]["use_benefit"] = "F"
        with self.assertRaises(ValueError):
            self.publish(other)
        self.publish(app.sample("third"))
        with self.assertRaises(ValueError):
            self.publish(self.next)

    def test_no_mixed_or_missing_input(self):
        self.enroll()
        for i in range(13):
            b = copy.deepcopy(self.next)
            s = b["seller"]
            if i == 0:
                b["complete"] = False
            if i == 1:
                b["serial"] = True
            if i == 2:
                b["serial"] = 3
            if i == 3:
                s["at"] = self.first["seller"]["at"]
            if i == 4:
                s["store"] = "other"
            if i == 5:
                s["items"][0]["sku"] = "P3"
            if i == 6:
                s["items"].pop()
                b["products"]["products"].pop()
            if i == 7:
                b["products"]["products"].pop()
            if i == 8:
                s["confirmed"]["stable_episodes"] = False
            if i == 9:
                s["campaigns"] = []
            if i == 10:
                b["products"]["products"][0]["discountprice"][
                    "mobile_discount_price"
                ] = "999"
            if i == 11:
                b["benefits"].append(copy.deepcopy(b["benefits"][0]))
                b["benefits"][1]["benefit"]["benefit_no"] = 6
            if i == 12:
                s["shop_no"] = 2
            with self.subTest(case=i), self.assertRaises(ValueError):
                self.publish(b)
        self.publish(self.next)

    def test_two_benefits_atomic(self):
        self.enroll()
        b = self.next
        b["benefits"].append(copy.deepcopy(b["benefits"][0]))
        for packet, n, prod in zip(b["benefits"], [4, 5], [17, 25], strict=True):
            packet["benefit"]["benefit_no"] = n
            packet["benefit"]["period_sale"]["product_list"] = [prod]
        self.assertEqual(
            [r["reasons"] for r in self.review(b)["groups"]], [["regroup"], ["regroup"]]
        )
        with self.assertRaises(ValueError):
            self.publish(b, self.answer(b, **{"4": "new"}))
        out = self.publish(b, self.answer(b, **{"4": "new", "5": "new"}))
        self.assertEqual(len({r["episode"] for r in out["offers"]}), 2)

    def test_private_fields_and_export(self):
        secret = "privateCampaignMarker"
        self.first["products"]["products"][0]["customer"] = secret
        self.first["benefits"][0]["benefit"]["memo"] = secret
        first = self.enroll()
        dst = self.dir / "board.json"
        app.export(self.path, dst)
        self.assertEqual(json.loads(dst.read_bytes()), first)
        self.assertNotIn(secret.encode(), self.path.read_bytes() + dst.read_bytes())
        self.assertNotIn("benefit_no", dst.read_text())
        app.export(self.path, dst)
        result = self.publish(self.next)
        app.export(self.path, dst)
        self.assertEqual(json.loads(dst.read_bytes()), result)
        unsafe = self.dir / "other.json"
        unsafe.write_text('{"private":true}')
        link = self.dir / "link.json"
        link.symlink_to(unsafe)
        for f in (unsafe, link):
            with self.assertRaises(ValueError):
                app.export(self.path, f)
        self.assertEqual(unsafe.read_text(), '{"private":true}')

    def test_calendar_boundary_plan_must_be_unique(self):
        a = lab.packet(1, 1, 3)
        b = lab.packet(2, 1, 3)
        t = lab.time_of
        rows = [
            (3, t(1), t(2), "SecretName"),
            (3, t(2), t(3), "Winter"),
            (3, t(3), t(4), "SecretName"),
        ]
        raw = lab.schedule(rows)
        doc = app.normalize(a)
        for wrong in [
            raw.replace(b"shop1", b"shop2"),
            raw.replace(b",1,", b",2,"),
            lab.schedule(rows[1:]),
            lab.schedule(rows + rows[:1]),
            b"",
            raw.replace(b"Winter", b"=bad"),
            raw.replace(b"benefit_no", b"sku"),
            raw.replace(b"Winter", b"Other,Column"),
        ]:
            with self.assertRaises(ValueError):
                app.calendar(doc, wrong)
        first = app.transact(self.path, "open", a, mode="calendar", schedule=raw)
        with self.assertRaises(ValueError):
            self.publish(b)
        later = app.transact(self.path, "publish", b, schedule=raw)
        self.assertNotEqual(code(first), code(later))
        self.assertEqual(later, app.transact(self.path, "publish", b, schedule=raw))
        old = app.transact(self.path, "publish", lab.packet(3, 1, 3), schedule=raw)
        self.assertEqual(code(first), code(old))
        self.assertNotIn(
            b"SecretName", self.path.read_bytes() + app.agent.encode(first)
        )

    def test_paired_trials(self):
        out = lab.pairs(self.dir)
        self.assertEqual(out["totals"], json.loads(lab.FILE.read_bytes())["totals"])
        self.assertEqual(out["totals"]["calendar"]["hits"], 5)
        self.assertEqual(out["totals"]["calendar"]["duplicates"], 0)
        self.assertEqual(out["totals"]["bad_plan"]["duplicates"], 5)
        self.assertEqual(out["totals"]["guided"]["decisions"], 8)
        for case in lab.CASES:
            for rule in ("id", "start", "window", "resume", "native"):
                self.assertEqual(
                    len(
                        {
                            r["status"]
                            for r in out["cases"]
                            if r["case"] == case and r["rule"] == rule
                        }
                    ),
                    1,
                )

    def test_cli_local_only(self):
        from optional import catch_origin_page as page

        kit = self.dir / page.ARCHIVE
        kit.write_bytes(page.package())

        def run(*args, fail=False):
            proc = subprocess.run(
                [sys.executable, "-I", "-B", kit, *args],
                capture_output=True,
                cwd=self.dir,
                check=False,
                timeout=12,
            )
            self.assertEqual(proc.returncode, 2 if fail else 0, proc.stderr)
            if fail:
                self.assertEqual(proc.stdout, b"")
                self.assertNotIn(b"secret", proc.stderr)
                return None
            return json.loads(proc.stdout)

        def write(name, data):
            (self.dir / name).write_text(json.dumps(data))

        self.assertEqual(run("demo"), app.example())
        for label in ("first", "second", "third", "pause", "back"):
            write(label, run("sample", label))
        initial = run("open", "store.db", "native", "first")
        write("a.json", initial)
        self.assertEqual(
            run("arm", "device.db", "a.json", "P1", "100000")["status"], "watching"
        )
        run("publish", "store.db", "second")
        run("export", "store.db", "board.json")
        self.assertEqual(run("inspect", "device.db", "board.json")["status"], "check")
        run("publish", "store.db", "third")
        run("publish", "store.db", "pause")
        run("publish", "store.db", "back", fail=True)
        write("plan", run("review", "store.db", "back"))
        write("choice", run("decide", "plan", "4=keep"))
        run("publish", "store.db", "back", "choice")
        run("publish", "store.db", "secret.txt", fail=True)
        run("cancel", "device.db")
        (self.dir / "calendar.csv").write_bytes(page.example_csv())
        self.assertEqual(
            run("audit", "shop1", "1", "calendar.csv"),
            {
                "rows": 4,
                "runs": 3,
                "numbers": 3,
                "reused_numbers": 1,
                "runs_with_multiple_numbers": 1,
            },
        )
        raw = run("calendar-open", "c.db", "first", "calendar.csv")
        next_board = run("calendar-publish", "c.db", "second", "calendar.csv")
        self.assertNotEqual(code(raw), code(next_board))
