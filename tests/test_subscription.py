import base64
import copy
import io
import json
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import sub_evidence as evidence
from optional import sub_page as viewer
from optional import sub_panel as panel
from tools import sub_demo, sub_kit, sub_page

TOPIC = "https://store.example/offers"
HUB = "https://hub.example/updates"
PAGE = "https://store.example/lamp"
PAIR = {"self": TOPIC, "hub": HUB}


class TestPublisher(unittest.TestCase):
    def test_text_and_metadata(self):
        row = sub_demo.record(2)
        for typed in (False, True):
            page = sub_page.render(row, PAIR, typed)
            self.assertEqual(sub_page.read_page(page), row)
            self.assertEqual(sub_page.discover(PAGE, [], page, HUB), PAIR)
            raw = sub_page.render(row, None, typed)
            self.assertEqual(raw.split("<body>")[1], page.split("<body>")[1])
            with self.assertRaises(ValueError):
                sub_page.discover(PAGE, [], raw, HUB)
            for fields in [
                [sub_page.headers(PAIR)],
                ["</offers>; rel=self", "<" + HUB + '>; rel="hub"'],
            ]:
                self.assertEqual(sub_page.discover(PAGE, fields, raw, HUB), PAIR)

    def test_no_merging_or_untrusted_destination(self):
        html = sub_page.render(sub_demo.record(2), PAIR)
        for header in [
            "</other>; rel=self",
            "<https://elsewhere.example/offers>; rel=self, <" + HUB + ">; rel=hub",
            sub_page.headers(PAIR) + ", </other>; rel=self",
            "</page>; rel=canonical",
        ]:
            with self.assertRaises(ValueError):
                sub_page.discover(PAGE, [header], html, HUB)
        for bad in [
            html.replace(HUB, "https://other.example/updates"),
            html.replace(TOPIC, "//store.example/offers"),
            html.replace("<head>", "<head><base href='/'>"),
            html.replace("rel=", 'rel="other" rel='),
            html.replace("<head>", "<head><link rel='hub' href='/fake'>"),
            html.replace("<head>", "<head></head><body>"),
        ]:
            with self.assertRaises(ValueError):
                sub_page.discover(PAGE, [], bad, HUB)
        fields = ["</correct>; rel=self, <" + HUB + ">; rel=hub"]
        self.assertEqual(
            sub_page.discover(PAGE, fields, html, HUB)["self"],
            "https://store.example/correct",
        )

    def test_public_urls_only(self):
        for value in [
            None,
            False,
            "",
            TOPIC + "?secret=x",
            TOPIC + "#intent",
            "https://customer@store.example/x",
            "https://store.example:8443/x",
            "http://127.0.0.1:1234/home",
            TOPIC + "/../news",
            TOPIC + "\n",
            TOPIC + '"><',
            TOPIC + "%20data",
            TOPIC + ";foo",
            TOPIC + "🌎",
        ]:
            with self.assertRaises(ValueError):
                sub_page.links(value, HUB)
        with self.assertRaises(ValueError):
            sub_page.links(TOPIC, TOPIC)

    def test_embedded_kit(self):
        self.assertEqual(viewer.page(), viewer.PAGE.read_text())
        html = viewer.PAGE.read_text()
        code = html.split('id="kit">')[1].split("</script>")[0]
        archive = base64.b64decode(code, validate=True)
        self.assertEqual(archive, sub_kit.package())
        with zipfile.ZipFile(io.BytesIO(archive)) as z, TemporaryDirectory() as tmp:
            self.assertIsNone(z.testzip())
            self.assertEqual(
                set(z.namelist()),
                {
                    "__main__.py",
                    "pilot/subscribe.ko.md",
                    "examples/subscription/seller.json",
                    "tools/__init__.py",
                    "tools/basket_choice.py",
                    "tools/digest.py",
                    "tools/offer_line.py",
                    "tools/perks.py",
                    "tools/resend.py",
                    "tools/sale_times.py",
                    "tools/shipping_update.py",
                    "tools/sub_loop.py",
                    "tools/sub_page.py",
                    "tools/variants.py",
                },
            )
            z.extractall(tmp)
            data = json.loads(
                (Path(tmp) / "examples/subscription/seller.json").read_bytes()
            )
            self.assertEqual(data, sub_demo.record(2)[2])
            self.assertNotIn("approval", data)


class TestEvidence(unittest.TestCase):
    def test_initial_and_late(self):
        sample = evidence.sample()
        self.assertEqual(sample, json.loads(evidence.SAMPLE.read_bytes()))
        first = sample["initial"]["summary"]
        late = sample["late"]["summary"]
        self.assertEqual(
            [first[k]["confirmed"] for k in panel.KEYS], [7, 7, 17, 17, 10, 10, 14, 17]
        )
        self.assertEqual(
            [late[k]["confirmed"] for k in panel.KEYS], [0, 0, 4, 6, 9, 10, 11, 4]
        )
        self.assertEqual(
            [first[k]["requests"] for k in ["late", "repeat", "sync", "guard"]],
            [39, 70, 93, 97],
        )
        self.assertEqual([late[k]["requests"] for k in ("guard", "sync")], [64, 64])
        self.assertEqual(
            [first["guard"]["median"], first["repeat"]["median"]], [308, 904]
        )
        self.assertEqual(late["repeat"]["unknown"], 1)
        self.assertFalse(
            any(o["bad"] for table in (first, late) for o in table.values())
        )

    def test_cross_checks(self):
        rows = json.loads(panel.RESULT.read_bytes())["rows"]
        for n, k in [
            (4, "verification"),
            (8, "retry"),
            (0, "timing"),
            (11, "total"),
            (14, "renewal"),
            (9, "lost"),
            (15, "receipt"),
            (10, "screen"),
        ]:
            r = copy.deepcopy(rows[n])
            if k == "verification":
                r["events"]["guard"][2][1] = 100
            if k == "retry":
                r["events"]["header"].pop()
            if k == "timing":
                r["read"]["sync"]["calls"][0]["end"] = 4001
            if k == "total":
                r["control"]["quote"]["total"] += 1
            if k == "renewal":
                r["events"]["sync"] = [e for e in r["events"]["sync"] if e[1] < 1950]
            if k == "lost":
                r["events"]["header"].append(["push", 2000, 2001, 204, 365, 0])
            if k == "receipt":
                r["receipts"]["sync"] = None
            if k == "screen":
                r["screens"]["guard"]["score"]["confirmed"] = False
            with self.subTest(k=k), self.assertRaises(ValueError):
                evidence.audit(r, n)
        row = json.loads(panel.TRESULT.read_bytes())["rows"][2]
        row["read"]["sync"]["seen"].pop()
        with self.assertRaises(ValueError):
            evidence.audit(row, 2, True)
