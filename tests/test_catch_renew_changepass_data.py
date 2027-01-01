"""Independent checks of packet lengths and invalidation across public offer scopes."""

from copy import deepcopy
from itertools import product
from random import Random
from unittest import TestCase
from zlib import compress

from optional import catch_renew_changepass_data as study
from tools import offerwatch_renew_changepass as device


class PublicData(TestCase):
    def test_woolworths_change_components(self):
        offer = {
            "price": 299,
            "wasPrice": "Was $4.99",
            "isAvailable": True,
            "inStoreAvailabilityInfo": {"status": "IN_STOCK"},
            "promotionInfo": {"type": "SPECIAL"},
            "multiBuyPriceInfo": None,
            "memberPriceInfo": None,
        }
        start = study.wool_quote(offer)
        self.assertEqual(study.wool.classify(offer), "discount")
        self.assertEqual(len(start), 9)
        for key, value in (
            ("price", 301),
            ("wasPrice", "Was $4.49"),
            ("isAvailable", False),
            ("inStoreAvailabilityInfo", {"status": "OUT_OF_STOCK"}),
            ("promotionInfo", None),
            ("multiBuyPriceInfo", {}),
            ("memberPriceInfo", {}),
        ):
            self.assertNotEqual(study.wool_quote(offer | {key: value}), start)
        self.assertNotEqual(
            study.wool_quote(offer | {"price": 0, "isAvailable": False}), study.UNKNOWN
        )

    def test_digital_has_no_stock_inference(self):
        self.assertEqual(
            study.digital_quote("USD", "123", "100", "0", "0"), study.UNKNOWN
        )
        self.assertEqual(
            study.digital_quote("CAD", "123", "100", "20", "0"), study.UNKNOWN
        )
        self.assertEqual(
            study.digital_quote("USD", "123", "100", "20", "1"), study.UNKNOWN
        )
        quoted = study.digital_quote("USD", "123", "100", "20", "0")
        self.assertNotEqual(quoted, study.UNKNOWN)
        self.assertNotEqual(study.digital_quote("USD", "123", "100", "19", "0"), quoted)

    def test_every_short_change_and_return(self):
        for sequence in product((b"a", b"b", None), repeat=7):
            values = (b"a", *sequence)
            panels = [{"key": v} if v is not None else {} for v in values]
            masks, gaps, latest, ages = study.transitions(panels, ["key"])
            for t in range(1, 8):
                self.assertEqual(latest[t - 1], values[t] != values[0])
                self.assertEqual(gaps[t - 1], values[t] is None)
            for start in range(7):
                changed = any(
                    v != values[start] or v is None for v in values[start + 1 :]
                )
                self.assertEqual(study.union(masks[start:]), int(changed))
                self.assertEqual(study.age_signal(ages, start), int(changed))

    def test_restored_price_does_not_clear_public_mask(self):
        pages = [{"a": b"one", "b": b"same"} for _ in range(8)]
        pages[1]["a"] = b"two"
        del pages[2]["b"]
        masks, gaps, latest, ages = study.transitions(pages, ["a", "b"])
        self.assertEqual(study.union(masks), 3)
        self.assertEqual(study.union(gaps), 2)
        self.assertEqual(latest[-1], 0)
        self.assertEqual(ages, [2, 3])


