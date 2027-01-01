"""Re-read the observed hashtag in manager-authored product descriptions."""

import json
import unittest

from optional.store_return import ROUTES
from optional.store_return_cue import OUT, cue, validate


class CueReturn(unittest.TestCase):
    def test_visible_cue(self):
        data = json.loads(OUT.read_bytes())
        summary = validate(data)
        self.assertEqual(set(summary), set(ROUTES))
        self.assertEqual(data["summary"], summary)
        self.assertIn("행사 #<span>lamp-dec</span>", cue())
        self.assertEqual(data["write"]["products"]["P-BOTH"]["status"], 200)
        for key, read in summary.items():
            self.assertTrue(read["same_sentence"])
            self.assertEqual(read["hash_count"], 1)
            self.assertEqual(read["literal"], key in {"page", "api", "saved"})
            self.assertEqual(
                read["same_html_trimmed"],
                key in {"page", "api", "saved", "rss2", "atom"},
            )
