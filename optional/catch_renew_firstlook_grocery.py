"""Compare two Bulgarian grocery previews against opening morning and the agent's text input."""

import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "artifacts/ow-firstlook-grocery"
PLAN = ROOT / "research/catch-renew-firstlook-grocery-plan.ko.md"
OUT = ROOT / "results/catch-renew-firstlook-grocery.json"
PIN = "d54d9d11c11dcebfef84435591b0761ea29cb602fa8f58f2e290e16915f41f2d"
SOURCES = [
    ["2026-12-20T20:07:44Z", "12b2efb8a5a8361c2215067f435c45f18e5cd9c4"],
    ["2026-12-21T07:23:15Z", "24ada98d5c590bc4309aaf73f242f060786433cb"],
    ["2026-12-27T20:42:11Z", "d2b9caf2a807fa14d4411041c1d5c2c50bbea5cc"],
    ["2026-12-28T08:20:41Z", "ce9e5384516987555cdf0a5e17d86f0be78cddd8"],
]
CARD = "само с Kaufland Card"
PRICES = re.compile(r"(\d+\.\d{2}) €(?: \(преди (\d+\.\d{2}) €\))?")


def need(ok):
    if not ok:
        raise ValueError("inconsistent Kaufland preview")


def clean(value):
    return " ".join((value or "").split())


def cents(value):
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        return None
    n = Decimal(value) * 100
    return int(n) if n.is_finite() and n > 0 and n == int(n) else None


class Offer(NamedTuple):
    name: str
    brand: str
    unit: str
    begin: date
    end: date
    price: int
    old: int | None
    note: str
    category: str

    @property
    def key(self):
        return self.name, self.brand, self.unit

    @property
    def card(self):
        return self.note.startswith(CARD)

    @property
    def simple(self):
        return not self.note and self.old is not None and self.old > self.price


def from_json(raw):
    data = json.loads(raw, parse_float=Decimal)
    rows = [r for r in data["offers"] if r["store"] == "Kaufland"]
    need(data["status"]["Kaufland"] == f"ok, {len(rows)} offers")
    valid = []
    for r in rows:
        try:
            start = date.fromisoformat(r["valid_from"])
            end = date.fromisoformat(r["valid_to"])
        except (ValueError, TypeError):
            continue
        price = cents(r["price_eur"])
        old = cents(r["old_price_eur"])
        if (
            start > end
            or price is None
            or (r["old_price_eur"] is not None and old is None)
        ):
            continue
        valid.append(
            Offer(
                clean(r["name"]),
                clean(r["brand"]),
                clean(r["unit"]),
                start,
                end,
                price,
                old,
                clean(r["note"]),
                clean(r["category"]),
            )
        )
    return data["generated"], len(rows) - len(valid), valid


def from_text(raw, generated):
    lines = raw.decode("utf-8").splitlines()
    need(f"Generated: {generated} (Europe/Sofia)" in lines)
    found = [i for i, line in enumerate(lines) if line.startswith("## Kaufland (")]
    need(len(found) == 1)
    pos = found[0]
    head = re.fullmatch(r"## Kaufland \((\d+) food offers\)", lines[pos])
    need(head is not None)
    items = []
    section = None
    for line in lines[pos + 1 :]:
        if line.startswith("## "):
            break
        if not line.strip():
            continue
        if line.startswith("### "):
            section = clean(line[4:])
            continue
        need(section and line.startswith("- "))
        fields = line[2:].split(" | ")
        need(len(fields) in (4, 5))
        name, price, unit, dates = fields[:4]
        amounts = PRICES.fullmatch(price)
        need(amounts is not None)
        current = cents(Decimal(amounts[1]))
        original = cents(Decimal(amounts[2])) if amounts[2] else None
        start, end = (date.fromisoformat(d) for d in dates.split(" - "))
        need(current and end >= start and (not amounts[2] or original))
        items.append(
            Offer(
                clean(name),
                "",
                clean(unit),
                start,
                end,
                current,
                original,
                clean(fields[4]) if len(fields) == 5 else "",
                section,
            )
        )
    need(len(items) == int(head[1]))
    return items