class CompactResponses(TestCase):
    def test_exact_small_values_and_wide_sparse_masks(self):
        names = set()
        rand = Random(319)
        for n in (1, 4, 16, 64, 512, 4096):
            full = (1 << n) - 1
            for bits in [
                0,
                1,
                full,
                full ^ 2 if n > 1 else 0,
                1 << (n - 1),
                *([0xD18BC2DE892EFFAB] if n >= 64 else []),
                *([int.from_bytes(b"\x55" * (n // 8), "little")] if n >= 64 else []),
                *[rand.getrandbits(n) for _ in range(140)],
            ]:
                packed = study.packed(bits, n)
                names.add(study.LAYOUT[packed[0]])
                self.assertEqual(study.unpacked(packed, n), bits)
                self.assertLessEqual(len(packed), 1 + (n + 7) // 8)
        self.assertEqual(names, set(study.LAYOUT))

    def test_trailing_data_out_of_range_and_invalid_packet_tags(self):
        invalid = (
            b"",
            b"\0\x10",
            b"\x01\x02\0\x05",
            b"\x02",
            b"\x03\x01",
            b"\x04" + compress(b"x" * 5),
            b"\x05",
        )
        for item in invalid:
            with self.subTest(item=item), self.assertRaises(ValueError):
                study.unpacked(item, 4)
        for value, n in ((-1, 1), (1, 0), (8, 3), (1, 4097)):
            with self.assertRaises(ValueError):
                study.packed(value, n)

    def test_little_endian_positions(self):
        data = [7, 5, 0, 6, 3, 1, 2]
        self.assertEqual(
            study.pack(data, 3),
            sum(x << (3 * i) for i, x in enumerate(data)).to_bytes(3, "little"),
        )
        with self.assertRaises(ValueError):
            study.pack([8], 3)
        self.assertEqual(list(study.positions((1 << 4095) + 1)), [0, 4095])

    def test_subset_is_formed_in_stable_order(self):
        mask = (1 << 127) | (1 << 129) | (1 << 191)
        all_bits = len(study.packed(mask, 512))
        selected = study.block_signal({1, 2}, 512, mask, all_bits)
        combined = (1 << 63) | (1 << 65) | (1 << 127)
        self.assertEqual(
            selected,
            len(study.packed(6, 8))
            + 1
            + min(all_bits, len(study.packed(combined, 128))),
        )
        with self.assertRaises(ValueError):
            study.block_signal({8}, 512, mask, all_bits)

    def test_shared_history_is_exact_for_each_prior_anchor(self):
        rows = [1, 2, 0, 0, 4, 2, 8]
        last = [1, 6, 5, 7] + [0] * 60
        result = study.history(rows, last, 64)
        self.assertEqual(
            result["masks"],
            sum(len(study.packed(study.union(rows[t:]), 64)) for t in range(7)),
        )
        self.assertEqual(
            result["joint"],
            study.blob_size(
                b"".join(study.union(rows[t:]).to_bytes(8, "little") for t in range(7))
            ),
        )
        with self.assertRaises(ValueError):
            study.history(rows, [1, 2, 5, 7] + [0] * 60, 64)


class DeviceScope(TestCase):
    def test_every_bit_round_trips_in_a_device_scope(self):
        labels = [f"item{i}" for i in range(64)]
        for position in range(64):
            bits = 1 << position
            request = {
                "base": {
                    "scope": "seller0000",
                    "seq": 1,
                    "at": 1000,
                    "until": 10000,
                    "skus": labels,
                },
                "head": {"scope": "seller0000", "seq": 2, "at": 4000},
                "signal": {
                    "scope": "seller0000",
                    "from": 1,
                    "to": 2,
                    "through": 4000,
                    "bits": f"{bits:016x}",
                    "complete": True,
                },
                "watch": labels,
            }
            approved = device.plan(request, now=4001)
            self.assertEqual(approved["verify"], [labels[position]])
            self.assertEqual(
                approved["reuse"], labels[:position] + labels[position + 1 :]
            )
            self.assertEqual(
                study.json_prices(64, bits, 0, 1, 4000),
                [
                    2 * study.HEADER
                    + len(study.encode(request["head"]))
                    + len(study.encode(request["signal"]))
                ],
            )

    def test_head_delay_expiry_and_missing_interval_never_reuse(self):
        labels = ["x", "z"]
        request = {
            "base": {
                "scope": "g",
                "seq": 10,
                "at": 1000,
                "until": 2050,
                "skus": labels,
            },
            "head": {"scope": "g", "seq": 11, "at": 2000},
            "signal": {
                "scope": "g",
                "from": 10,
                "to": 11,
                "through": 2000,
                "bits": "0",
                "complete": True,
            },
            "watch": labels,
        }
        self.assertEqual(device.plan(request, now=2049)["reuse"], labels)
        self.assertEqual(device.plan(request, now=2050)["verify"], labels)
        request["base"]["until"] = 10000
        self.assertEqual(
            device.plan(request, now=2000 + device.FRESH_MS)["verify"], labels
        )
        for value in ({"from": 9}, {"to": 12}, {"complete": False}, {"through": 1999}):
            case = request | {"signal": request["signal"] | value}
            self.assertEqual(device.plan(case, now=2000)["verify"], labels)

    def test_missing_middle_day_is_not_safe_to_skip(self):
        rows = [{"x": b"a"} for _ in range(8)]
        for row in rows[4:]:
            row["x"] = b"b"
        d, gaps, _, _ = study.transitions(rows, ["x"])
        self.assertFalse(study.union(gaps))
        self.assertFalse(study.union(d[:3] + d[4:]))
        self.assertEqual(study.union(d), 1)


class Evidence(TestCase):
    def test_cache_math(self):
        report = study.read()
        for market in report["panels"].values():
            group = market["groups"]["4096"]["horizons"]["1"]
            costs = [
                study.cache_origins(group, k)["64"] for k in (1, 2, 4, 8, 16, 32, 64)
            ]
            self.assertEqual(costs, sorted(costs, reverse=True))
            self.assertEqual(
                costs[-1], group["devices"]["64"]["plans"]["auto"]["originBytes"]
            )
            with self.assertRaises(ValueError):
                study.cache_origins(group, 3)

    def test_counters_and_archive_guards(self):
        doc = study.read()
        self.assertEqual(len(doc["sources"]["steam"]["files"]), 66)
        self.assertEqual(len(doc["sources"]["wool"]["files"]), 22)
        for path in (
            ("sources", "script"),
            ("panels", "wool", "groups", "4096", "history", "singleBase"),
            (
                "panels",
                "steam",
                "groups",
                "64",
                "horizons",
                "7",
                "devices",
                "64",
                "traffic",
                "expired4",
            ),
            (
                "panels",
                "steam",
                "groups",
                "512",
                "horizons",
                "1",
                "devices",
                "4",
                "plans",
                "auto",
                "originBytes",
            ),
        ):
            changed = deepcopy(doc)
            section = changed
            for k in path[:-1]:
                section = section[k]
            section[path[-1]] = 99999999999
            with self.assertRaises(ValueError):
                study.verify(changed)

    def test_published_tables(self):
        from itertools import groupby

        panels = study.read()["panels"]
        path = study.PLAN.with_name("catch-renew-changepass-data.ko.md")
        lines = path.read_text(encoding="utf-8").splitlines()
        main, cache, changes, history = [
            list(rows)[2:]
            for is_table, rows in groupby(lines, key=lambda row: row.startswith("|"))
            if is_table
        ]

        def read_values(line, skip=0):
            return [
                float(item.replace(",", "")) for item in line.split("|")[1 + skip : -1]
            ]

        for line in main:
            n, w, *observed = read_values(line)
            case = panels["steam"]["groups"][str(int(n))]["horizons"]["1"]["devices"][
                str(int(w))
            ]
            expected = [
                round(case["plans"][key]["clientBytes"] / case["traffic"]["clients"], 1)
                for key in ("latest", "full", "conditional", "fixed", "auto", "subset")
            ]
            self.assertEqual(observed, expected)
        for line in cache:
            number, *observed = read_values(line)
            expected = []
            for name in ("steam", "wool"):
                case = panels[name]["groups"]["4096"]["horizons"]["1"]
                expected.append(
                    round(
                        study.cache_origins(case, int(number))["64"]
                        / case["devices"]["64"]["traffic"]["clients"],
                        2,
                    )
                )
            self.assertEqual(observed, expected)
        for line, (name, lag) in zip(
            changes, product(("steam", "wool"), study.DELAYS), strict=True
        ):
            section = panels[name]["groups"]["4096"]["horizons"][str(lag)]["public"]
            self.assertEqual(
                read_values(line, 1),
                [
                    section[k]
                    for k in ("changed", "missing", "returnedKnown", "late", "middle")
                ],
            )
        for line, (name, n) in zip(
            history, product(("steam", "wool"), study.SIZES), strict=True
        ):
            row = panels[name]["groups"][str(n)]["history"]
            self.assertEqual(
                read_values(line, 1),
                [row[k] for k in ("singleBase", "masks", "joint", "ages")],
            )
