"""Local batch privacy, limits, and all decision labels."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_clock as clock
from tools import offerwatch_renew_clock_batch as batch
from tools import offerwatch_renew_clock_page as page

ROOT = Path(__file__).resolve().parents[1]
SKU = "WH-PRIVATE"
ROW = {"sku": SKU, "file": "private.htm"}
HTML, OFFER = json.loads(
    (ROOT / "results/measured/catch-renew-markup.json").read_bytes()
)["fragments"][:2]


def sample(html=HTML, raw=OFFER):
    obj = {
        "@context": "https://schema.org/",
        "@type": "Product",
        "sku": SKU,
        "offers": [json.loads(raw)],
    }
    return f'<div class="product"><p class="price">{html}</p><span class="sku">{SKU}</span></div><script type="application/ld+json">{json.dumps(obj)}</script>'


class ClockBatch(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name).resolve()
        self.manifest = self.root / "input-private.json"
        self.file = self.root / ROW["file"]
        self.file.write_text(sample())
        self.write([ROW])

    def write(self, doc):
        self.manifest.write_text(json.dumps(doc))

    def test_every_decision(self):
        obj = json.loads(OFFER)
        end = obj.pop("validThrough")
        no_clock = json.dumps(obj)
        timed = HTML + f' <time datetime="{end}">{end}</time>'
        rows = {
            "only_offer": sample(),
            "only_html": sample(timed, no_clock),
            "missing": sample(HTML, no_clock),
            "price_mismatch": sample(HTML.replace("95,000", "95,100")),
            "mismatch": sample(timed.replace("+09:00", "+08:00")),
            "aligned": sample(timed),
            "unsupported": sample().replace(SKU, "OTHER"),
        }
        for i, document in enumerate(rows.values()):
            (self.root / f"demo{i}.HTML").write_text(document)
        self.write([{"sku": SKU, "file": f"demo{i}.HTML"} for i in range(len(rows))])
        counts = dict.fromkeys(rows, 1)
        self.assertEqual(batch.audit(self.manifest, True), counts)
        self.assertEqual(
            batch.audit(self.manifest),
            {
                "counts": counts,
                "rows": [
                    {"index": i, "decision": name} for i, name in enumerate(rows, 1)
                ],
            },
        )

    def test_file_and_manifest_limits(self):
        self.write([ROW, ROW])
        with (
            patch.object(batch, "TOTAL_LIMIT", 2 * self.file.stat().st_size - 1),
            self.assertRaises(ValueError),
        ):
            batch.audit(self.manifest)
        self.file.write_bytes(b" " * (page.MAX_BYTES + 1))
        with self.assertRaises(ValueError):
            batch.audit(self.manifest)
        self.manifest.write_bytes(b" " * (batch.MANIFEST_LIMIT + 1))
        with self.assertRaises(ValueError):
            batch.audit(self.manifest)

    def test_malformed_paths_and_types(self):
        for name in [
            "../secret.html",
            "sub/f.html",
            "f..htm",
            r"sub\f.html",
            ".htm",
            "CON.html",
            "missing.txt",
            "file:///tmp/a.html",
            "/tmp/a.htm",
            "x.html\x00",
            "a.Ktm",
            1,
        ]:
            self.write([{**ROW, "file": name}])
            with self.assertRaises(ValueError):
                batch.audit(self.manifest)
        for obj in [
            [],
            ROW,
            [ROW] * 1001,
            [None],
            [{**ROW, "sku": 3}],
            [{**ROW, "token": "private"}],
        ]:
            self.write(obj)
            with self.assertRaises(ValueError):
                batch.audit(self.manifest)
        self.manifest.write_text('[{"sku":"foo","sku":"A","file":"x.html"}]')
        with self.assertRaises(ValueError):
            batch.audit(self.manifest)

    def test_unreadable_rows_keep_indices(self):
        self.file.write_bytes(b"\xff")
        self.write([ROW] * 999 + [{**ROW, "file": "no.html"}])
        out = batch.audit(self.manifest)
        self.assertEqual(out["counts"]["unsupported"], 1000)
        self.assertEqual(out["rows"][-1], {"index": 1000, "decision": "unsupported"})

    @unittest.skipUnless(os.name == "posix", "Unix links")
    def test_links(self):
        src = self.file.rename(self.root / "original.html")
        self.file.symlink_to(src)
        with self.assertRaises(ValueError):
            batch.audit(self.manifest)
        self.file.unlink()
        self.file.hardlink_to(src)
        with self.assertRaises(ValueError):
            batch.audit(self.manifest)
        link = self.root / "other.json"
        link.symlink_to(self.manifest)
        with self.assertRaises(ValueError):
            batch.audit(link)

    def test_zip_cli(self):
        for target, source in [("page", page), ("batch", batch), ("clock", clock)]:
            (self.root / (target + ".py")).write_bytes(
                Path(source.__file__).read_bytes()
            )
        cmd = [sys.executable, "-I", "-B", "-S", "batch.py", self.manifest.name]
        expected = batch.audit(self.manifest)
        for flags, status in [([], 0), (["--summary"], 0), (["--private"], 2), ([], 2)]:
            if status and not flags:
                self.write([{**ROW, "file": "../private.html"}])
            res = subprocess.run(
                [*cmd, *flags],
                cwd=self.root,
                capture_output=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(res.returncode, status)
            if status:
                self.assertEqual(res.stderr.decode().strip(), batch.ERROR)
                self.assertEqual(res.stdout, b"")
            else:
                self.assertEqual(
                    json.loads(res.stdout), expected["counts"] if flags else expected
                )
            for leak in [b"private", b"PRIVATE", b"95000", b"Traceback"]:
                self.assertNotIn(leak, res.stdout + res.stderr)
