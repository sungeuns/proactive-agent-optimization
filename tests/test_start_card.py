"""Check the portable merchant card and the independent rehearsal inputs."""

import base64
import hashlib
import json
import re
import unittest
from datetime import timedelta
from unittest.mock import patch

from tools import sale_times, start_card


class TestStartCard(unittest.TestCase):
    def test_card_is_fresh_and_offline(self):
        document = start_card.generate()
        self.assertEqual(document, start_card.OUTPUT.read_bytes())
        source = document.decode()
        policy = re.search(r'Content-Security-Policy" content="([^"]+)"', source)[1]
        rules = policy.split("; ")
        for key in ("default-src", "connect-src", "form-action", "base-uri"):
            self.assertIn(f"{key} 'none'", rules)
        for key in ("style", "script"):
            (snippet,) = re.findall(f"<{key}>(.*?)</{key}>", source, re.DOTALL)
            digest = hashlib.sha256(snippet.encode()).digest()
            self.assertIn(
                f"{key}-src 'sha256-{base64.b64encode(digest).decode()}'", rules
            )
        self.assertNotRegex(
            source,
            r"innerHTML|document\.write|clipboard|localStorage|sessionStorage|fetch\(|<form|<a\s|type=.file|console\.",
        )

    def test_approved_sample_only_embeds_public_data(self):
        raw = json.loads(start_card.EXAMPLE.read_bytes())
        sample = start_card.example()
        self.assertEqual(set(sample), {"sku", "feed", "saved", "at"})
        self.assertEqual(sample["sku"], raw["sku"])
        first = sale_times.parse_time(sample["feed"])
        self.assertEqual(first, sale_times.parse_time(sample["saved"]))
        self.assertEqual(first, sale_times.parse_time(raw["savedStart"]))
        self.assertTrue(sample["feed"].endswith("+09:00"))
        self.assertTrue(sample["saved"].endswith("Z"))
        self.assertEqual(first - sale_times.parse_time(sample["at"]), timedelta(days=1))
        page = start_card.generate().decode()
        for secret in (
            "offerId",
            "feedLabel",
            "contentLanguage",
            "publishStart",
            raw["offerId"],
            raw["link"],
        ):
            self.assertNotIn(secret, page)

    def test_sample_refuses_withdrawn_or_bad_input(self):
        for edit in (
            {"publishStart": False},
            {"sku": "bad product"},
            {"savedStart": "2032-01-01"},
        ):
            raw = json.loads(start_card.EXAMPLE.read_bytes()) | edit
            with patch.object(start_card, "EXAMPLE") as demo:
                demo.read_bytes.return_value = json.dumps(raw).encode()
                with self.assertRaises(ValueError):
                    start_card.generate()
