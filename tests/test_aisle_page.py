import unittest

from tools import aisle_page


class AislePage(unittest.TestCase):
    def test_standalone(self):
        body = aisle_page.build()
        self.assertEqual(aisle_page.PAGE.read_bytes(), body)
        page = body.decode()
        for directive in (
            "default-src 'none'",
            "connect-src 'none'",
            "form-action 'none'",
            "base-uri 'none'",
        ):
            self.assertIn(directive, page)
        self.assertIn("const SAMPLE_CSV =", page)
        self.assertIn("LAMP", page)
        self.assertNotRegex(
            page,
            r"@(STYLE|TWIN|PATIENCE|AISLE|ARCHIVE|SAMPLE|UI|WHEN_PANEL|WHEN_UI|WHEN|MEND|CARRY|CARRY_PANEL|CARRY_UI|LAUNCH)@|<script[^>]* src=|localStorage|sessionStorage",
        )
