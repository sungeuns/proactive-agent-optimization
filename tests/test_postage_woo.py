"""Inspect recorded adapter results without needing PHP or an installed shop."""

import unittest

from optional import postage_woo as lab


class Shipping(unittest.TestCase):
    def test_default_and_explicit_rates(self):
        values = lab.check(lab.OUT.read_bytes())["items"]
        self.assertEqual(values["physical"], {"shipping": [{"country": "KR"}]})
        self.assertEqual(
            values["label"], values["physical"] | {"shippingLabel": "boxed"}
        )
        self.assertEqual(
            [e["price"]["amountMicros"] for e in values["virtual"]["shipping"]],
            ["0", "0"],
        )
        self.assertEqual(
            values["custom"]["freeShippingThreshold"][0]["priceThreshold"][
                "amountMicros"
            ],
            "99500000000",
        )

    def test_intermediate_rate_does_not_preserve_thousands(self):
        z = lab.check(lab.OUT.read_bytes())["zones"]
        self.assertEqual(
            [z[f"flat_{n}"][0][0] for n in (999, 1000, 2500, 3000)], [999, 1, 2, 3]
        )
        self.assertEqual(z["free_min_amount"], [[0, 99500, []]])
        self.assertEqual(z["free_either"], z["free_min_amount"])
        self.assertEqual(z["free_coupon"] + z["free_both"], [])

    def test_prior_projection_is_insufficient(self):
        self.assertEqual(
            lab.prior(),
            {"stores": 5, "cases": 95, "idMatchesSKU": 0, "retainedShipping": 0},
        )
        with self.assertRaises(ValueError):
            lab.check(lab.OUT.read_bytes() + b" ")
