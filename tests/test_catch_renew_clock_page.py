"""Build single-product documents from previously measured Woo fragments."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools import offerwatch_renew_clock as clock
from tools import offerwatch_renew_clock_page as page

ROOT = Path(__file__).resolve().parents[1]
DATA = json.loads((ROOT / "results/measured/catch-renew-dispatch.json").read_bytes())
SAMPLE = DATA[0]["data"]["events"][0]["slate"]["catalog"]["OW-A"]
BODY = SAMPLE["html"]
PRODUCT = SAMPLE["offer"]


def document(product=PRODUCT, sku="OW-A", body=BODY):
    return (
        f'<!doctype html>\n<html><head><meta charset="utf-8"><script type="application/ld+json">{json.dumps(product)}</script></head>\r\n'
        '<body><div class="product type-product">'
        + body
        + f'<span class="sku_wrapper">SKU: <span class="sku">{sku}</span></span></div></body></html>'
    )


class ClockPage(unittest.TestCase):
    def test_saved_components_in_reconstructed_page(self):
        count = 0
        for trial in DATA:
            for event in trial["data"]["events"]:
                for sku, row in event["slate"]["catalog"].items():
                    html = document(row["offer"], sku, row["html"])
                    self.assertIn("Offer에만", page.inspect_page(html, sku))
                    count += 1
        self.assertEqual(count, 63)

    def test_graph_and_deadline(self):
        graph = {
            "@context": "https://schema.org/",
            "@graph": [{"@type": "BreadcrumbList"}, PRODUCT],
        }
        stamp = PRODUCT["offers"][0]["validThrough"]
        body = BODY.replace("</p>", f' <time datetime="{stamp}">{stamp}</time></p>', 1)
        self.assertIn(
            "가격과 마감 일치", page.inspect_page(document(graph, body=body), "OW-A")
        )
        self.assertIn(
            "가격이 다릅니다",
            page.inspect_page(
                document(graph, body=body.replace("95,000", "90,000")), "OW-A"
            ),
        )

    def test_require_sku_on_both_paths(self):
        for actual, expected in [
            (document(), "ow-a"),
            (document(sku="OW-B"), "OW-A"),
            (document(PRODUCT | {"sku": "OW-B"}), "OW-A"),
            (document(), "*"),
            (document().replace('class="sku"', ""), "OW-A"),
        ]:
            with self.assertRaises(ValueError):
                page.inspect_page(actual, expected)

    def test_ambiguous_or_hidden(self):
        html = document()
        extra = [
            html.replace("<body>", "<body hidden>"),
            html.replace("<body>", '<body style="display:none">'),
            html.replace("<body>", '<body aria-hidden="true">'),
            html.replace('<p class="price">', '<p class="price" class="other">'),
            html.replace("<body>", '<body><div class="product"></div>'),
            html.replace("<body>", '<body><p class="price">95,000</p>'),
            html.replace(
                "<body>", '<body><span class="woocommerce-Price-amount">foo</span>'
            ),
            html.replace("<body>", '<body><meta itemprop="price" content="1">'),
            html.replace("<body>", "<body><template>").replace(
                "</body>", "</template></body>"
            ),
            html.replace("application/ld+json", "text/plain"),
            html.replace("<script", '<script src="https://example.invalid/not-loaded"'),
            html.replace('"sku":', '"sku": "OW-A", "sku":'),
            html.replace("</p>", ""),
            html * 2,
            document(PRODUCT | {"offers": PRODUCT["offers"] * 2}),
            document(PRODUCT | {"hasVariant": []}),
            document({"@context": "https://schema.org/", "@graph": [PRODUCT, PRODUCT]}),
            " " * (page.MAX_BYTES + 1) + html,
        ]
        for i, text in enumerate(extra):
            with self.subTest(i=i), self.assertRaises(ValueError):
                page.inspect_page(text, "OW-A")

    def test_agent_kit_cli(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for target, source in (("page.py", page), ("clock.py", clock)):
                (root / target).write_bytes(Path(source.__file__).read_bytes())
            (root / "demo.html").write_text(
                document().replace(
                    "<body>", '<body><script>throw Error("not executed")</script>'
                ),
                encoding="utf8",
            )
            for sku, rc in (("OW-A", 0), ("private-key", 2)):
                result = subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-S",
                        "page.py",
                        "--sku",
                        sku,
                        "demo.html",
                    ],
                    cwd=root,
                    capture_output=True,
                    check=False,
                    timeout=5,
                )
                self.assertEqual(result.returncode, rc)
                if rc == 0:
                    self.assertIn("Offer에만", result.stdout.decode())
                for token in [
                    b"private-key",
                    b"offerwatch.invalid",
                    b"Traceback",
                    b"not executed",
                ]:
                    self.assertNotIn(token, result.stdout + result.stderr)
            self.assertEqual(len(list(root.iterdir())), 3)
