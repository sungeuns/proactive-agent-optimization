import copy
import json
import unittest
from pathlib import Path

from tools import digest as d
from tools import digest_groups as g

DIR = Path(__file__).resolve().parents[1] / "examples/digest"
PRICES = g.read(DIR / "prices.json")
PUBLIC = g.read(DIR / "public.json")
SELLER = g.read(DIR / "seller.json")
LOCAL = g.read(DIR / "local.json")


class Publication(unittest.TestCase):
    def test_every_possible_cut(self):
        for fmt in d.OUTPUTS:
            body = d.render(PRICES, fmt)
            self.assertTrue(body.endswith("\r\n"))
            before = 0
            for cap in range(1, len(body) + 1):
                seen = d.inspect(body, fmt, cap)
                self.assertEqual(
                    [[k, p] for k, p in seen.items()], PRICES["offers"][: len(seen)]
                )
                self.assertLessEqual(before, len(seen))
                if before != len(seen):
                    self.assertTrue(body[:cap].endswith("\r\n"))
                before = len(seen)
            self.assertEqual(before, 4)

    def test_invalid_payloads(self):
        for change in (
            {"private": True},
            {"until": "2030-02-29T00:00:00Z"},
            {"offers": [["<input>", 1000]]},
            {"offers": [["YES", True]]},
            {"offers": [["A", 10], ["A", 10]]},
            {"offers": [["A", 1000000000]]},
            {"offers": []},
            {"offers": [[f"SKU-{i}", 90000] for i in range(1001)]},
        ):
            with self.assertRaises(ValueError):
                d.render(PRICES | change, "table")
        for n in (0, True, -1, 1048577):
            with self.assertRaises(ValueError):
                d.report(PRICES, n)

    def test_visible_disagreement(self):
        for k in ("inline", "lead", "tail"):
            raw = d.render(PRICES, k).replace("120001", "100001", 1)
            with self.assertRaises(ValueError):
                d.inspect(raw, k, len(raw))
        html = d.render(PRICES, "html")
        with self.assertRaises(ValueError):
            d.inspect(html + html, "html", 2 * len(html))
        with self.assertRaises(ValueError):
            d.inspect(html.replace("2030-", "2031-", 1), "html", len(html))

    def test_example(self):
        self.assertEqual(
            [v["visible"] for v in d.report(PRICES, 160).values()], [2, 1, 2, 2, 4, 4]
        )
        self.assertEqual(g.publish(SELLER), PUBLIC)
        result = g.pick(LOCAL, PUBLIC)
        self.assertEqual(
            result,
            {
                "status": "recheck",
                "until": SELLER["until"],
                "pages": 3,
                "relevant_pages": 1,
                "body_bytes": 334,
                "relevant_bytes": 97,
                "hints": [["UTC", 100000]],
                "absent": ["LAB-5"],
            },
        )
        self.assertEqual(
            g.pick(LOCAL | {"at": SELLER["until"]}, PUBLIC), {"status": "expired"}
        )
        for other in ({"width": 3}, {"catalog": ["A", *LOCAL["catalog"]]}):
            self.assertEqual(g.pick(LOCAL | other, PUBLIC), {"status": "reconfirm"})

    def test_assignment_fixed_even_when_pages_empty(self):
        only = g.publish(SELLER | {"offers": [["UTC", 100000]]})
        self.assertEqual(only["pages"], PUBLIC["pages"][-1:])
        self.assertEqual(g.pick(LOCAL, only)["relevant_pages"], 1)
        no = g.pick(LOCAL, g.publish(SELLER | {"offers": [["LAB-1", 100001]]}))
        self.assertFalse(no["hints"])
        self.assertEqual(no["relevant_pages"], 0)

    def test_missing_content_and_conflicts(self):
        for edit in (
            lambda x: x["pages"].pop(0),
            lambda x: x.update(count=True),
            lambda x: x["pages"].reverse(),
            lambda x: x["pages"][2].update(group=2),
            lambda x: x["pages"][0].update(count=0),
            lambda x: x["pages"][2].update(body=x["pages"][2]["body"][:-2]),
            lambda x: x["pages"][0].update(
                body=x["pages"][0]["body"].replace("LAB-1", "UTC")
            ),
            lambda x: x.update(until="2031-02-10T03:00:00Z"),
        ):
            packet = copy.deepcopy(PUBLIC)
            edit(packet)
            with self.assertRaises(ValueError):
                g.pick(LOCAL, packet)
        for mod in (
            {"width": 0},
            {"limit": 100},
            {"catalog": list(reversed(SELLER["catalog"]))},
            {"offers": [["UTC", 101], ["UTC", 105]]},
            {"offers": [["OTHER", 123]]},
        ):
            with self.assertRaises(ValueError):
                g.publish(SELLER | mod)
        for mod in (
            {"synthetic_approved": False},
            {"watch": ["UTC", "UTC"]},
            {"watch": ["OTHER"]},
        ):
            with self.assertRaises(ValueError):
                g.pick(LOCAL | mod, PUBLIC)

    def test_sizes_and_private_filter(self):
        keys = [f"SKU-{i:05}" for i in range(10709)]
        seller = SELLER | {
            "catalog": keys,
            "width": 384,
            "offers": [[k, 100000 + i] for i, k in enumerate(keys)],
        }
        published = g.publish(seller)
        self.assertTrue(all(len(page["body"]) <= 20000 for page in published["pages"]))
        local = LOCAL | {"watch": [keys[-1], keys[30]], "catalog": keys, "width": 384}
        result = g.pick(local, published)
        self.assertEqual((result["pages"], result["relevant_pages"]), (28, 2))
        self.assertEqual(
            result["hints"], [["SKU-10708", 110708], ["SKU-00030", 100030]]
        )
        self.assertNotIn("watch", json.dumps(published))


class Focus(unittest.TestCase):
    def test_all_formatted_downloads(self):
        from tools import digest_focus as f

        local = g.read(DIR / "approved.json")
        for name in d.OUTPUTS:
            saved = d.render(PRICES, name).encode()
            for raw in (saved, saved[:-2], saved.replace(b"\r\n", b"\n")):
                result = f.focus(local, raw, name, 4)
                self.assertEqual(result["hints"], [["UTC", 100000]])
                self.assertEqual(result["absent"], ["LAB-5"])
                self.assertEqual(
                    f.focus(local | {"at": PRICES["until"]}, raw, name, 4),
                    {"status": "expired"},
                )
            for bad in (
                saved[:-3],
                saved + b"\n",
                saved.split(b"\r\n")[0],
                saved.replace(b"\r\n", b"\n", 1),
            ):
                with self.assertRaises(ValueError):
                    f.complete(bad, name, 4)
            with self.assertRaises(ValueError):
                f.complete(saved, name, 3)
            with self.assertRaises(ValueError):
                f.focus(local | {"synthetic_approved": False}, saved, name, 4)
        self.assertEqual(
            f.complete((DIR / "compact.html").read_bytes(), "compact", 4), PRICES
        )

    def test_missing_whole_rows_and_columns(self):
        from tools import digest_focus as f

        for name in d.OUTPUTS:
            text = d.render(PRICES, name)
            smaller = d.render(PRICES | {"offers": PRICES["offers"][:-1]}, name)
            with self.assertRaises(ValueError):
                f.complete(smaller.encode(), name, 4)
            if name in ("inline", "tail", "lead"):
                with self.assertRaises(ValueError):
                    f.complete(text.rsplit("\r\n", 2)[0].encode(), name, 4)
