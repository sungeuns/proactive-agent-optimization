"""Offline contract between the standalone seller exports and local grant filter."""

import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tools import board
from tools import lead_reader as reader

ROOT = Path(__file__).resolve().parents[1]
SHOP = "https://offerwatch.invalid"
AT = 1798286778


def page(at=AT):
    return {
        "format": board.VERSION,
        "origin": SHOP,
        "read": at,
        "rows": [
            [13, "D", 1, 0, at + 900],
            [12, "C", 98, 3, at + 900],
            [10, "A", 97, 3, at + 900],
        ],
    }


def grant(at=AT):
    return {
        "origin": SHOP,
        "until": at + 400,
        "watch": [[12, "C", 100], [10, "A", 100], [11, "B", 200]],
    }


class LeadReader(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Local seller JavaScript runtime")
    def test_full_woo_csv_through_seller_and_reader(self):
        data = ROOT / "results"
        phases = json.loads((data / "lead-woo.json").read_bytes())["phases"]
        current = (data / "lead-woo-sale.csv").read_text(encoding="utf-8-sig")
        ids = [*range(10, 17), 25, *range(27, 33)]
        program = """
        const L=require('./tools/lead.js'), p=JSON.parse(require('fs').readFileSync(0,'utf8'));
        const data=L.build(p,L.stamp(p.at));
        console.log(JSON.stringify(['id','drop','total'].map(order=>L.output(data,order))));
        """
        for name, fee in (("sale", 4000), ("shipping", 2500)):
            phase = phases[name]
            at = phase["export"]["at"]
            stamp = datetime.fromtimestamp(at, timezone(timedelta(hours=9)))
            carts = [phase["carts"][str(i)]["cart"] for i in ids]
            watch = [[c["id"], c["sku"], 100000] for c in carts]
            payload = {
                "shop": SHOP,
                "mode": "first",
                "current": current,
                "fee": str(fee),
                "free": "100000",
                "at": stamp.strftime("%Y-%m-%d %H:%M:%S"),
                "approved": "\n".join(f"{i} {sku}" for i, sku, _ in watch),
            }
            raw = subprocess.check_output(
                ["node", "-e", program],
                cwd=ROOT,
                input=json.dumps(payload).encode(),
                timeout=8,
            )
            permission = {"origin": SHOP, "watch": watch, "until": at + 120}
            expected = [
                [c["id"], c["sku"], c["unit"], c["shipping"], at + 120]
                for c in carts
                if c["total"] <= 100000
            ]
            self.assertEqual(11 in [r[0] for r in expected], name == "shipping")
            for output in json.loads(raw):
                for key in ("html", "json"):
                    result = reader.select(output[key].encode(), permission, at)
                    self.assertEqual(result, {"needs_cart": expected, "missing": []})

    def test_delivered_cap_missing_unapproved_and_earlier_expiry(self):
        for encode in (board.encode, board.visible):
            doc = encode(page())
            self.assertEqual(
                reader.select(doc, grant(), AT),
                {"needs_cart": [[10, "A", 97, 3, AT + 400]], "missing": [11]},
            )
            longer = grant() | {"until": AT + 901}
            self.assertEqual(
                reader.select(doc, longer, AT + 899)["needs_cart"],
                [[10, "A", 97, 3, AT + 900]],
            )
            for now in (AT - 1, AT + 900):
                with self.assertRaises(ValueError):
                    reader.select(doc, longer, now)

    def test_100_valid_rows_and_one_too_many(self):
        rows = [[i, f"X{i}", 1, 0, AT + 900] for i in range(100, 0, -1)]
        watches = [r[:3] for r in rows]
        auth = grant() | {"watch": watches}
        for encode in (board.encode, board.visible):
            raw = encode(page() | {"rows": rows})
            result = reader.select(raw, auth, AT)
            self.assertEqual([r[0] for r in result["needs_cart"]], list(range(1, 101)))
            extra = page() | {"rows": rows + [[101, "X101", 1, 0, AT + 900]]}
            with self.assertRaises(ValueError):
                reader.select(encode(extra), auth, AT)
            with self.assertRaises(ValueError):
                reader.select(raw, auth | {"watch": watches + [[101, "X101", 1]]}, AT)

    def test_invalid_authorization(self):
        a = [10, "A", 100]
        invalid = (
            [],
            [a, [10, "B", 1]],
            [a, [11, "a", 1]],
            [[10, "a", 1]],
            [[True, "A", 1]],
            [a[:2]],
        )
        invalid += tuple([[10, "A", cap]] for cap in (True, 0, 1.5))
        patches = [{"until": AT}, {"until": True}, {"notify": True}]
        for patch in patches + [{"watch": w} for w in invalid]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                reader.select(board.encode(page()), grant() | patch, AT)

    def test_origin_is_exact_and_valid_even_when_both_files_agree(self):
        for encode in (board.encode, board.visible):
            for root in (
                "http://shop.invalid",
                SHOP + "/",
                SHOP + "@other.invalid",
                "https://localhost",
            ):
                raw = encode(page() | {"origin": root})
                with self.assertRaises(ValueError):
                    reader.select(raw, grant() | {"origin": root}, AT)
            wrong = encode(page() | {"origin": SHOP + ".other.invalid"})
            with self.assertRaises(ValueError):
                reader.select(wrong, grant(), AT)

    def test_invalid_unwatched_or_duplicate_row_rejects_entire_file(self):
        rows = page()["rows"]
        for i, value in [
            (0, 10),
            (1, "a"),
            (1, "0"),
            (1, "X" * 49),
            (2, 0),
            (3, -1),
            (4, AT),
            (4, AT + 901),
        ]:
            bad = rows[0].copy()
            bad[i] = value
            for encode in (board.encode, board.visible):
                raw = encode(page() | {"rows": rows[1:] + [bad]})
                with self.subTest(i=i, value=value), self.assertRaises(ValueError):
                    reader.select(raw, grant(), AT)

    def test_partial_and_noncanonical_input(self):
        js, html = board.encode(page()), board.visible(page())
        for raw in (
            js[:-3],
            html[:-3],
            html + b"extra",
            html.replace(b"</pre>", b"<script>ignored()</script></pre>"),
            html.replace(b"SKU", b"sku"),
            html.replace(b"97", b"097"),
            html.replace(b"\t97", b""),
            board.visible(page(), False),
            b"\xff",
            b"[]",
            b'{"read":1,' + js[1:],
            js.replace(b"97,3", b"97,false"),
            js.replace(b"97,3", b"97.0,3"),
            board.encode(page() | {"format": "other"}),
            board.encode(page() | {"rows": []}),
            board.encode(page() | {"secret": "x"}),
            js + b" " * reader.MAX,
        ):
            with self.subTest(prefix=raw[:32]), self.assertRaises(ValueError):
                reader.select(raw, grant(), AT)

    def test_standalone_cli_and_private_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            public = Path(tmp) / "store.html"
            local = Path(tmp) / "private-grant.json"

            def run():
                return subprocess.run(
                    [sys.executable, "-I", "-B", reader.__file__, public, local],
                    cwd=tmp,
                    check=False,
                    capture_output=True,
                    timeout=5,
                )

            now = int(time.time())
            public.write_bytes(board.visible(page(now)))
            raw = json.dumps(grant(now)).encode()
            local.write_bytes(raw.ljust(reader.MAX, b" "))
            ok = run()
            self.assertEqual((ok.returncode, ok.stderr), (0, b""))
            self.assertEqual(
                json.loads(ok.stdout),
                {"needs_cart": [[10, "A", 97, 3, now + 400]], "missing": [11]},
            )
            for bad in (
                b'{"origin":"secret",' + raw[1:],
                raw.ljust(reader.MAX + 1, b" "),
                None,
            ):
                if bad is None:
                    local.unlink()
                else:
                    local.write_bytes(bad)
                failure = run()
                self.assertEqual((failure.returncode, failure.stdout), (2, b""))
                self.assertIn(b"Unverified", failure.stderr)
                for fragment in (b"secret", b"private-grant", b"Traceback"):
                    self.assertNotIn(fragment, failure.stderr)
