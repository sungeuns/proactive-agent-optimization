"""Keep the local navigation and the public demo independent of private files."""

import base64
import hashlib
import re
import unittest
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]


# Only the four recorded offline Android frames may be embedded as data URLs.
DEVICE_SCREENSHOTS = {
    "22a239305abb822f8c1a8897e0c94274cc434f93078e4a06a75c35862d92e0df",  # kill-panel
    "ac8854754cd9afbc5927cda75196c1f9196c64e426310ad93cbea42f921495bd",  # kill-answer
    "35d9a47482ddb45f04eb7f8cb8dd51bd47dc1845358eb87142ae3ec7bd02f3bb",  # paid-result
    "4553e381b3a6178f4a7bf78829a69c2c101da661052f5b06efdc649dae851057",  # early-cancel
}


class LocalReferences(unittest.TestCase):
    def local_path(self, url):
        parts = urlsplit(url)
        self.assertFalse(parts.scheme or parts.netloc, url)
        path = unquote(parts.path)
        self.assertTrue(path and not path.startswith("/"), url)
        return path

    def test_language_parameters_do_not_change_file_resolution(self):
        self.assertEqual(self.local_path("bindings.html?lang=ko#sdk"), "bindings.html")
        self.assertEqual(
            self.local_path("missing.html?next=index.html"), "missing.html"
        )
        for url in (
            "//outside.invalid/a.html",
            "/index.html",
            "https://outside.invalid/",
        ):
            with self.assertRaises(AssertionError):
                self.local_path(url)

    def test_markdown_targets(self):
        for directory in (
            "",
            "research",
            "pilot",
            "docs/designs",
            "optional/go",
            ".github/ISSUE_TEMPLATE",
        ):
            for doc in (ROOT / directory).glob("*.md"):
                text = doc.read_text(encoding="utf-8")
                for url in re.findall(r"\]\(([^)\s]+)\)", text):
                    if url.startswith(("https://", "http://", "#")):
                        continue
                    dest = (doc.parent / self.local_path(url)).resolve()
                    self.assertTrue(
                        dest.is_relative_to(ROOT) and dest.is_file(), (doc.name, url)
                    )

    def test_demo_works_under_project_prefix(self):
        public = ROOT / "docs"
        for page in public.glob("*.html"):
            text = page.read_text(encoding="utf-8")
            self.assertIn("connect-src 'none'", text)
            for attr, url in re.findall(r'(src|href)="([^"]+)"', text):
                if url.startswith("#") or (
                    attr == "href" and url.startswith("https://")
                ):
                    continue
                if (
                    page.name == "mobile.ko.html"
                    and attr == "src"
                    and url.startswith("data:image/png;base64,")
                ):
                    payload = base64.b64decode(url.partition(",")[2], validate=True)
                    self.assertTrue(payload.startswith(b"\x89PNG\r\n\x1a\n"))
                    self.assertIn(
                        hashlib.sha256(payload).hexdigest(), DEVICE_SCREENSHOTS
                    )
                    continue
                dest = (public / self.local_path(url)).resolve()
                self.assertTrue(
                    dest.is_relative_to(public) and dest.is_file(), (page.name, url)
                )
