"""Audit timed store edits, HTTP revalidation and screen traces entirely offline."""

import hashlib
import json
import re
import unittest
from copy import deepcopy
from datetime import datetime, timezone

from optional.woo import recheck_reader as reader
from optional.woo import recheck_trial as trial
from optional.woo.screen import inspect
from tools.notice_changes import page

KEYS = "abcdefgh"
TERMS = [140000, 0, 10000]
TIMES = {
    "a": (),
    "b": (6200,),
    "c": (2200, 6200),
    "d": (2200, 6200),
    "e": (200, None),
    "f": (200, None),
    "g": tuple(range(200, 12000, 1000)),
    "h": (5200, None),
}
FIELDS = {"sent", "got", "if", "tag", "status", "bytes", "path", "start"}


def body(when, typed):
    doc = page("UTC", when, typed)
    raw = doc.encode("utf8")
    return '"' + hashlib.sha256(raw).hexdigest() + '"', len(raw)


class RecheckEvidence(unittest.TestCase):
    def history(self, t):
        case, changes = t["spec"]
        base = t["base"]
        self.assertEqual((t["enrolled"] // 1000 + 3) * 1000, base)
        self.assertLess(t["ready"], base)
        self.assertEqual(t["initial"][2:], TERMS)
        self.assertTrue(t["initial"][0] <= t["initial"][1] <= t["enrolled"])
        self.assertEqual(
            t["start"], changes[-1][1] if changes and case != "cancel" else 7
        )
        first, *later = t["history"]
        self.assertEqual(len(later), len(changes))
        prior = t["enrolled"]
        result = []
        for item, (delay, offset) in zip(
            t["history"], [(None, 7), *changes], strict=True
        ):
            self.assertEqual(item["delay"], delay)
            if delay is not None:
                self.assertGreaterEqual(item["before"], base + delay)
            self.assertTrue(
                prior <= item["before"] <= item["saved"] <= item["published"]
            )
            prior = item["published"]
            if offset is None:
                self.assertEqual(item["store"], {"cancelled": True})
                when = None
            else:
                sec = base // 1000 + offset
                self.assertLess(prior, sec * 1000)
                self.assertEqual(item["store"], {"alarm": sec, "end": sec + 4})
                when = datetime.fromtimestamp(sec, timezone.utc).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                )
            result.append((prior, when))
        self.assertLess(first["published"], t["ready"])
        return result

    def http(self, t, publications, *, reserve):
        self.assertEqual(set(t["reads"]), set(KEYS))
        self.assertEqual(set(t["prime"]), set(KEYS))
        base = t["base"]
        primed = publications[0][0]
        disabled = {k: t["revoked"] or base + 15000 for k in KEYS}
        for row in t["rows"]:
            for k in row["receipts"]:
                disabled[k] = row["to"]
        for k in KEYS:
            typed = k in "df"
            path = "/offer" if typed else "/notice"
            first = t["prime"][k]
            self.assertEqual(set(first), FIELDS)
            self.assertIsNone(first["if"])
            self.assertTrue(primed <= first["sent"] <= first["got"] <= t["ready"])
            primed = first["got"]
            self.assertEqual(first["path"], path)
            self.assertEqual(first["status"], 200)
            self.assertEqual(first["start"], publications[0][1])
            self.assertEqual(
                (first["tag"], first["bytes"]), body(first["start"], typed)
            )
            previous = first["tag"]
            delayed = reserve and k in "cd"
            waiting = delayed or k in "efh"
            log = t["reads"][k]
            offsets = (200, 3200) if delayed else TIMES[k]
            self.assertLessEqual(len(log), len(offsets))
            last = t["ready"]
            for i, r in enumerate(log):
                self.assertEqual(set(r), FIELDS | {"applied", "recorded"})
                sent, got = r["sent"], r["got"]
                self.assertTrue(last <= sent <= got <= r["recorded"])
                last = r["recorded"]
                if offsets[i] is not None:
                    self.assertGreaterEqual(sent, base + offsets[i])
                self.assertLess(sent, disabled[k])
                self.assertEqual(r["path"], path + ("?wait=6" if waiting else ""))
                self.assertEqual(r["if"], previous)
                # Select the representation available at the observed reply.
                # No reply in this trace crosses a subsequent edit on its way back.
                current = max(p for p in publications if p[0] <= got)
                self.assertEqual(r["start"], current[1])
                wrapped, size = body(current[1], typed)
                self.assertEqual(r["tag"], wrapped)
                changed = previous != wrapped
                self.assertEqual(r["status"], 200 if changed else 304)
                self.assertEqual(r["bytes"], size if changed else 0)
                self.assertIs(r["applied"], last <= disabled[k])
                if waiting:
                    if not changed:
                        self.assertGreaterEqual(got - sent, 6000)
                    else:
                        # A reader starting with an old ETag can return immediately.
                        # A matching ETag must unblock on the next publication.
                        at_send = max(p for p in publications if p[0] <= sent)
                        if body(at_send[1], typed)[0] == previous:
                            self.assertEqual(
                                current, next(p for p in publications if p[0] > sent)
                            )
                        else:
                            self.assertEqual(current, at_send)
                if not r["applied"] or current[1] is None:
                    self.assertEqual(i + 1, len(log))
                previous = wrapped
            if len(log) < len(offsets) and not (
                log and (not log[-1]["applied"] or log[-1]["start"] is None)
            ):
                next_delay = offsets[len(log)]
                self.assertIsNotNone(next_delay)
                self.assertGreaterEqual(base + next_delay, disabled[k])

    def oracle(self, t, start, end):
        case = t["spec"][0]
        middle = {"cancel": TERMS, "shipping": [104999, 15000, 10000]}.get(
            case, [90000, 0, 10000]
        )
        before = t["base"]
        windows = [
            (start - 1000, start, TERMS),
            (start + 250, end, middle),
            (end - 1000, end, middle),
            (end + 250, None, TERMS),
        ]
        for (a, b, *terms), (due, stop, expected) in zip(
            t["oracle"], windows, strict=True
        ):
            self.assertTrue(max(before, due) <= a <= b)
            if stop is not None:
                self.assertLess(b, stop)
            self.assertEqual(terms, expected)
            before = b
        if case == "revoked":
            self.assertTrue(t["base"] + 1250 <= t["revoked"] < start)
            self.assertFalse(t["rows"])
        else:
            self.assertIsNone(t["revoked"])
        self.assertIs(t["eligible"], middle[0] <= 100000 and t["revoked"] is None)
        return middle

    def check_trial(self, t, *, reserve=False):
        base = t["base"]
        start = base + t["start"] * 1000
        end = start + 4000
        self.http(t, self.history(t), reserve=reserve)
        middle = self.oracle(t, start, end)
        # Replay from only successful observed public responses. An unchanged
        # response must not replenish the cart budget or reset the due times.
        streams = {
            k: [t["prime"][k]]
            + [r for r in t["reads"][k] if r["applied"] and r["status"] == 200]
            for k in KEYS
        }
        calls = dict.fromkeys(KEYS, 0)
        used = {}
        sent = {}
        previous = base
        for row in [*t["rows"], None]:
            if row is None:
                observed = base + 14999
            else:
                self.assertTrue(row["signals"])
                observed = next(iter(row["signals"].values()))["observed"]
                self.assertTrue(previous <= observed <= row["from"] <= row["to"])
                previous = row["to"]
            expected = {}
            for k, stream in streams.items():
                if (
                    k in sent
                    or calls[k] == 2
                    or (t["revoked"] and t["revoked"] <= observed)
                ):
                    continue
                # Data and planner timestamps are whole milliseconds. If
                # publication recording and the planner share one millisecond,
                # either lock order is possible. Reject any other plan.
                clock = [r.get("recorded", r["got"]) for r in stream]
                first = sum(tick < observed for tick in clock) - 1
                stop = sum(tick <= observed for tick in clock)
                legal = {}
                for i in range(first, stop):
                    active = stream[i]
                    if active["start"] is None:
                        legal[None] = i
                        continue
                    lag = (550, 2550)[used.get((k, i), 0)]
                    opening = datetime.fromisoformat(active["start"])
                    due = int(opening.timestamp()) * 1000 + lag
                    legal[active["tag"] if due <= observed else None] = (i, due)
                signal = row["signals"].get(k) if row else None
                token = signal["tag"] if signal else None
                self.assertIn(token, legal)
                if token is not None:
                    i, due = legal[token]
                    expected[k] = {"due": due, "observed": observed, "tag": token}
                    calls[k] += 1
                    used[k, i] = used.get((k, i), 0) + 1
            if row is None:
                self.assertFalse(expected)
                break
            self.assertEqual(row["signals"], expected)
            self.assertEqual(row["carts"].keys(), expected.keys())
            matched = set()
            for k, (a, b, *terms) in row["carts"].items():
                self.assertTrue(row["from"] <= a <= b <= row["to"])
                self.assertFalse(a < start <= b or a < end <= b)
                self.assertEqual(terms, middle if start <= a < end else TERMS)
                if terms[0] <= 100000:
                    matched.add(k)
            self.assertEqual(row["receipts"].keys(), matched)
            self.assertEqual(row["issued"].keys(), matched)
            for k in matched:
                done = row["carts"][k][1]
                issued, duration = row["issued"][k]
                self.assertEqual(duration, 750)
                self.assertTrue(done <= issued <= row["to"])
                receipt = row["receipts"][k]
                self.assertEqual(set(receipt), {"sku", "total", "received"})
                self.assertEqual((receipt["sku"], receipt["total"]), ("UTC", 90000))
                self.assertTrue(done // 1000 <= receipt["received"] <= issued // 1000)
                sent[k] = issued - base
        self.assertEqual(set(t["screens"]), set(KEYS))
        for k, screen in t["screens"].items():
            ticks = screen["samples"]["ticks"]
            self.assertEqual(len(ticks), len(t["screens"]["a"]["samples"]["ticks"]))
            self.assertLess(ticks[0], 0)
            self.assertGreaterEqual(ticks[-1], 15500)
            score = inspect(
                screen["samples"],
                start=start - base,
                end=end - base,
                eligible=t["eligible"],
            )
            self.assertEqual(screen["score"], score)
            self.assertEqual(screen["requested_ms"], sent.get(k))
            self.assertEqual(score["counts"]["wrong"], 0)
            self.assertEqual(len(score["brackets"]), int(k in sent))
            if k in sent:
                self.assertGreaterEqual(score["brackets"][0]["by"], sent[k])
            elif not t["eligible"]:
                self.assertEqual(score["outcome"], "quiet")

    def audit_report(self, report, cases, *, reserve=False):
        data = json.loads(report.read_bytes())
        lanes = reader.LANES
        if reserve:
            lanes = lanes[:2] + ("reserve", "reserve_offer") + lanes[4:]
            self.assertEqual(lanes, trial.RESERVE_LANES)
        self.assertEqual(tuple(data["lanes"]), lanes)
        self.assertEqual(reader.TIMES, TIMES)
        self.assertIs(type(data["orders"]), int)
        self.assertEqual(data["orders"], 0)
        self.assertEqual(data["versions"]["wordpress"], "7.2")
        self.assertEqual(data["versions"]["woocommerce"], "11.4.1")
        self.assertEqual(
            [t["spec"] for t in data["trials"]], json.loads(json.dumps(cases))
        )
        previous = 0
        for t in data["trials"]:
            with self.subTest(spec=t["spec"]):
                self.assertGreater(t["initial"][0], previous)
                self.check_trial(t, reserve=reserve)
                previous = t["base"] + max(
                    s["samples"]["ticks"][-1] for s in t["screens"].values()
                )

    def test_report(self):
        self.audit_report(trial.REPORT, trial.CASES)

    def test_reserve_report(self):
        self.audit_report(trial.RESERVE_REPORT, trial.RESERVE, reserve=True)

    def test_public_clock_is_only_announced_fact(self):
        # All event-specific content is the public timestamp and static SKU.
        # Replacing the public time recovers exactly one template per format.
        forms = {False: set(), True: set()}
        for t in (
            json.loads(trial.REPORT.read_bytes())["trials"]
            + json.loads(trial.RESERVE_REPORT.read_bytes())["trials"]
        ):
            for _, when in self.history(t):
                plain, offer = (page("UTC", when, b) for b in (False, True))
                if when is None:
                    self.assertEqual(offer, plain)
                    self.assertIn("UTC 할인 예고 취소", offer)
                    self.assertNotIn("<script", offer)
                    continue
                for typed, html in ((False, plain), (True, offer)):
                    forms[typed].add(html.replace(when, "CLOCK"))
                self.assertNotIn("<script", plain)
                self.assertIn(f'<time datetime="{when}">{when}</time>', plain)
                self.assertEqual(plain.count(when), 2)
                marker = r'<script type="application/ld\+json">(.*?)</script>'
                self.assertEqual(re.sub(marker, "", offer), plain)
                self.assertEqual(len(re.findall(marker, offer)), 1)
                self.assertEqual(
                    json.loads(re.findall(marker, offer)[0]),
                    {
                        "@context": "https://schema.org",
                        "@type": "Offer",
                        "sku": "UTC",
                        "validFrom": when,
                    },
                )
        for templates in forms.values():
            self.assertEqual(len(templates), 1)
            self.assertNotRegex(next(iter(templates)), r"[0-9]{5,}")

    def test_budget_exhaustion_and_controls(self):
        trials = json.loads(trial.REPORT.read_bytes())["trials"]
        stress, shipping, revoked, cancel = trials[-4:]
        self.assertEqual(
            [t["spec"][0] for t in trials[-4:]],
            ["three", "shipping", "revoked", "cancel"],
        )
        for k in "ef":
            log = stress["reads"][k]
            self.assertEqual(len(log), 2)
            self.assertTrue(all(r["status"] == 200 for r in log))
            self.assertLess(log[-1]["got"], stress["history"][-1]["before"])
            self.assertNotEqual(log[-1]["start"], self.history(stress)[-1][1])
        self.assertFalse(revoked["rows"])
        self.assertFalse(
            any(r["issued"] for t in (shipping, cancel) for r in t["rows"])
        )
        self.assertEqual([set(row["carts"]) for row in cancel["rows"]], [{"a"}, {"a"}])
        for k in "bcdefgh":
            last = cancel["reads"][k][-1]
            self.assertTrue(last["applied"])
            self.assertIsNone(last["start"])

    def test_reject_altered_publications_or_inferred_alarm(self):
        stable, early, *_ = json.loads(trial.REPORT.read_bytes())["trials"]
        for original, path, value in (
            (stable, ("reads", "e", 0, "status"), 200),
            (stable, ("reads", "g", 0, "bytes"), 1),
            (stable, ("reads", "e", 0, "got"), stable["base"] + 500),
            (early, ("history", 1, "store", "alarm"), 0),
            (early, ("prime", "b", "start"), early["reads"]["b"][0]["start"]),
            (early, ("reads", "c", 0, "if"), None),
            (early, ("reads", "d", 0, "tag"), early["reads"]["c"][0]["tag"]),
            (early, ("reads", "e", 1, "applied"), True),
            (early, ("oracle", 1, 2), 1),
            (early, ("rows", 0, "signals", "c", "due"), 0),
            (early, ("rows", 0, "carts", "c", 2), 0),
            (early, ("screens", "a", "score", "confirmed"), None),
        ):
            changed = deepcopy(original)
            child = changed
            for key in path[:-1]:
                child = child[key]
            child[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(AssertionError):
                self.check_trial(changed)

    def test_hold_second_request_for_last_edit(self):
        repeated, early, *_ = json.loads(trial.RESERVE_REPORT.read_bytes())["trials"]
        self.assertEqual(
            repeated["spec"],
            json.loads(trial.REPORT.read_bytes())["trials"][-4]["spec"],
        )
        self.assertEqual(early["start"], 1)
        self.assertLess(early["oracle"][0][1], early["history"][1]["before"])
        edits = self.history(repeated)
        for reserved, immediate in (("c", "e"), ("d", "f")):
            r = repeated["reads"][reserved]
            e = repeated["reads"][immediate]
            self.assertEqual([log["start"] for log in r], [edits[1][1], edits[3][1]])
            self.assertEqual([log["start"] for log in e], [edits[1][1], edits[2][1]])
            self.assertLess(e[1]["sent"], edits[2][0])
            self.assertGreaterEqual(r[1]["sent"], edits[3][0])
            # This forged send would see the right content but start before the
            # declared 3.2 s threshold, so the HTTP history must still fail.
            changed = deepcopy(repeated)
            changed["reads"][reserved][1]["sent"] = repeated["base"] + 3199
            with self.assertRaises(AssertionError):
                self.check_trial(changed, reserve=True)
        with self.assertRaises(AssertionError):
            self.check_trial(repeated, reserve=False)