def snapshot(entry, folder):
    committed, revision = entry
    raw = (folder / f"{revision}.json").read_bytes()
    text = (folder / f"{revision}.md").read_bytes()
    generated, bad, offers = from_json(raw)
    food = from_text(text, generated)
    need(not (Counter(food) - Counter(offers)))
    # December observations only. In these two pairs Sofia is UTC+02.
    sofia = timezone(timedelta(hours=2))
    posted = datetime.fromisoformat(committed).astimezone(sofia)
    produced = datetime.strptime(generated, "%Y-%m-%d %H:%M").replace(tzinfo=sofia)
    need(posted.date() == produced.date() and posted >= produced)
    info = {
        "revision": revision,
        "utc": committed,
        "generatedLocal": generated,
        "invalid": bad,
        "offers": len(offers),
        "food": len(food),
        "sha256": sha256(raw).hexdigest(),
        "foodSHA256": sha256(text).hexdigest(),
    }
    return info, posted, offers, food


def index(rows, target):
    groups = defaultdict(list)
    n = empty = past = later = 0
    for row in rows:
        if row.begin < target:
            past += 1
            continue
        if row.begin > target:
            later += 1
            continue
        n += 1
        if not row.name:
            empty += 1
            continue
        groups[row.key].append(row)
    unique = {k: v[0] for k, v in groups.items() if len(v) == 1}
    many = {k for k, v in groups.items() if len(v) > 1}
    counts = {
        "earlier": past,
        "later": later,
        "starts": n,
        "empty": empty,
        "duplicateRows": n - empty - len(unique),
        "duplicateKeys": len(many),
        "unique": len(unique),
    }
    return counts, unique, many


def match(a, b):
    if a.price != b.price:
        return "priceChanged"
    return "exact" if a == b else "termsChanged"


def side(left, right):
    _, rows, _ = left
    _, other, repeated = right
    result = {}
    for group, selector in (
        ("all", lambda x: True),
        ("card", lambda x: x.card),
        ("simple", lambda x: x.simple),
        ("unitSimple", lambda x: x.simple and bool(x.unit)),
    ):
        tally = dict.fromkeys(
            [
                "n",
                "exact",
                "priceChanged",
                "termsChanged",
                "ambiguous",
                "unseen",
                "sameDayEnd",
                "endBeforeDay",
                "endSixDaysLater",
            ],
            0,
        )
        for key, row in rows.items():
            if not selector(row):
                continue
            tally["n"] += 1
            gap = (row.end - row.begin).days
            tally["sameDayEnd"] += int(gap == 0)
            tally["endBeforeDay"] += int(gap < 0)
            tally["endSixDaysLater"] += int(gap == 6)
            if key in repeated:
                label = "ambiguous"
            elif key in other:
                label = match(row, other[key])
            else:
                label = "unseen"
            tally[label] += 1
        result[group] = tally
    return result


def compare(before, after, target):
    a, b = index(before, target), index(after, target)
    strict = side(a, b)
    old, new = (
        Counter(x for x in entries if x.begin == target) for entries in (before, after)
    )
    shared = (old & new).total()
    return {
        "sameFactsWithIDsMax": shared,
        "extraWithIDsMax": shared - strict["all"]["exact"],
        "preview": a[0],
        "morning": b[0],
        "follow": strict,
        "traceBack": side(b, a),
    }


def compare_inputs(text, full, after, target):
    t, f, a = (index(rows, target) for rows in (text, full, after))
    signatures = Counter()
    for key, row in a[1].items():
        ok_text = t[1].get(key) == row
        ok_full = f[1].get(key) == row
        signatures[(ok_text, ok_full)] += 1
    return {
        "both": signatures[True, True],
        "textOnly": signatures[True, False],
        "jsonOnly": signatures[False, True],
        "neither": signatures[False, False],
    }


