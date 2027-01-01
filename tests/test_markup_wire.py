"""Test the HTTP audit against measured events and deliberate ledger changes."""

import unittest
from collections import Counter
from copy import deepcopy
from hashlib import sha256
from itertools import pairwise

from optional import markup_wire as lab


def phases(data, name):
    return next(c["phases"] for c in data["cases"] if c["name"] == name)


def hit(rows, method):
    for p in rows[1:]:
        if method not in p["rows"]:
            continue
        card = p["rows"][method]
        if (
            not p["revoked"]
            and p["accepted"]
            and p["received"] < lab.END
            and p["ack"] < lab.END
            and p["probe"]["total"] <= lab.LIMIT
            and p["carts"][method] == p["probe"]
            and card["visible"]
            and card["text"] == f"LEAD-B {p['probe']['total']}"
        ):
            return True
    return False


class WireProtocol(unittest.TestCase):
    def test_inclusive_threshold_and_later_loss(self):
        def phase(light):
            return {
                "requests": {
                    m: [{"wire": 100 if m in ("full", "tag") else light}]
                    for m in lab.METHODS
                }
            }

        example = {
            "cases": [{"name": "long", "phases": [phase(19), phase(1), phase(11)]}]
        }
        result = lab.prefixes(example)
        self.assertEqual(result["cumulative"]["long"]["link"], [19, 20, 31])
        self.assertEqual(
            result["thresholds"]["long"]["link_vs_full"], {"first": 2, "final": False}
        )

    def test_wire_includes_http_framing_and_empty_304(self):
        tag = 'W/"' + "a" * 64 + '"'
        self.assertEqual(lab.response_bytes("product", 200, 68, tag), 506)
        self.assertEqual(lab.response_bytes("notice", 200, 37, None), 406)
        self.assertEqual(lab.response_bytes("notice", 404, 36, None), 412)
        self.assertEqual(lab.response_bytes("product", 304, 0, tag), 364)
        self.assertEqual(
            lab.response_bytes("product", 200, 100, None)
            - lab.response_bytes("product", 200, 99, None),
            2,
        )

    def test_stale_notices_use_source_time_and_deliberate_bad_sku(self):
        cart = lab.live.offer("L")
        for case, stamp in [
            ("old", 60),
            ("just", 61),
            ("restamp", 120),
            ("future", 121),
        ]:
            data, body = lab.notice(case, 2, cart)
            self.assertEqual(data, lab.parse(body))
            self.assertEqual(data["shipping"], 4000)
            self.assertEqual(data["asOf"], stamp)
        self.assertEqual(lab.notice("missing", 2, cart), (None, b"missing"))
        self.assertEqual(
            lab.notice("wrong", 2, cart)[1],
            b'{"sku":"OTHER","unit":97500,"shipping":2500,"asOf":120}',
        )
        self.assertEqual(
            lab.notice("phantom", 1, lab.live.offer("H"))[0]["shipping"], 2500
        )


