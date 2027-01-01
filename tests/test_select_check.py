"""Regrade the accepted Select run and perturb its wire and display records offline."""

import unittest
from copy import deepcopy
from unittest.mock import Mock

from optional import select_check as check
from optional.woo.screen import decode, encode

CASES = ("free", "first", "two", "all")
FAULTS = tuple(
    f"{fault}-{route}"
    for fault in ("drop", "replay", "age", "strip")
    for route in ("address", "confirm")
)
# Screens, positive displays, HTTP exchanges. The final full-disclosure run includes a hidden reopening.
EXPECTED = {
    "off": {"ordinary": (4, 1, 17)},
    "packing": {"ordinary": (4, 1, 17), "packing": (4, 3, 18), "extra": (1, 0, 5)},
    "select": {"ordinary": (4, 1, 17), "packing": (4, 3, 18), "extra": (10, 1, 46)},
}


def record(data, name="first", mode="select", role="packing"):
    return data[mode]["cases"][name][role]


class SelectReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = check.read(check.trial.FILE)
        cls.output = check.verify(cls.data)
        if "hidden" in cls.data["select"]["cases"]:
            EXPECTED["select"]["extra"] = (11, 1, 51)

    def reject(self, edit, name="first", mode="select", role="packing"):
        study = self.data[mode]
        rec = deepcopy(record(self.data, name, mode, role))
        goal = next(
            (10 + i for i, total in enumerate(rec["actual"]) if total <= 100000), None
        )
        edit(rec)
        with self.assertRaises(ValueError):
            check.route(mode, role, name, rec, goal, study["epoch"], set())

    def test_exact_screen_counts_and_cost_totals(self):
        for mode, groups in EXPECTED.items():
            self.assertEqual(set(self.output[mode]), set(groups))
            for role, expected in groups.items():
                result = self.output[mode][role]
                self.assertEqual(
                    tuple(result[k] for k in ("screens", "hits", "http")), expected
                )
                self.assertLessEqual(result["gap"], 100)
                cases = self.data[mode]["cases"]
                rows = [
                    t
                    for name, group in cases.items()
                    if (name not in CASES) == (role == "extra")
                    for t in group["packing" if role == "extra" else role]["traffic"]
                ]
                for key in ("body", "headers", "request"):
                    self.assertEqual(result[key], sum(t[key] for t in rows))
                self.assertEqual(
                    result["http_bytes"],
                    sum(t[k] for t in rows for k in ("body", "request", "headers")),
                )

    def test_header_opt_in_adds_cost_only_on_address_and_confirm(self):
        for name in CASES:
            ordinary = record(self.data, name, "off", "ordinary")["traffic"]
            silent = record(self.data, name, "select", "ordinary")["traffic"]
            legacy = record(self.data, name, "packing", "packing")["traffic"]
            selected = record(self.data, name)["traffic"]
            for a, b in zip(ordinary, silent, strict=True):
                for field in ("route", "request", "headers", "body", "panel", "opt"):
                    self.assertEqual(a[field], b[field])
                self.assertEqual(b["panel"], 0)
            for row, old in zip(selected, legacy, strict=True):
                self.assertEqual(row["route"], old["route"])
                if row["route"] in ("address", "confirm"):
                    self.assertTrue(row["opt"] and row["vary"] and row["private"])
                    self.assertEqual(row["panel"], 1)
                    self.assertEqual(row["body"], old["body"])
                    self.assertGreater(row["request"], old["request"])
                    self.assertGreater(row["headers"], old["headers"])
                else:
                    self.assertFalse(row["opt"])
                    self.assertEqual(row["panel"], 0)
                    self.assertLess(row["body"], old["body"])
                    self.assertEqual(row["request"], old["request"])
        old = self.output["packing"]["packing"]
        new = self.output["select"]["packing"]
        self.assertLess(new["http_bytes"], old["http_bytes"])
        self.assertLess(
            old["http_bytes"] - new["http_bytes"], old["body"] - new["body"]
        )

    def test_expected_winners_and_empty_carts(self):
        for mode, groups in EXPECTED.items():
            for role in groups.keys() - {"extra"}:
                winners = (
                    ("A", "B", "C", None)
                    if role == "packing"
                    else ("A", None, None, None)
                )
                for name, letter in zip(CASES, winners, strict=True):
                    rec = record(self.data, name, mode, role)
                    visible = {
                        state for _, state in decode(rec["frames"]) if state != "blank"
                    }
                    self.assertEqual(visible, {letter} if letter else set())
                    if letter:
                        (event,) = rec["result"]["alerts"]
                        self.assertEqual(
                            (event["sku"], event["total"]), ("LEAD-" + letter, 100000)
                        )
                    else:
                        self.assertFalse(rec["result"]["alerts"])

    def test_reject_misplaced_panel_headers_quotes_and_requests(self):
        for i, key, value in [
            (0, "route", "cart"),
            (0, "opt", True),
            (0, "panel", 1),
            (1, "private", True),
            (2, "echo", "absent"),
            (2, "vary", False),
            (2, "panel", False),
            (2, "opt", False),
            (3, "status", 200),
            (3, "quote", [10, 100000]),
            (3, "quote", [11, 100001]),
            (3, "echo", "ok"),
            (4, "rates", False),
            (4, "private", False),
            (4, "age", "1"),
            (4, "quote", [11, 99999]),
            (4, "opt", 1),
            (1, "request", True),
            (2, "body", 0),
            (3, "headers", 524289),
        ]:
            with self.subTest(index=i, field=key, value=value):
                self.reject(
                    lambda r, i=i, key=key, value=value: r["traffic"][i].update(
                        {key: value}
                    )
                )
        self.reject(lambda r: r["traffic"].pop(1))
        self.reject(lambda r: r["traffic"][0].update(extra="unexpected"))
        self.reject(lambda r: r["traffic"][0].update(panel=1), role="ordinary")

    def test_original_failures_have_no_display_and_must_leave_expected_wire_evidence(
        self,
    ):
        for name in FAULTS:
            rec = record(self.data, name)
            self.assertEqual(rec["result"]["state"], "rejected")
            self.assertEqual(rec["frames"]["states"], [[0, "blank"]])
            self.assertEqual(len(rec["traffic"]), 3 if name.endswith("address") else 5)
            field, value = {
                "age": ("age", "0"),
                "strip": ("vary", True),
                "drop": ("panel", 1),
                "replay": ("echo", "ok"),
            }[name.split("-")[0]]
            with self.subTest(fault=name):
                self.reject(
                    lambda r, k=field, v=value: r["traffic"][-1].update({k: v}), name
                )
                self.reject(lambda r: r["result"].update(state="checked"), name)

    def test_rerank_second_cart_and_new_sale_cannot_be_faked(self):
        late = record(self.data, "late")
        self.assertEqual((late["result"]["state"], late["shown"]), ("reranked", False))
        rescue = record(self.data, "rescue")
        self.assertEqual(
            [t["quote"] for t in rescue["traffic"] if t["route"] == "confirm"],
            [[11, 100000], [10, 100000]],
        )
        self.assertEqual(rescue["result"]["alerts"][0]["sku"], "LEAD-A")
        self.reject(lambda r: r["traffic"].pop(5), "rescue")
        self.reject(lambda r: r["traffic"][-1].update(quote=[11, 100000]), "rescue")
        self.reject(lambda r: r["traffic"][-1].update(panel=0), "hidden", "packing")
        self.reject(
            lambda r: r["reopened"][0].update(
                start=r["traffic"][3]["time"] // 1000 + 1
            ),
            "hidden",
            "packing",
        )
        self.reject(lambda r: r.update(shown=True), "hidden", "packing")

    def test_reject_wrong_money_identity_deadline_and_restart(self):
        for field, value in [
            ("sku", "LEAD-A"),
            ("number", True),
            ("total", 99999),
            ("hide_by", 0),
            ("show_by", 0),
            ("expires", 0),
        ]:
            with self.subTest(field=field):
                self.reject(
                    lambda r, k=field, v=value: r["result"]["alerts"][0].update({k: v})
                )
        self.reject(lambda r: r["result"]["alerts"].append(r["result"]["alerts"][0]))
        self.reject(lambda r: r["restart"].update(state="armed"))
        self.reject(lambda r: r["restart"].update(next=r["dismissed"] + 1))
        self.reject(lambda r: r["traffic"][-1].update(time=r["finished"] + 1))
        self.reject(lambda r: r["traffic"][2].update(time=r["traffic"][1]["time"] - 1))
        self.reject(
            lambda r: r["result"]["alerts"][0].update(
                checked=r["traffic"][-1]["time"] - 1
            )
        )

    def test_frame_identity_blank_and_gap_controls(self):
        for wrong in ("A", "C", "wrong", "blank", "unknown"):

            def corrupt(rec, wrong=wrong):
                samples = decode(rec["frames"])
                first = next(i for i, (_, state) in enumerate(samples) if state == "B")
                samples[first + 1][1] = wrong
                rec["frames"] = encode(samples)

            with self.subTest(wrong=wrong):
                self.reject(corrupt)
        self.reject(
            lambda r: r["frames"]["ticks"].__setitem__(1, r["frames"]["ticks"][0])
        )
        self.reject(
            lambda r: r["frames"]["ticks"].__setitem__(1, r["frames"]["ticks"][0] + 101)
        )
        self.reject(
            lambda r: r["frames"].update(states=[[0, "blank"], [5, "A"], [6, "blank"]]),
            "all",
        )
        self.reject(
            lambda r: r.update(dismissed=r["start"] + r["frames"]["ticks"][-1] - 359)
        )

    def test_three_second_visible_boundary_and_first_paint(self):
        # Counterfactual traces on top of a real checked result, with adjacent 50 ms samples.
        case = record(self.data)
        origin = case["start"]
        finish = case["finished"] - origin
        bound = (self.data["select"]["epoch"] + 220) * 1000
        for shift, duration in ((25, 3000), (25, 2999), (-1, 3000)):
            onset = finish + shift
            last = onset + duration
            ticks = sorted({*range(0, last + 500, 50), onset, last})
            series = [[t, "B" if onset <= t <= last else "blank"] for t in ticks]
            trial = case | {"dismissed": origin + last + 10, "frames": encode(series)}
            with self.subTest(shift=shift, duration=duration):
                if shift >= 0 and duration >= 3000:
                    self.assertLessEqual(check.frames(trial, 11, bound), 50)
                else:
                    with self.assertRaises(ValueError):
                        check.frames(trial, 11, bound)

    def test_archive_kit_calibration_money_identity_and_passive_symmetry(self):
        def reuse(data):
            data["select"]["edits"][0]["transition"]["id"] = data["off"]["edits"][0][
                "transition"
            ]["id"]

        def corrupt_size(data, key):
            t = record(data, "free", "select", "ordinary")["traffic"][0]
            t[key] += 1

        for edit in (
            reuse,
            lambda d: d["select"]["kit"].update(packing="0" * 64),
            lambda d: d["packing"]["calibration"].update(
                wrong=d["packing"]["calibration"]["A"]
            ),
            lambda d: record(d)["initial"].__setitem__(0, 100000),
            lambda d: record(d, "late")["actual"].__setitem__(0, 102200),
            lambda d: record(d, "rescue").update(change=[1, 0, 0]),
            lambda d: record(d, "hidden", "packing")["regular"][0].update(unit=97500),
            lambda d: record(d).update(created=d["select"]["epoch"] * 1000 + 10000),
            lambda d: record(d).update(start=record(d, "free")["start"]),
            lambda d: corrupt_size(d, "body"),
            lambda d: corrupt_size(d, "request"),
            lambda d: corrupt_size(d, "headers"),
        ):
            data = deepcopy(self.data)
            edit(data)
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                check.verify(data)

    def test_archived_kit_cannot_certify_fresh_measurements(self):
        if self.data["select"]["kit"]["packing"] == check.PREVIEW:
            with self.assertRaises(ValueError):
                check.verify(self.data, fresh=True)

    def test_archive_must_be_canonical(self):
        fake = Mock()
        fake.read_bytes.return_value = check.trial.FILE.read_bytes() + b"\n"
        with self.assertRaises(ValueError):
            check.read(fake)
