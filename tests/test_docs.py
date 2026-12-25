"""Keep the local navigation and the public demo independent of private files."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class LocalReferences(unittest.TestCase):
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
                    dest = (doc.parent / url.split("#")[0]).resolve()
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
                dest = (public / url.split("#")[0]).resolve()
                self.assertTrue(
                    dest.is_relative_to(public) and dest.is_file(), (page.name, url)
                )
