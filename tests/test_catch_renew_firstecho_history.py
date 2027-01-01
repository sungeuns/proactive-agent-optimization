"""Public repair checks against matched hourly histories and FirstWindow's Python API."""

import copy
import io
import json
import random
import shutil
import tempfile
import unittest
from collections import Counter

from optional import catch_renew_firstecho_history as study
from optional import catch_renew_firstecho_history_http as http
from optional import catch_renew_firstecho_history_source as origin
from tests.test_catch_renew_firstwindow_history import trace
from tools import offerwatch_renew_firstwindow_signal as signal


class Frozen(unittest.TestCase):
    def test_source_identity(self):
        record = study.check()
        self.assertEqual(
            [b["base"]["first"] for b in record["panels"].values()], [5689, 263]
        )
        self.assertEqual(
            record["rotations"],
            {"clean": 1, "loss": 5, "burst": 20, "coupled": 5, "rotated": 25},
        )

    def test_bad_payloads(self):
        measured = json.loads(study.RAW.read_bytes())
        for field, value in (
            ("checks", True),
            ("received", -1),
            ("firstDelay", "0"),
            ("wrong", 1),
            ("after", 1),
            ("instant", 0),
            ("extra", 42),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                sample = copy.deepcopy(measured)
                sample["files"]["1"]["groups"]["loss"]["public24"][field] = value
                study.summarize(sample)

    def test_no_duplicate_stat_rows(self):
        row = "trial loss echo " + " ".join("0" for _ in origin.FIELDS) + "\n"
        with self.assertRaises(ValueError):
            origin.parse(row + row)

    def test_day_accounting(self):
        for panel in study.check()["panels"].values():
            methods = panel["groups"]["loss"]
            direct = methods["after24"]
            public = methods["public24"]
            self.assertEqual(public["after"], 0)
            self.assertGreaterEqual(public["attempts"], direct["attempts"])
            self.assertGreater(public["publicReads"], 0)
            self.assertGreater(direct["checks"], public["checks"])
            self.assertEqual(public["checks"], public["hits"])


def oracle(values, interval, burst=False):
    # The first <=95 is at index one. Build the publisher's view independently,
    # then ask the existing reader about each missed public revision.
    assert len(values) == 169 and values[0] == 95
    seq = [100, *values]
    doc = {"sku": "INBOX-0", "currency": "KRW", "rows": []}
    public = {}
    for i, amt in enumerate(seq, 1):
        doc["rows"].append([i, i, amt, 0, 999])
        if i > 2:
            packet = signal.publish(doc)
            public[i - 2] = signal.route(doc["rows"][1], packet, 95) == "cart"
    crossings = [i for i in range(1, 169) if values[i] <= 95 < values[i - 1]]
    drops = [i for i in range(1, 169) if values[i] < values[i - 1]]
    result = Counter()
    for phase in range(20 if burst else 5):
        blocked = (
            {i for i in range(1, 169) if (i - 1 + phase) % 20 < 4} if burst else set()
        )
        missed = blocked if burst else set(drops[phase::5])
        received = set(drops) - missed
        scheduled = {i for i in range(1, 169) if i % interval == 0}
        direct = received.intersection(crossings)
        high_seen = False
        for k in sorted(scheduled | received):
            hit = k in direct
            if k in received:
                high_seen |= values[k - 1] > 95
            if not hit and k in scheduled and k not in blocked:
                result["publicReads"] += 1
                high_seen |= values[k] > 95
                hit = public[k] or high_seen and values[k] <= 95
            if not hit:
                continue
            active = [x for x in crossings if x <= k]
            result["hits"] += 1
            result["firstHit"] += len(active) == 1
            result["later"] += len(active) > 1
            result["firstDelay"] += k - crossings[0]
            result["activeDelay"] += k - active[-1]
            break
    return result


@unittest.skipUnless(shutil.which("g++"), "requires a local C++17 compiler")
class Synthetic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base = tempfile.TemporaryDirectory()
        cls.addClassCleanup(base.cleanup)
        cls.exe = origin.source.compile_reducer(base.name, http.unit())

    def simulate(self, values, panel="1", raw_http=False):
        one = [100, *values]
        text = trace(one + [one[-1]] * (193 - len(one)), panel=panel)
        main, extra = origin.source.reduce_stream(
            self.exe, panel, io.BytesIO(text.encode()), http.parse
        )
        return extra if raw_http else main["groups"]

    def test_steady_low_ignores_pre_watch_max(self):
        rows = self.simulate([95] * 169)
        for table in rows.values():
            for key, v in table.items():
                self.assertEqual(v["hits"], 0)
                self.assertEqual(v["wrong"] > 0, key == "repeat24")

    def test_one_hour_discount_ends_before_repeat(self):
        rows = self.simulate([95, 96, 95, 96])
        for key in ("signal", "echoPeak", "echoTwo", "public24"):
            self.assertEqual(rows["loss"][key]["hits"], 4)
        self.assertEqual(rows["loss"]["public1"]["hits"], 5)
        self.assertEqual(rows["loss"]["public1"]["instant"], 5)
        self.assertEqual(rows["burst"]["rejoinPublic"]["hits"], 16)

    def test_echo_loss_phases(self):
        results = self.simulate([95, 96, 95], panel="2")
        for k in ("echoTwo", "echoPeak"):
            self.assertEqual(results["rotated"][k]["hits"], 24)
            self.assertEqual(results["rotated"][k]["late"], 4)
            self.assertEqual(results["rotated"][k]["echo"], 5)
            self.assertEqual(results["coupled"][k]["hits"], 4)
            self.assertEqual(results["loss"][k]["hits"], 5)
            self.assertEqual(results["burst"][k]["hits"], 17)

    def test_later_episode_is_not_first(self):
        rows = self.simulate([95, 96, 95, 96, 95])
        for key in ("signal", "echoPeak", "echoTwo", "public24"):
            self.assertEqual(rows["loss"][key]["instant"], 4)
            self.assertEqual(rows["loss"][key]["later"], 1)
            self.assertEqual(rows["loss"][key]["firstDelay"], 2)
            self.assertEqual(rows["loss"][key]["activeDelay"], 0)

    def test_last_slot_does_not_emit_past_horizon(self):
        rows = self.simulate([95] * 167 + [96, 95])
        for key in ("echoPeak", "echoTwo"):
            self.assertEqual(rows["loss"][key]["hits"], 4)
            self.assertEqual(rows["loss"][key]["echo"], 0)

    def test_latest_pair_alone_can_miss_an_episode(self):
        rows = self.simulate([95, 96, 95])
        for name in ("current24", "pair24"):
            self.assertEqual(rows["loss"][name]["hits"], 4)
        for name in ("after24", "public24"):
            self.assertEqual(rows["loss"][name]["hits"], 5)
            self.assertEqual(rows["loss"][name]["late"], 1)
            self.assertEqual(rows["loss"][name]["activeDelay"], 22)

    def test_replay_against_the_agent(self):
        rng = random.Random(364)
        for _ in range(6):
            values = [95]
            while len(values) < 169:
                values.extend([rng.choice([90, 94, 95, 96, 101])] * rng.randint(1, 7))
            values = values[:169]
            groups = self.simulate(values)
            for group in ("loss", "burst"):
                for n in (1, 6, 24, 168):
                    expected = oracle(values, n, group == "burst")
                    row = groups[group]["public" + str(n)]
                    for k in (
                        "publicReads",
                        "hits",
                        "later",
                        "firstDelay",
                        "activeDelay",
                    ):
                        self.assertEqual(row[k], expected[k])
                    self.assertEqual(row["instant"] + row["late"], expected["firstHit"])

    def test_empty_wake_needs_seller_evidence(self):
        rows = self.simulate([95, 96, 95], raw_http=True)["clean"]
        self.assertEqual(rows["Price0Normal"]["instant"], 0)
        self.assertEqual(rows["Peak0Normal"]["instant"], 1)
        self.assertEqual(rows["Exact0Normal"]["instant"], 1)
        self.assertEqual(rows["Peak0Normal"]["received"], 1)
        self.assertEqual(rows["Peak0Normal"]["publicReads"], 1)

    def test_304_does_not_settle_failed_cart(self):
        rows = self.simulate([95, 96, 95], raw_http=True)["clean"]
        for policy, wins, delay in (
            ("Skip304", 0, 0),
            ("Recheck", 1, 22),
            ("HourRetry", 1, 1),
            ("FastRetry", 1, 0),
        ):
            r = rows["Peak24" + policy]
            self.assertEqual(r["firstDelay"], delay)
            self.assertEqual(r["failed"], 1)
            self.assertEqual(r["via304"], wins)
            self.assertEqual(r["checks"], 1 + wins)

    def test_changed_price_rejects_stale_retry(self):
        rows = self.simulate([95, 96, 95, 96], raw_http=True)["clean"]
        self.assertEqual(rows["Peak0HourRetry"]["publicReads"], 2)
        self.assertEqual(rows["Peak0HourRetry"]["checks"], 1)
        self.assertEqual(rows["Peak0HourRetry"]["late"], 0)
        self.assertEqual(rows["Peak0FastRetry"]["instant"], 1)

    def test_drop_and_echo_share_one_read(self):
        rows = self.simulate([95, 99, 98, 95], raw_http=True)["rotated"]
        full = rows["Peak0Normal"]
        self.assertGreater(full["received"] + full["receivedEcho"], full["publicReads"])
        # The first echo and second drop overlap. Exactly one rotation
        # loses both. Its second echo arrives on the next unchanged tick.
        self.assertEqual(full["instant"], 24)
        self.assertEqual(full["late"], 1)


class Report(unittest.TestCase):
    def test_published_tables(self):
        report = study.check()
        text = (
            (origin.ROOT / "research/catch-renew-firstecho-history.ko.md")
            .read_text()
            .splitlines()
        )
        follow = (
            (origin.ROOT / "research/catch-renew-firstecho-history-http.ko.md")
            .read_text()
            .splitlines()
        )

        def expect(year, label, values, where):
            self.assertIn(
                f"| {year}년 {label} | " + " | ".join(f"{n:,}" for n in values) + " |",
                where,
            )

        for y, panel in report["panels"].items():
            for group, table in [
                (
                    "loss",
                    {
                        "signal": "신호만",
                        "public168": "마지막 공개판",
                        "current24": "매일 현재가",
                        "pair24": "매일 직전과 현재",
                        "after24": "매일 개인 조회",
                        "public24": "매일 공개판",
                        "public6": "6시간 공개판",
                        "public1": "매시간 공개판",
                    },
                ),
                (
                    "burst",
                    {
                        "signal": "신호만",
                        "after1": "매시간 개인 조회",
                        "rejoinAfter": "복귀 때 개인 조회",
                        "rejoinPublic": "복귀 때 공개판",
                    },
                ),
            ]:
                for key, label in table.items():
                    r = panel["groups"][group][key]
                    expect(
                        y,
                        label,
                        [
                            r[k]
                            for k in (
                                "firstHit",
                                "later",
                                "miss",
                                "signals",
                                "publicReads",
                                "checks",
                                "attempts",
                            )
                        ],
                        text,
                    )
            for group, name, label in [
                ("loss", "signal", "재전송 없음"),
                ("loss", "echoPeak", "항상 도착"),
                ("coupled", "echoPeak", "누락 위치 같음"),
                ("rotated", "echoPeak", "누락 위치 25조합"),
            ]:
                r = panel["groups"][group][name]
                self.assertIn(
                    f"| {y}년 {label} | {r['firstHit']:,} | {r['later']:,} | {r['hits']:,} / {r['opportunities']:,} | {r['signals'] + r['echo']:,} |",
                    text,
                )
            for key, label in {
                "Price0": "신호 때 현재가",
                "Peak0": "신호 때 최고점",
                "Price24": "매일 보완 현재가",
                "Exact24": "매일 보완 개인 조회",
                "Peak24": "매일 보완 최고점",
                "Peak6": "6시간 보완 최고점",
            }.items():
                r = report["http"]["panels"][y]["loss"][key + "Normal"]
                expect(
                    y,
                    label,
                    [
                        r[k]
                        for k in (
                            "firstHit",
                            "later",
                            "hits",
                            "sent",
                            "publicReads",
                            "same",
                            "checks",
                            "attempts",
                        )
                    ],
                    follow,
                )
            for policy, label in {
                "Skip304": "304 무시",
                "Recheck": "다음 예정 조회에서 재판단",
                "HourRetry": "한 시간 뒤 확인 추가",
                "FastRetry": "즉시 재시도",
            }.items():
                r = report["http"]["panels"][y]["loss"]["Peak24" + policy]
                expect(
                    y,
                    label,
                    [
                        r[k]
                        for k in (
                            "firstHit",
                            "later",
                            "hits",
                            "miss",
                            "via304",
                            "checks",
                            "attempts",
                        )
                    ],
                    follow,
                )
