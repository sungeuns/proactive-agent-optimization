"""Independent merchant and checkout grading. No live shop, sockets or wall clock."""

import hashlib
import json
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from unittest import TestCase

from optional import catch_signal_audit as audit
from tools import offerwatch_catch_pages as pages

SKU = "SKU0000"
EPOCH = 1798517898000
BASE = Path(__file__).resolve().parents[1]


def reference():
    # Real Woo product HTML and a successful fresh guest checkout from the
    # earlier isolated experiment. The one-hour trace is not needed here.
    prior = json.loads((BASE / "results/measured/catch-sync-screen.json").read_bytes())
    return prior["screen"]["cases"]["direct"]["steps"][-1]


def time_text(ms):
    return (
        datetime.fromtimestamp(ms // 1000, timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def prepare(*, missed=()):
    """Twenty-five saves. Use the existing producer as an independent check."""
    actual = reference()
    item = actual["products"][1]["products"][SKU]
    tables = []
    history = bytearray()

    def save(ms, unit, fee, *, initial=False):
        held = ms in missed
        observation = ms + (1000 if held else 0)
        start, at, sale = time_text(ms), time_text(observation), ms + 600000
        csv = (
            "id,mpn,price,sale_price,sale_price_effective_date,shipping,availability,observed_at\n"
            f"SKU0000,WC-44,120000 KRW,{unit} KRW,{start}/{time_text(sale)},KR:::{fee} KRW,in_stock,{at}\n"
            f"SKU0001,WC-45,120000 KRW,,,KR:::{fee} KRW,in_stock,{at}\n"
        )
        product = item | {
            "price": str(unit),
            "html": item["html"].replace("95,000", f"{unit:,}"),
        }
        cart = actual["fresh"][1] | {
            "unit": unit,
            "fee": fee,
            "total": unit + fee,
            "until": sale,
            "at": ms + 115,
            "end": ms + 130,
        }
        row = {
            "sku": SKU,
            "unit": unit,
            "fee": fee,
            "start": ms + 15,
            "saved": ms + 90,
            "sale": sale,
            "observed": observation // 1000,
            "prepared": observation + 183,
            "product": product,
            "cart": cart,
            "csv": csv,
        }
        if held:
            return row | {"hold": "clock"}
        tables.append([ms // 1000, {SKU: unit + fee, "SKU0001": 120000 + fee}])
        history.extend(pages.publish("Coast", tables[-2:]) + b"\n")
        row["posted"] = ms + 185
        row["notified"] = ms + 188
        if not initial:
            row["echo"] = ms + 388
        row["receipt"] = {
            "end": ms // 1000,
            "bytes": len(history),
            "sha256": hashlib.sha256(history).hexdigest(),
            "status": "posted",
            "units": 2,
        }
        return row

    first = save(EPOCH - 2000, 95000, 4000, initial=True)
    waves = []
    for i in range(12):
        t = EPOCH + i * 300000
        waves.append(
            {
                "start": t,
                "round": i + 1,
                "mode": {3: "drop", 7: "double"}.get(i, "normal"),
                "rise": save(
                    t + 60000, *((98000, 4000) if i % 2 == 0 else (95000, 7000))
                ),
                "drop": save(t + 120000, 95000, 4000),
                "down": t + 119915 if i == 11 else None,
                "up": t + 121915 if i == 11 else None,
            }
        )
    return {
        "start": EPOCH,
        "initial": first,
        "waves": waves,
        "period": 300000,
        "profile": "hour",
        "journal": history.decode(),
        "finished": EPOCH + 3600000,
        "workers": 10,
        "before": {"sessions": 1, "orders": 0},
        "after": {"sessions": 1, "orders": 0},
        "versions": {
            "wordpress": "7.2",
            "woocommerce": "11.4.1",
            "php": "8.5.4",
            "database": "11.8.6",
            "timezone": "Asia/Seoul",
            "db_schema": "11.4.1",
        },
    }


def authorized():
    prior = reference()
    c = prior["confirm"][1]
    proof = prior["publish"][1]
    meta = {
        **{k: proof[k] for k in ("end", "bytes", "sha256")},
        "saved": c["saved"],
        "sale": c["sale"],
        "unit": 95000,
        "fee": 4000,
        "total": 99000,
    }
    change = {
        "watch": prior["consume"][1],
        "rev": 3,
        "end": proof["end"],
        "digest": proof["sha256"],
        "received": prior["consume"][0],
        "evidence_at": prior["confirm"][0],
        "evidence": {k: c[k] for k in ("profile", "series", "saved", "sale", "sha256")},
        "confirm": c,
        "ask": prior["fresh"][0],
        "basket": prior["fresh"][1],
        "quote": prior["quote"][1],
        "id": prior["send"][1],
        "repeat": prior["repeat"][1]["status"],
        "done": prior["repeat"][2],
    }
    return change, meta


def mutate(doc, path, value):
    result = deepcopy(doc)
    node = result
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return result


class Merchant(TestCase):
    def test_exact_evidence_and_full_prefix(self):
        data = prepare()
        revisions = audit.merchant(data)
        self.assertEqual(list(revisions), list(range(1, 26)))
        self.assertEqual(
            [row["total"] for row in revisions.values()], [99000] + [102000, 99000] * 12
        )
        self.assertEqual(revisions[5]["fee"], 4000)
        self.assertEqual(revisions[4]["fee"], 7000)
        self.assertEqual(revisions[2]["unit"], 98000)
        for i in range(1, 26):
            raw = "".join(data["journal"].splitlines(keepends=True)[:i]).encode()
            self.assertEqual(revisions[i]["bytes"], len(raw))
            self.assertEqual(revisions[i]["sha256"], hashlib.sha256(raw).hexdigest())

    def test_clock_disagreement_is_not_published(self):
        for t in (EPOCH + 60000, EPOCH + 120000):
            with self.subTest(t=t):
                data = prepare(missed=[t])
                self.assertEqual(len(audit.merchant(data)), 24)
        fake = prepare()
        fake["waves"][0]["drop"]["hold"] = "clock"
        with self.assertRaises(ValueError):
            audit.merchant(fake)
        data["waves"][0]["drop"]["observed"] -= 1
        with self.assertRaises(ValueError):
            audit.merchant(data)

    def test_schedule_stream_and_trial_shape(self):
        doc = prepare()
        for path, value in (
            (["profile"], "smoke"),
            (["period"], 12000),
            (["workers"], True),
            (["before", "sessions"], True),
            (["after", "orders"], 1),
            (["finished"], EPOCH + 3599999),
            (["waves", 0, "round"], True),
            (["waves", 0, "rise", "start"], EPOCH + 60014),
            (["waves", 0, "drop", "echo"], EPOCH + 120387),
            (["waves", 0, "start"], EPOCH + 1),
            (["waves", 3, "mode"], "normal"),
            (["waves", 7, "mode"], "drop"),
            (["waves", 11, "up"], EPOCH + 11 * 300000 + 121914),
            (["waves", 1, "down"], EPOCH),
            (["journal"], doc["journal"][:-1]),
            (["waves"], doc["waves"][:-1]),
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                audit.merchant(mutate(doc, path, value))

    def test_every_save_is_required(self):
        doc = prepare()
        records = [["initial"]] + [
            ["waves", i, kind] for i in range(12) for kind in ("rise", "drop")
        ]
        for path in records:
            with self.subTest(path=path), self.assertRaises(ValueError):
                audit.merchant(mutate(doc, [*path, "receipt", "sha256"], "a" * 64))

    def test_products_csv_identity_and_merchant_cart(self):
        doc = prepare()
        row = doc["waves"][1]["rise"]
        for path, value in (
            (["product", "id"], 45),
            (["product", "stock"], 1),
            (["product", "minor"], False),
            (["product", "price"], "98000"),
            (["product", "html"], row["product"]["html"].replace("95,000", "99,000")),
            (["cart", "at"], row["saved"] - 1),
            (["cart", "end"], row["prepared"] + 1),
            (["cart", "quantity"], True),
            (["cart", "unit"], 98000),
            (["cart", "fee"], 4000),
            (["cart", "total"], 99000),
            (["cart", "until"], row["sale"] - 1),
            (["csv"], row["csv"].replace("WC-45", "WC-47")),
            (["csv"], row["csv"].replace(":::7000", ":::4000")),
            (["observed"], row["observed"] + 1),
            (["saved"], row["start"] - 1),
            (["receipt", "units"], 1),
            (["receipt", "sha256"], "0" * 64),
            (["receipt", "bytes"], 3),
            (["receipt", "end"], row["observed"] - 1),
            (["extra"], "unexpected"),
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                audit.merchant(mutate(doc, ["waves", 1, "rise", *path], value))


class Checkout(TestCase):
    def setUp(self):
        self.step, self.meta = authorized()
        self.before = self.meta["saved"] + 1370
        self.common = {
            k: self.step[k]
            for k in ("watch", "digest", "received", "rev", "end", "done")
        }

    def test_fresh_source_trace(self):
        self.assertIs(audit.checkout(self.step, self.meta), True)
        for key in self.step:
            with self.subTest(key=key), self.assertRaises(ValueError):
                audit.checkout(
                    {k: v for k, v in self.step.items() if k != key}, self.meta
                )

    def test_wait_and_late_do_not_imply_display(self):
        for reason in ("waiting", "armed", "too_late"):
            change = self.common | {"watch": audit.view(reason), "done": self.before}
            self.assertIs(audit.checkout(change, self.meta), False)
        late = self.common | {
            "evidence_at": self.step["evidence_at"],
            "evidence": self.step["evidence"],
            "confirm": audit.view("late"),
            "done": self.before,
        }
        self.assertIs(audit.checkout(late, self.meta), False)
        with self.assertRaises(ValueError):
            audit.checkout(late | {"done": self.before - 1}, self.meta)
        decline = {k: v for k, v in self.step.items() if k != "id"}
        decline.update(quote=audit.view("late"), repeat="late", done=self.before)
        self.assertIs(audit.checkout(decline, self.meta), False)
        self.assertIs(
            audit.checkout(self.step | {"id": None, "done": self.before}, self.meta),
            False,
        )

    def test_only_complete_merchant_evidence_can_authorize(self):
        held = self.common | {
            "evidence_at": self.step["evidence_at"],
            "evidence": {"status": "hold"},
            "hold": "ValueError",
        }
        self.assertIs(audit.checkout(held, self.meta), False)
        with self.assertRaises(ValueError):
            audit.checkout(held | {"id": 1}, self.meta)
        for key in ("saved", "sale", "end", "sha256", "unit", "fee", "total", "bytes"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                audit.checkout(
                    self.step, {k: v for k, v in self.meta.items() if k != key}
                )

    def test_transport_interruption_stops_chain(self):
        for key in ("evidence", "confirm", "basket", "quote", "id"):
            partial = dict(self.common, hold="TimeoutError")
            for k, v in self.step.items():
                if k == key:
                    break
                partial[k] = v
            with self.subTest(key=key):
                self.assertIs(audit.checkout(partial, self.meta), False)
                with self.assertRaises(ValueError):
                    audit.checkout(partial | {"id": 2}, self.meta)
                with self.assertRaises(ValueError):
                    audit.checkout(
                        partial | {"hold": "unexpected error message"}, self.meta
                    )

    def test_tampering_cannot_be_credited(self):
        c = self.step
        for path, value in (
            (["rev"], True),
            (["rev"], 1),
            (["end"], c["end"] + 1),
            (["digest"], "0" * 64),
            (["watch", "status"], "waiting"),
            (["watch", "claimed_ms"], c["end"] * 1000 + 1370),
            (["watch", "claimed_ms"], c["received"] - 1),
            (["watch", "sent"], True),
            (["evidence_at"], c["watch"]["claimed_ms"] - 1),
            (["evidence", "series"], "Wrong"),
            (["evidence", "sale"], c["evidence"]["sale"] + 1),
            (["evidence", "sha256"], "0" * 64),
            (["confirm", "request"], "unexpected"),
            (["confirm", "checked_ms"], self.before),
            (["confirm", "start_before_ms"], self.before + 1),
            (["ask"], c["confirm"]["checked_ms"] - 1),
            (["basket", "at"], c["ask"] - 1),
            (["basket", "end"], c["quote"]["issued_ms"] + 1),
            (["basket", "quantity"], True),
            (["basket", "fee"], 7000),
            (["basket", "stock"], 1),
            (["quote", "total"], 102000),
            (["quote", "duration_ms"], 3501),
            (["quote", "remove_by_ms"], self.meta["saved"] + 5001),
            (["quote", "issued_ms"], self.before),
            (["id"], 0),
            (["id"], True),
            (["id"], None),
            (["id"], 2**32),
            (["repeat"], "late"),
            (["hold"], "TimeoutError"),
            (["extra"], "unexpected"),
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                audit.checkout(mutate(c, path, value), self.meta)
