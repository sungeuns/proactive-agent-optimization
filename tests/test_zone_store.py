"""Offline checks for two-zone public reads and private synthetic guest quotes."""

import unittest
from unittest.mock import Mock

from optional import zone_store as shop
from tools.sale_times import Invalid


def zones():
    return {
        "default": {"fee": 3000, "threshold": 100000},
        "63122": {"fee": 6000, "threshold": 97000},
    }


class ZoneStore(unittest.TestCase):
    def test_readback_and_distinct_roles(self):
        ask = Mock(return_value=zones())
        self.assertEqual(shop.set_terms(ask, (3000, 100000), (6000, 97000)), zones())
        ask.assert_called_once_with("zone_set", zones=zones())
        self.assertEqual(shop.policy(ask), zones())
        ask.assert_called_with("zone_policy")
        with self.assertRaises(Invalid):
            shop.set_terms(ask, (3000, 100000), (6000, 97001))

    def test_reject_bad_terms_without_mutating_store(self):
        ask = Mock()
        for pair in (None, (), [6000], "0", ["0", 1], [True, 1], [-1, 1], [1, 10**9]):
            with self.subTest(pair=pair), self.assertRaises(Invalid):
                shop.set_terms(ask, (3000, 100000), pair)
            with self.subTest(pair=pair), self.assertRaises(Invalid):
                shop.set_terms(ask, pair, (3000, 100000))
        ask.assert_not_called()

    def test_no_silent_fallback_for_missing_or_incorrect_policy(self):
        for row in (
            None,
            {"rejected": True},
            {"default": zones()["default"]},
            {"63122": zones()["63122"]},
            {**zones(), "04524": zones()["default"]},
            {**zones(), "63122": {"fee": 6000, "threshold": None}},
            {**zones(), "default": {"fee": False, "threshold": 0}},
            {**zones(), "63122": {"fee": 0, "threshold": 0, "extra": 0}},
        ):
            with self.subTest(row=row), self.assertRaises(Invalid):
                shop.policy(Mock(return_value=row))

    def test_same_product_different_actual_amounts(self):
        for pc, total, fee in (("04524", "100000", "3000"), ("63122", "97000", "0")):
            rows = [["A3", "97000", total, fee], ["A0", None, None, None]]
            ask = Mock(return_value=rows)
            self.assertEqual(shop.quote(ask, ("A3", "A0"), pc), rows)
            ask.assert_called_once_with("zone_quote", postcode=pc, skus=["A3", "A0"])
        for row in (
            ["A0", "97000", "100000"],
            ["A0", "97000", "100000", "0"],
            ["A0", "97000", "100000", "03000"],
            ["A1", "97000", "100000", "3000"],
            ["A0", None, None, "3000"],
        ):
            with self.subTest(row=row), self.assertRaises(Invalid):
                shop.quote(Mock(return_value=[row]), ["A0"], "04524")

    def test_reject_unapproved_cart_scope_before_contact(self):
        ask = Mock()
        for pc in (
            63122,
            None,
            "04524 ",
            "045-24",
            "4524",
            "04525",
            "default",
            "6312*",
        ):
            with self.subTest(pc=pc), self.assertRaises(Invalid):
                shop.quote(ask, ["A0"], pc)
        for items in (None, [], ["B0"], ["A5"], ["A0", "A0"], ["A0", None], "A0"):
            with self.subTest(items=items), self.assertRaises(Invalid):
                shop.quote(ask, items, "63122")
        ask.assert_not_called()

    def test_snapshot_is_bound_to_exact_approved_ids(self):
        products = [{"id": 10 + i, "sku": f"A{i}"} for i in range(5)]
        value = {"products": products, "zones": zones()}
        ask = Mock(return_value=value)
        self.assertEqual(shop.snapshot(ask), value)
        ask.assert_called_once_with("zone_snapshot")
        for bad in (
            {**value, "products": products[:-1]},
            {**value, "products": products[::-1]},
            {**value, "products": [*products[:4], {"sku": "B0", "id": 14}]},
            {**value, "products": [*products[:4], {"sku": "A4", "id": 15}]},
            {**value, "postcode": "63122"},
            {**value, "zones": {"default": zones()["default"]}},
        ):
            with self.subTest(bad=bad), self.assertRaises(Invalid):
                shop.snapshot(Mock(return_value=bad))

    def test_cli_script_selection_is_scoped_and_reversible(self):
        original = shop.meter_probe.SCRIPT
        seen = []

        def cli(numbers, *, reject):
            seen.append((shop.meter_probe.SCRIPT.name, numbers, reject))
            if reject:
                raise ValueError
            return 1

        self.assertEqual(shop.export(cli, [10]), 1)
        self.assertEqual(shop.meter_probe.SCRIPT, original)
        with self.assertRaises(ValueError):
            shop.export(cli, [11], reject=True)
        self.assertEqual(shop.meter_probe.SCRIPT, original)
        self.assertEqual(seen, [("zone.php", [10], False), ("zone.php", [11], True)])


