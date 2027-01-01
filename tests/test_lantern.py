import base64
import io
import re
import unittest
import zipfile

from optional import lantern as l
from optional import lantern_retry as retry
from tools import lantern_plugin as plugin
from tools import roster_page as page


class Lantern(unittest.TestCase):
    def setUp(self):
        self.data = l.load()
        self.t = {t["name"]: t for t in self.data["trials"]}

    def test_private(self):
        self.t["plus"]["targets"].append(10)
        with self.assertRaises(ValueError):
            l.check(self.data)

    def test_positive_check_required(self):
        self.t["person"]["proof"] = None
        with self.assertRaises(ValueError):
            l.check(self.data)

    def test_used_never_displayed(self):
        self.t["used"]["shown"] = [6, 94200]
        with self.assertRaises(ValueError):
            l.check(self.data)

    def test_revoke(self):
        self.t["revoke"]["reads"] = 2
        with self.assertRaises(ValueError):
            l.check(self.data)

    def test_outside_and_hold(self):
        self.assertEqual(self.t["unlisted"]["targets"], [])
        self.assertIsNone(self.t["spent"]["targets"])
        self.t["unlisted"]["targets"] = None
        with self.assertRaises(ValueError):
            l.check(self.data)

    def test_not_a_good_frame(self):
        self.t["both"]["visible"] = 499
        with self.assertRaises(ValueError):
            l.check(self.data)

    def test_candidate_changed(self):
        self.t["reopen"]["final"] = [12, 99000]
        with self.assertRaises(ValueError):
            l.check(self.data)

    def test_group_counts(self):
        self.data["shared"][2]["confirmed"] = 9
        with self.assertRaises(ValueError):
            l.check(self.data)

    def test_plugin(self):
        html = page.render()
        data = base64.b64decode(re.search(b'data-zip="([^"]+)', html)[1], validate=True)
        self.assertEqual(data, plugin.package())
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertEqual(set(z.namelist()), set(plugin.contents()))
            self.assertIsNone(z.testzip())
            for kind in ("delivery", "allowance"):
                code = z.read(plugin.NAME + "/" + kind + ".php")
                self.assertNotIn(b"add_action(", code)
                self.assertNotIn(b"register_endpoint_data", code)
                self.assertIn(b"namespace OfferWatch\\Lantern", code)

    def test_late(self):
        d = retry.load()
        self.assertEqual(retry.check(d), {"fresh": [3, 18, 12], "late": [4, 12, 6]})
        d["trials"][3]["modes"]["fresh"]["carts"] = 2
        with self.assertRaises(ValueError):
            retry.check(d)

    def test_third_observation(self):
        d = retry.load()
        d["trials"][5]["modes"]["fresh"]["shown"] = [8, 95800]
        with self.assertRaises(ValueError):
            retry.check(d)
