import io
import unittest
import zipfile

from optional import roster
from tools import roster_kit as kit
from tools import roster_page as page


class Roster(unittest.TestCase):
    def setUp(self):
        self.data = roster.load()
        self.t = self.data["trials"][5]

    def test_paired(self):
        stats = roster.check(self.data)
        self.assertEqual([stats[k]["hits"] for k in roster.MODES], [1, 1, 12, 12, 12])
        self.assertEqual(
            sum(t["modes"]["roster"]["chosen"] for t in self.data["trials"]), 78
        )
        self.assertEqual(stats["roster"]["bytes"] - stats["json"]["bytes"], 192)

    def test_early(self):
        self.t["modes"]["table"]["visible"] = 499
        with self.assertRaises(ValueError):
            roster.check(self.data)

    def test_missing_comparator(self):
        del self.t["modes"]["direct"]
        with self.assertRaises(ValueError):
            roster.check(self.data)

    def test_changed_truth(self):
        self.t["reference"][0] = [10000, 0, 90200]
        with self.assertRaises(ValueError):
            roster.check(self.data)

    def test_exposure(self):
        self.data["sample"]["code"] = "private"
        with self.assertRaises(ValueError):
            roster.check(self.data)

    def test_packet(self):
        self.t["secondReader"][0] = 30
        with self.assertRaises(ValueError):
            roster.check(self.data)

    def test_revocation(self):
        self.data["controls"]["revoked"] = "issued"
        with self.assertRaises(ValueError):
            roster.check(self.data)

    def test_page_and_kit(self):
        with zipfile.ZipFile(io.BytesIO(kit.package())) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.read(kit.NAME + "/docs/roster.ko.html"), page.render())
            self.assertFalse(any("results/" in member for member in z.namelist()))

    def test_escaping(self):
        text = roster.table(
            {"rows": [[1, "</td><script>", "/", 100, 0]], "label": "A&B"}
        )
        self.assertNotIn("<script>", text)
        self.assertIn("A&amp;B", text)