class WireTrials(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = [lab.parse(lab.measured(run).read_bytes()) for run in lab.RUNS]
        cls.doc = lab.report()
        cls.pooled = cls.doc["pooled"]

    def test_archived_summary_matches_replay(self):
        self.assertEqual(self.doc, lab.parse(lab.OUT.read_bytes()))
        for run, sha in self.doc["measured_sha256"].items():
            self.assertEqual(sha, sha256(lab.measured(run).read_bytes()).hexdigest())

    def test_charge_each_response_including_registration(self):
        complete = [p for d in self.runs for c in d["cases"] for p in c["phases"]]
        acc = self.pooled["accounting"]
        self.assertEqual(acc["probes"], len(complete))
        self.assertEqual(acc["restarts"], sum(len(d["cases"]) for d in self.runs))
        self.assertEqual(acc["all_carts"], sum(d["cartCount"] for d in self.runs))
        self.assertEqual(acc["agent_carts"], sum(len(p["carts"]) for p in complete))
        logs = [
            v for p in complete for records in p["requests"].values() for v in records
        ]
        self.assertEqual(acc["page_reads"], len(logs))
        self.assertEqual(acc["response_bytes"], sum(v["wire"] for v in logs))
        primary = [
            c["phases"]
            for d in self.runs
            for c in d["cases"]
            if c["name"] in lab.PRIMARY
        ]
        for method, total in self.pooled["totals"].items():
            self.assertEqual(total["watches"], 14)
            self.assertEqual(total["eligible"], 14)
            self.assertEqual(total["hits"], sum(hit(rows, method) for rows in primary))
            self.assertEqual(
                total["checks"],
                sum(method in p["carts"] for rows in primary for p in rows[1:]),
            )
            for field, part in (
                ("registration", slice(0, 1)),
                ("revisits", slice(1, None)),
            ):
                groups = [p["requests"][method] for rows in primary for p in rows[part]]
                replies = [r for group in groups for r in group]
                record = self.pooled[field][method]
                self.assertEqual(record["gets"], len(replies))
                self.assertEqual(record["fallbacks"], sum(len(g) == 2 for g in groups))
                for k in ["raw", "zip", "wire"]:
                    self.assertEqual(record[k], sum(r[k] for r in replies))
                    self.assertEqual(
                        total[k],
                        sum(
                            self.pooled[q][method][k]
                            for q in ("registration", "revisits")
                        ),
                    )
        for label, counts in self.pooled["paired"].items():
            a, b = label.split("_vs_")
            lookup = {
                (True, True): "both",
                (True, False): "gained",
                (False, True): "lost",
                (False, False): "neither",
            }
            self.assertEqual(
                counts, Counter(lookup[hit(rows, a), hit(rows, b)] for rows in primary)
            )

    def test_conditional_document_control_changes_only_comment(self):
        for d in self.runs:
            stable, noise = phases(d, "long"), phases(d, "noise")
            self.assertEqual([p["probe"] for p in stable], [p["probe"] for p in noise])
            self.assertEqual(
                [p["requests"]["tag"][0]["status"] for p in stable],
                [200] + [304] * 23 + [200],
            )
            self.assertEqual(
                [p["requests"]["tag"][0]["status"] for p in noise], [200] * 25
            )
            for group in (stable, noise):
                for previous, now in pairwise(group):
                    tag = now["requests"]["tag"][0]
                    self.assertEqual(tag["condition"], previous["state"]["tag"]["etag"])
                    self.assertEqual(now["state"]["fresh"]["link"], group[0]["link"])
                self.assertEqual(len(group[-1]["requests"]["confirm"]), 2)
                self.assertEqual(len(group[-1]["requests"]["fresh"]), 1)
        for name, num in (("long", 46), ("noise", 0)):
            totals = self.pooled["cases"][name]
            self.assertEqual(totals["tag"]["not_modified"], num)
            self.assertEqual(totals["tag"]["gets"], 50)
            self.assertEqual(totals["confirm"]["gets"], 52)

    def test_running_costs_before_and_after_a_cut(self):
        for data in self.runs:
            run = self.doc["runs"][data["run"]]
            self.assertEqual(set(run["thresholds"]), {"long", "noise"})
            for name, thresholds in run["thresholds"].items():
                self.assertEqual(
                    set(thresholds),
                    {
                        "tag_vs_full",
                        "link_vs_full",
                        "fresh_vs_full",
                        "confirm_vs_full",
                        "link_vs_tag",
                        "fresh_vs_tag",
                        "confirm_vs_tag",
                    },
                )
                rows = phases(data, name)
                curves = run["cumulative"][name]
                for method, values in curves.items():
                    self.assertEqual(len(values), 25)
                    for i, n in enumerate(values, 1):
                        self.assertEqual(
                            n,
                            sum(
                                r["wire"]
                                for p in rows[:i]
                                for r in p["requests"][method]
                            ),
                        )
                for key, bounds in thresholds.items():
                    reader, baseline = key.split("_vs_")
                    saving = [
                        b // a >= 10
                        for a, b in zip(curves[reader], curves[baseline], strict=True)
                    ]
                    self.assertEqual(
                        bounds["first"], 1 + saving.index(True) if any(saving) else None
                    )
                    self.assertIs(bounds["final"], saving[-1])

    def test_false_cheap_and_stale_expensive_are_distinct(self):
        for d in self.runs:
            for case, source in (
                ("old", "age"),
                ("future", "age"),
                ("just", "notice"),
                ("restamp", "notice"),
                ("missing", "missing"),
                ("wrong", "invalid"),
            ):
                p = phases(d, case)[-1]
                self.assertEqual(p["seen"]["fresh"]["source"], source)
                self.assertEqual("fresh" in p["carts"], source != "notice")
            self.assertNotIn("link", phases(d, "old")[-1]["carts"])
            _, before, after = phases(d, "phantom")
            self.assertIn("fresh", before["carts"])
            self.assertNotIn("fresh", before["messages"])
            self.assertNotIn("confirm", before["carts"])
            self.assertNotIn("fresh", after["carts"])
            self.assertIn("confirm", after["carts"])
            self.assertFalse(phases(d, "revoke")[-1]["requests"])
            self.assertFalse(phases(d, "expiry")[-1]["rows"])
            self.assertFalse(phases(d, "never")[-1]["messages"])
            for row in phases(d, "unsafe"):
                self.assertTrue(
                    all(
                        group[0]["kind"] == "product" and len(group) == 1
                        for group in row["requests"].values()
                    )
                )

    def test_reject_tampered_evidence(self):
        def at(d, name="late", step=-1):
            return phases(d, name)[step]

        def cached(d):
            return at(d, "long", 1)["requests"]["tag"][0]

        def change_revision_length(d):
            phase = at(d, "noise", 10)
            phase["product"]["raw"] += 1
            # Keep the serving and client records consistent. The change is
            # only visible by matching the unmodified price across ticks.
            for group in phase["requests"].values():
                for reply in group:
                    if reply["kind"] == "product":
                        reply["raw"] += 1

        for i, change in enumerate(
            (
                change_revision_length,
                lambda d: d.update(plan_sha256="0" * 64),
                lambda d: d.update(cartCount=True),
                lambda d: d["cases"][0].update(restart=False),
                lambda d: d["cases"][0].update(staleRejected=False),
                lambda d: at(d)["order"].reverse(),
                lambda d: at(d).update(link="https://example.invalid/foreign.json"),
                lambda d: at(d, "long", 7).update(link="notice-1234567890abcdef.json"),
                lambda d: at(d)["requests"]["confirm"].reverse(),
                lambda d: at(d)["requests"]["full"][0].update(wire=True),
                lambda d: at(d)["requests"]["fresh"][0].update(sha="0" * 64),
                lambda d: at(d, "missing")["requests"]["link"][0].update(status=200),
                lambda d: at(d, "unsafe")["state"]["link"].update(
                    link="notice-1234567890abcdef.json"
                ),
                lambda d: at(d, "old")["requests"]["fresh"].pop(),
                lambda d: at(d, "just")["seen"]["fresh"].update(source="age"),
                lambda d: at(d, "noise", 1).update(
                    product=at(d, "noise", 0)["product"]
                ),
                lambda d: cached(d).update(condition=None),
                lambda d: cached(d).update(etag=None),
                lambda d: cached(d).update(raw=1),
                lambda d: cached(d).update(zip=1),
                lambda d: at(d, "long", 2)["state"]["tag"].update(shipping=2500),
                lambda d: at(d, "phantom", 1)["state"]["fresh"].update(spent=False),
                lambda d: at(d, "revoke")["requests"].update(full=[]),
                lambda d: at(d)["probe"].update(unit=96000, shipping=4000),
                lambda d: at(d)["carts"].pop("tag"),
                lambda d: at(d, "never")["messages"].update(
                    full={"sku": "LEAD-B", "total": 100000}
                ),
                lambda d: at(d, "expiry").update(received=lab.END - 1),
                lambda d: at(d).update(ack=0),
                lambda d: at(d).update(
                    rows={"full": {"visible": False, "text": "LEAD-B 100000"}}
                ),
            )
        ):
            with self.subTest(change=i):
                data = deepcopy(self.runs[0])
                change(data)
                with self.assertRaises(ValueError):
                    lab.audit("first", data)
