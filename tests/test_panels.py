import unittest

from experiments.web_panels import KEYS, OUTPUT, ROOT, render


class PanelTests(unittest.TestCase):
    def test_web_report_is_current(self):
        self.assertEqual(OUTPUT.read_bytes(), render().encode("utf-8"))
        page = (ROOT / "docs/index.html").read_text(encoding="utf-8")
        for key in KEYS:
            self.assertIn(f'<option value="{key}"', page)
