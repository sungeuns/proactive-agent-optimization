"""No inference about customer carts from a cleared promotional trial basket."""

import unittest

from optional import catch_renew_finishline_native_state as state


class SessionFee(unittest.TestCase):
    def setUp(self):
        self.raw = state.read()

    def changed(self):
        with self.assertRaises(ValueError):
            state.audit(self.raw)

    def test_effect(self):
        result = state.audit(self.raw)
        for arms in result.values():
            self.assertEqual(arms["two"]["exact"], 16)
            for x in arms.values():
                self.assertEqual(x["wrong"] + x["miss"] + x["exact"], 16)
        self.assertEqual(result["after-1"]["reset"]["miss"], 14)
        self.assertEqual(result["first-1"]["split"]["wrong"], 12)
        self.assertEqual(result["first-4"]["reset"]["false_assurance"], 2)
        self.assertEqual(result["first-4"]["split"]["wrong"], 0)
        self.assertEqual(result["after-4"]["loop"]["miss"], 8)

    def test_setup(self):
        self.raw["public"]["held"]["OW-C"] = 1
        self.changed()

    def test_order(self):
        self.raw["scenes"][1]["order"] = 1
        self.changed()

    def test_missing_result(self):
        self.raw["scenes"][0]["arms"][1]["parts"][0][2]["rows"].pop()
        self.changed()

    def test_total(self):
        self.raw["scenes"][0]["arms"][0]["parts"][0][2]["rows"][0]["costs"][3] += 1
        self.changed()

    def test_clear(self):
        self.raw["scenes"][0]["arms"][1]["parts"][0][2]["rows"][1]["status"] = 400
        self.changed()

    def test_control(self):
        self.raw["scenes"][0]["arms"][0]["parts"][0][2]["rows"][0]["costs"] = [
            96000,
            4000,
            1,
            100001,
        ]
        self.changed()


if __name__ == "__main__":
    unittest.main()
