"""Independent checks for same-request publication and a missed change."""

import time
import unittest
from unittest.mock import Mock

from optional import switch_store as shop
from optional import switch_update as update
from tools.sale_times import Invalid, require


def projection(full, mode):
    if mode == "full":
        return full
    return {"items": [[r[0], r[3]] for r in full["items"]], "zones": full["zones"]}


def response(mode):
    items = [[f"X{i:02d}", str(9700 + i), "11000", i == 38] for i in range(100)]
    full = {
        "items": items,
        "zones": {"default": [301, 301, 20000], "63122": [301, 0, 20000]},
    }
    return {
        "events": ["woocommerce_update_product"] * 2,
        "readMs": 123,
        "savedAt": 1700000000000,
        "data": projection(full, mode),
    }


class Update(unittest.TestCase):
    def test_mode_specific_payload_and_private_lab_path(self):
        for mode in ("full", "terms"):
            for role in ("move", "rate", "other"):
                reply = response(mode)
                if role == "rate":
                    reply["events"] = ["updated_option"]
                elif role == "other":
                    reply["data"]["items"][38][-1] = False
                    reply["data"]["items"][39][-1] = True
                ask = Mock(return_value=reply)
                self.assertEqual(update.change(ask, role, mode), reply)
                ask.assert_called_once_with("switch_inline", edit=role, mode=mode)

    def test_no_flag_does_not_imply_an_unchanged_store(self):
        empty = {"events": [], "readMs": 0, "savedAt": 1700000000000, "data": None}
        ask = Mock(return_value=empty)
        self.assertEqual(update.change(ask, "none", "terms"), empty)
        ask.assert_called_once_with("switch_inline", edit="none", mode="terms")
        ask.reset_mock()
        self.assertEqual(update.taxonomy_change(ask, "terms"), empty)
        ask.assert_called_once_with("switch_missed", edit="move", mode="terms")

    def test_rejected_collection_never_releases_partial_data(self):
        healthy = response("full")
        failed = healthy | {"data": None, "readFailed": True}
        self.assertEqual(
            update.change(Mock(return_value=failed), "move", "full"), failed
        )
        for reply in (
            healthy | {"data": None},
            healthy | {"readFailed": True},
            healthy | {"events": []},
            healthy | {"events": ["updated_post_meta"]},
            healthy | {"savedAt": True},
            healthy | {"readMs": 0},
            failed | {"events": []},
            failed | {"readFailed": False},
        ):
            with self.assertRaises(Invalid):
                update.change(Mock(return_value=reply), "move", "full")

    def test_terms_never_conveys_prices_or_other_identifiers(self):
        for source, mode in (("full", "terms"), ("terms", "full")):
            with self.assertRaises(Invalid):
                update.change(Mock(return_value=response(source)), "move", mode)
        for row in (["X39", True], ["X38", 1], ["X38", True, 37], ["X38", "9738"]):
            reply = response("terms")
            reply["data"]["items"][38] = row
            with self.assertRaises(Invalid):
                update.change(Mock(return_value=reply), "move", "terms")
        expired = response("full")
        expired["data"]["items"][38][1:3] = [None, None]
        self.assertEqual(
            update.change(Mock(return_value=expired), "move", "full"), expired
        )
        expired["data"]["items"][38][2] = "11000"
        with self.assertRaises(Invalid):
            update.change(Mock(return_value=expired), "move", "full")

    def test_unsupported_dispatch_is_stopped_locally(self):
        ask = Mock()
        for edit, mode in (
            ("move", "price"),
            ("taxonomy", "terms"),
            ("none", None),
            (None, "full"),
        ):
            with self.assertRaises(Invalid):
                update.change(ask, edit, mode)
        ask.assert_not_called()


def exercise():
    with update.store() as (ask, export, _, _):
        print(ask("versions"), flush=True)
        for mode in ("full", "terms"):
            for role in ("move", "rate", "other", "none", "taxonomy"):
                shop.fees(ask, 301, 301 if role == "rate" else 0)
                shop.set_classes(ask, [38] if role in ("rate", "none") else [37])
                start = time.time_ns() // 1000000
                t = time.monotonic()
                result = (
                    update.taxonomy_change(ask, mode)
                    if role == "taxonomy"
                    else update.change(ask, role, mode)
                )
                end = time.time_ns() // 1000000
                saved = result.pop("savedAt")
                require(start <= saved <= end and saved + result["readMs"] <= end + 1)
                print(
                    mode,
                    role,
                    result["events"],
                    result["readMs"],
                    saved - start,
                    round((time.monotonic() - t) * 1000),
                    flush=True,
                )
                full = export()
                target = {
                    "move": "X38",
                    "rate": "X38",
                    "other": "X39",
                    "none": "X38",
                    "taxonomy": "X38",
                }[role]
                require([s for s, _, _, member in full["items"] if member] == [target])
                require(full["zones"]["63122"] == [301, 0, 20000])
                if role in ("none", "taxonomy"):
                    require(result == {"data": None, "readMs": 0, "events": []})
                else:
                    events = (
                        ["updated_option"]
                        if role == "rate"
                        else ["woocommerce_update_product"] * 2
                    )
                    require(
                        result["events"] == events
                        and result["data"] == projection(full, mode)
                    )
                row = shop.quote(ask, [target], "63122")
                require(row[0][3] == "0")
        require(ask("orders") == {"count": 0})
        print("Fresh WP-CLI reads and guest carts confirmed. Zero orders.", flush=True)


if __name__ == "__main__":
    import sys

    if sys.argv[1:] == ["--live"]:
        exercise()
    else:
        unittest.main()
