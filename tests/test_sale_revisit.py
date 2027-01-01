"""Merchant and receiver checks using only local captures, including a price-ID tie."""

import json
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from optional import unseen_agent as agent
from optional import unseen_readers as r
from tools import card_kit
from tools import sale_card as card
from tools import sale_pair as pair

RESULTS = agent.REPORT.parent
FIRST = card.render(agent.START)
CURRENT = r.values("tie", "cut")


def reviews():
    receipt = json.loads(agent.REPORT.read_bytes())
    notices = dict(
        zip(agent.keys(agent.source()), receipt["capture"]["fetched"], strict=True)
    )
    for (slug, arm, phase, mode), row in notices.items():
        if arm == "cue" and phase == "start":
            yield mode, row["text"], notices[slug, arm, "cut", mode]["text"]


class ReturnVisit(unittest.TestCase):
    def test_cue_text_only_after_real_storage_and_agent_extraction(self):
        totals = Counter()
        for mode, old, new in reviews():
            with self.assertRaises(ValueError):
                card.reread(FIRST, old, new)
            result = card.reread(FIRST, old, new, cue_text=True)
            self.assertEqual(result["public_offer"], CURRENT)
            self.assertTrue(result["same_campaign_label"])
            self.assertTrue(result["needs_live_check"])
            self.assertEqual(result["changed"], ["price", "validThrough"])
            totals[mode] += 1
        self.assertEqual(totals, {"text": 28, "markdown": 28})

    def test_seller_layouts_markup_and_plain_return(self):
        for layout in card.LAYOUTS:
            a = card.render(agent.START, "cue", layout)
            self.assertEqual(card.inspect_card(a), agent.START)
            self.assertEqual(len(a), len(card.render(agent.START, "plain", layout)) + 1)
            if layout == "en":
                self.assertTrue(a.endswith("KRW</span></p>"))
            else:
                self.assertEqual(
                    a.replace("#", ""), card.render(agent.START, "plain", layout)
                )
            b = card.render(CURRENT, "cue", layout)
            parsed = pair.unpack(b)
            visible = parsed.gaps[0] + "".join(
                parsed.items[i][2] + parsed.gaps[i + 1] for i in range(6)
            )
            self.assertEqual(card.reread(FIRST, a, visible)["public_offer"], CURRENT)
            self.assertEqual(card.from_text(visible), CURRENT)
            self.assertEqual(
                card.compare(a, visible)["changed"], ["price", "validThrough"]
            )

    def test_unsupported_control_and_truncation(self):
        _, old, new = next(reviews())
        for bad in (
            old + old,
            old + " 23000",
            old.replace("#", ""),
            old.replace("#", "##"),
            old.replace("#105000", "#1050007"),
            old.replace("105000원", "195000원"),
            "\u202e" + old,
            "<p>" + old + "</p>",
            old + "x" * 8193,
        ):
            with self.assertRaises(ValueError):
                card.reread(FIRST, bad, new, cue_text=True)
        for broken in (
            new + new,
            "취소 " + new,
            new[:-1],
            new.replace("KRW", "USD"),
            new.replace("LT-83", "LT-84"),
            new.replace("KRW", "K\u200dRW"),
        ):
            with self.assertRaises(ValueError):
                card.reread(FIRST, old, broken, cue_text=True)
        start = "LT-83 #105000 2027-03-01T09:00:00Z 2027-03-02T11:00:10Z KRW 105000"
        with self.assertRaises(ValueError):
            card.reread(FIRST, start, start[:-1], cue_text=True)

    def test_holding_competing_or_unsafe_markup(self):
        first = card.render(agent.START, "cue")
        for bad in (
            first.replace(">105000<", ">105100<"),
            first.replace("<p>", "<p hidden>"),
            first + "<img>",
            first.replace("#", "##"),
            first.replace("행사 #", "행사 "),
        ):
            with self.assertRaises(ValueError):
                card.reread(FIRST, bad, "ignored")
        d = card.render(agent.START)
        for bad in (
            d.replace('data-ow-field="price"', 'data-ow-field="sku"'),
            d.replace("<span", "<span hidden"),
            d + d,
        ):
            with self.assertRaises(ValueError):
                pair.marked(bad)

    def test_check_public_simple_listing(self):
        for step, end, expected in (
            ("joint", "13:55:39", []),
            ("end", "13:25:39", ["price", "validThrough"]),
            ("raise", "13:44:39", ["price", "validThrough"]),
            ("deadline", "13:44:39", ["validThrough"]),
        ):
            raw = (RESULTS / f"store-return-{step}.json").read_text()
            state = card.store_review(raw, 14, "P-BOTH", "2030-08-31T" + end + "Z")
            self.assertEqual(state["differences"], expected)
            self.assertTrue(state["needs_live_check"])
            self.assertEqual(state["end_source"], "operator")
        snapshot = json.loads(raw)
        self.assertEqual(card.store_review(raw, 14, "P-BOTH")["end_source"], "missing")
        for bad in (
            {"sku": "other"},
            {"id": True},
            {"id": 15},
            {"type": "variable"},
            {"on_sale": 1},
            {"description": None},
            {"prices": snapshot["prices"] | {"currency_minor_unit": False}},
            {"prices": snapshot["prices"] | {"currency_code": "USD"}},
        ):
            with self.assertRaises(ValueError):
                card.store_review(json.dumps(snapshot | bad), 14, "P-BOTH")
        with self.assertRaises(ValueError):
            card.store_review('{"id":14,' + raw[1:], 14, "P-BOTH")
        changed = json.dumps(snapshot | {"on_sale": False, "is_in_stock": False})
        self.assertEqual(
            card.store_review(changed, 14, "P-BOTH")["differences"],
            ["sale", "availability"],
        )

    def test_kit_without_extraction(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kit = root / "offer.zip"
            kit.write_bytes(card_kit.package())

            def run(code, *args):
                p = subprocess.run(
                    [sys.executable, "-B", "-I", kit, *args],
                    cwd=root,
                    check=False,
                    capture_output=True,
                    timeout=15,
                )
                self.assertEqual(p.returncode, code, p.stderr)
                return json.loads(p.stdout) if p.stdout else None

            _, old, new = next(reviews())
            for k, v in (("initial", FIRST), ("previous", old), ("latest", new)):
                (root / k).write_text(v, encoding="utf-8")
            read = ("reread", "initial", "previous", "latest")
            run(1, *read)
            self.assertEqual(run(0, *read, "--cue-text")["public_offer"], CURRENT)
            check = ("store", RESULTS / "store-return-deadline.json", "14", "P-BOTH")
            self.assertEqual(run(3, *check)["end_source"], "missing")
            run(2, *check, "--end", "2030-08-31T13:44:39Z")
            run(
                0,
                "store",
                RESULTS / "store-return-joint.json",
                "14",
                "P-BOTH",
                "--end",
                "2030-08-31T22:55:39+09:00",
            )