def exercise():
    """Explicit optional smoke check. Never runs during offline discovery."""
    from unittest.mock import patch

    from tools.sale_times import require

    lab = shop.fold_store.tray.bounds_store.lab
    hook = """if ($role === 'test_zone_layout') {
    require_once __DIR__.'/patch.php';
    offerwatch_patch_guard();
    if (!WP_HTTP_BLOCK_EXTERNAL || wp_get_environment_type() !== 'local'
        || get_current_user_id() || !get_option('ow_methods')) exit(1);
    $spec = [
        'fallbackFirst'=>[12,'63122'], 'tie'=>[10,'63122'],
        'wildcard'=>[1,'631*'], 'leadingZero'=>[1,'04524'],
    ][$input['case']] ?? null;
    if (!$spec || count(WC_Shipping_Zones::get_zones()) !== 2) exit(1);
    foreach (WC_Shipping_Zones::get_zones() as $record) {
        $zone = new WC_Shipping_Zone($record['zone_id']);
        if (count($zone->get_zone_locations()) !== 2) continue;
        $zone->set_zone_order($spec[0]);
        $zone->clear_locations('postcode');
        $zone->add_location($spec[1], 'postcode');
        $zone->save();
        WC_Cache_Helper::get_transient_version('shipping', true);
        ow_reply(['saved'=>true]);
    }
    exit(1);
}
"""
    with patch.object(lab, "HOOK", hook + lab.HOOK), shop.store() as (ask, ids, cli):
        numbers = [ids[k] for k in shop.SKUS]
        require(cli(numbers, reject=True) is None)
        require(shop.export(cli, numbers) == shop.snapshot(ask))
        require(ask("tray_sale", unavailable=["A4"]) == {"saved": 25})
        require(shop.set_terms(ask, (3000, 100000), (6000, 97000)) == zones())
        live = shop.export(cli, numbers)
        require(live == shop.snapshot(ask))
        require(live["products"] == ask("bounds", panel="A")["products"])
        for postcode, fees in (("04524", [3000] * 4), ("63122", [0, 6000, 6000, 0])):
            prices = [97000, 96000, 95000, 97000]
            rows = [
                [f"A{i}", str(p), str(p + fees[i]), str(fees[i])]
                for i, p in enumerate(prices)
            ] + [["A4", None, None, None]]
            require(shop.quote(ask, shop.SKUS[::-1], postcode) == rows[::-1])
        for case in ("fallbackFirst", "tie", "wildcard", "leadingZero"):
            require(ask("test_zone_layout", case=case) == {"saved": True})
            if case == "leadingZero":
                result = shop.export(cli, numbers)
                require(
                    result["zones"]
                    == {"default": zones()["default"], "04524": zones()["63122"]}
                )
            else:
                require(shop.export(cli, numbers, reject=True) is None)
        require(ask("meter_probe", op="regional") == {"applied": "regional"})
        require(shop.export(cli, numbers, reject=True) is None)
        require(ask("orders") == {"count": 0})
    print(
        "Validated exact postcodes, precedence, free threshold, fresh carts and zero orders."
    )


if __name__ == "__main__":
    import sys

    if sys.argv[1:] == ["--live"]:
        exercise()
    else:
        unittest.main()
