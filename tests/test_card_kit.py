import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from tools import card_kit


class IndependentKit(unittest.TestCase):
    def test_single_html_local_archive(self):
        content = card_kit.package()
        self.assertEqual(content, card_kit.package())
        with zipfile.ZipFile(io.BytesIO(content)) as bundle:
            self.assertIsNone(bundle.testzip())
            self.assertEqual(
                set(bundle.namelist()),
                {
                    "OfferWatch.html",
                    "Activation.html",
                    "tools/sale_wake.py",
                    "tools/delivery_check.py",
                    "tools/board.py",
                    "tools/publish_board.py",
                    "tools/pulse.py",
                    "tools/woo_watch.py",
                    "README.ko.txt",
                    "__main__.py",
                    "tools/__init__.py",
                    "tools/sale_card.py",
                    "tools/sale_pair.py",
                    "tools/sale_times.py",
                    "tools/offer.html",
                    "tools/sentence.txt",
                },
            )
            page = bundle.read("OfferWatch.html").decode()
            self.assertNotIn("window.ko.html", page)
            self.assertIn("connect-src 'none'", page)
            self.assertNotIn("<script src", page)

    def test_launch_without_install_or_extraction(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = root / "OfferWatch-Card.zip"
            archive.write_bytes(card_kit.package())

            def run(*argv):
                return subprocess.run(
                    [sys.executable, "-I", "-B", archive, *argv],
                    cwd=temp,
                    check=True,
                    capture_output=True,
                    timeout=15,
                ).stdout

            self.assertTrue(json.loads(run("demo"))["match"])
            self.assertEqual(list(root.iterdir()), [archive])
            receipt = run(
                "create",
                "LAMP-1",
                "event-4",
                "95000",
                "2027-01-18T09:00:00+09:00",
                "2027-01-19T09:00:00+09:00",
            )
            (root / "sample.html").write_bytes(receipt)
            offer = json.loads(run("check", "sample.html"))["public_offer"]
            self.assertEqual(offer["validFrom"], "2027-01-18T00:00:00Z")
            self.assertTrue(
                json.loads(run("compare", "sample.html", "sample.html"))["match"]
            )