def pair(before, after):
    info_a, start, source_a, text_a = before
    info_b, end, source_b, text_b = after
    target = end.date()
    need(start.date() + timedelta(days=1) == target and target.weekday() == 0)
    task = datetime.combine(target, time(6, 43), tzinfo=end.tzinfo)
    return {
        "day": target.isoformat(),
        "snapshots": [info_a, info_b],
        "previewLeadSeconds": int((task - start).total_seconds()),
        "morningDelaySeconds": int((end - task).total_seconds()),
        "all": compare(source_a, source_b, target),
        "food": compare(text_a, text_b, target),
        "sameMorningFood": compare_inputs(text_a, source_a, text_b, target),
    }


def replay(folder=DATA):
    scans = [snapshot(entry, folder) for entry in SOURCES]
    rows = [pair(a, b) for a, b in zip(scans[::2], scans[1::2], strict=True)]
    return {"plan": sha256(PLAN.read_bytes()).hexdigest(), "weeks": rows}


def check(doc):
    need(doc["plan"] == sha256(PLAN.read_bytes()).hexdigest())
    need(len(doc["weeks"]) == 2)
    for i, row in enumerate(doc["weeks"]):
        need(row["day"] == ("2026-12-21", "2026-12-28")[i])
        need(row["previewLeadSeconds"] > 0 and row["morningDelaySeconds"] > 0)
        for j, src in enumerate(row["snapshots"]):
            need([src["utc"], src["revision"]] == SOURCES[2 * i + j])
            need(0 < src["food"] <= src["offers"])
            for kind, field in (("all", "offers"), ("food", "food")):
                info = row[kind][("preview", "morning")[j]]
                need(info["earlier"] + info["later"] + info["starts"] == src[field])
                need(
                    info["empty"] + info["duplicateRows"] + info["unique"]
                    == info["starts"]
                )
                need(info["duplicateRows"] >= 2 * info["duplicateKeys"])
                view = row[kind][("follow", "traceBack")[j]]
                need(view["all"]["n"] == info["unique"])
                need(
                    view["unitSimple"]["n"]
                    <= view["simple"]["n"]
                    <= info["unique"] - view["card"]["n"]
                )
                for counts in view.values():
                    need(all(type(n) is int and n >= 0 for n in counts.values()))
                    need(
                        counts["n"]
                        == sum(
                            counts[k]
                            for k in (
                                "exact",
                                "priceChanged",
                                "termsChanged",
                                "ambiguous",
                                "unseen",
                            )
                        )
                    )
                    need(
                        counts["sameDayEnd"] + counts["endSixDaysLater"] <= counts["n"]
                        and counts["endBeforeDay"] == 0
                    )
        for kind in ("all", "food"):
            counts = row[kind]
            bound = counts["sameFactsWithIDsMax"]
            need(bound <= min(counts["preview"]["starts"], counts["morning"]["starts"]))
            need(
                bound - counts["follow"]["all"]["exact"]
                == counts["extraWithIDsMax"]
                >= 0
            )
            for k in ("exact", "priceChanged", "termsChanged"):
                need(row[kind]["follow"]["all"][k] == row[kind]["traceBack"]["all"][k])
        sig = row["sameMorningFood"]
        need(sum(sig.values()) == row["food"]["morning"]["unique"])
        need(sig["both"] + sig["textOnly"] == row["food"]["traceBack"]["all"]["exact"])


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    doc = json.loads(raw)
    check(doc)
    return doc


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--raw"]):
        raise SystemExit("expected --raw or no arguments")
    report = frozen()
    if sys.argv[1:]:
        need(replay() == report)
    print(
        json.dumps(
            [
                {
                    "day": week["day"],
                    "morning": week["all"]["traceBack"]["all"],
                    "food": week["sameMorningFood"],
                }
                for week in report["weeks"]
            ]
        )
    )
