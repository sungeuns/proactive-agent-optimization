"""Noncommercial PromoFull replay. Only anonymous count tables leave extraction."""

import hashlib
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

from . import catch_renew_panel as panel
from . import catch_seen_history as other
from . import shift_history as archive

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "results/catch-renew-rulerelay-prior.json"
BLOCKS = ("city_oct", "city_new", "city_dec", "bareket", "good_dec", "netiv_dec")
CODE = re.compile(r'"itemcode": "([0-9]+)"')


def need(ok):
    if not ok:
        raise ValueError("Public offer replay mismatch")


class Items(dict):
    def add(self, row):
        k = row["chainid"], row["storeid"], row["promotionid"]
        if k not in self:
            self[k] = {
                s
                for s in CODE.findall(row.get("groups", row.get("promotionitems", "")))
                if s.strip("0")
            }


def files():
    available = panel.sources() | other.sources()
    return {name: available[name] for name in BLOCKS}


def windows(days, path):
    """Single prospective forecast based on first observations, with no future retraining."""
    if len(path) < 2:
        return "single"
    (s1, _, d1), (s2, e2, d2) = path[:2]
    if d1 >= d2 or s2 <= s1:
        return "ordering"
    guess = s2 + (s2 - s1)
    if guess <= d2:
        return "late"
    if guess > days[-1]:
        return "outside"
    if len(path) < 3:
        return "no_third" if guess in days else "no_file"
    s3, e3, _ = path[2]
    if s3 <= d2:
        return "already_started"
    if guess != s3:
        return "different"
    if e2 is None or e3 is None:
        return "ambiguous"
    if e3 - s3 == e2 - s2:
        return "exact"
    return "start_only"


def expiry(first, second, third):
    """Unordered output contains no campaign or item identifier."""
    (a, A), (b, B), (c, C) = first, second, third
    for k, x in A.items():
        y = B.get(k)
        if not (y and x.start == y.start <= a < x.end and b < min(x.end, y.end)):
            continue
        change = (y.end > x.end) - (y.end < x.end)
        z = C.get(k)
        if not z:
            mark = "missing"
        elif z.start != x.start:
            mark = "new_start"
        elif z.end == y.end:
            mark = "second"
        elif z.end == x.end:
            mark = "first"
        else:
            mark = "neither"
        yield (
            change,
            int(x.terms == y.terms),
            mark,
            int(bool(z and x.terms == z.terms)),
            int(c < min(x.end, y.end)),
            (min(x.end, y.end) - b).days,
        )


def extract(rows):
    days = [date.fromisoformat(m["day"]) for _, m in rows]
    need(sorted(set(days)) == days)
    paths = {}
    announced = set()
    observed = set()
    history = []
    daysums = []
    endrows = Counter()
    for path, m in rows:
        items = Items()
        day, offers, audit = archive.read(path, items)
        need(
            day.isoformat() == m["day"]
            and audit["sha256"] == m["sha256"]
            and audit["bytes"] == m["bytes"]
        )
        live = Counter()
        starts = {}
        for k, r in offers.items():
            if r.start > days[-1] or r.end <= day:
                continue
            if r.start > day:
                for sku in items[k]:
                    announced.add((k, sku, r.start))
                continue
            for sku in items[k]:
                key = k[:2], sku
                live[key] += 1
                if r.start <= days[0]:
                    continue
                observed.add((k, sku, r.start))
                j = (key, r.start)
                starts[j] = r.end if starts.get(j, r.end) == r.end else None
        for (key, s), end in starts.items():
            seen = paths.setdefault(key, [])
            if len(seen) < 3 and all(u[0] != s for u in seen):
                seen.append((s, end, day))
        history.append((day, offers))
        if len(history) == 3:
            endrows.update(expiry(*history))
            history.pop(0)
        daysums.append(
            [
                len(live),
                sum(n >= 2 for n in live.values()),
                sum(live.values()),
                len(offers),
            ]
        )
    # A last-minute row with the same nominal start could reappear after an
    # edit. An advance row has a strictly earlier observation than any live row.
    trace = Counter(windows(days, path) for path in paths.values())
    return {
        "volume": daysums,
        "future": [len(announced), len(observed), len(announced & observed)],
        "recurrence": dict(trace),
        "edits": [[*k, n] for k, n in sorted(endrows.items())],
    }


def manifest():
    return {
        name: [[m["day"], m["sha256"], m["bytes"]] for _, m in rows]
        for name, rows in files().items()
    }


def capture():
    data = {}
    for name, rows in files().items():
        print(name, flush=True, file=sys.stderr)
        data[name] = extract(rows)
        print(
            data[name]["future"], data[name]["recurrence"], flush=True, file=sys.stderr
        )
    return {
        "blocks": data,
        "files": manifest(),
        "credit": other.CREDIT
        | {
            "changes": "Daily anonymous SKU counts and conditional expiry comparisons. Noncommercial research only."
        },
    }


def correction(rows, strict=True, before=False):
    """Score A vs B on subsequently observed C. Missing C remains unresolved."""
    totals = Counter(
        dict.fromkeys(
            (
                "pairs",
                "extended",
                "shorter",
                "within_one_day",
                "verified",
                "edited_verified",
                "old",
                "latest",
                "only_extend",
                "only_shorten",
                "gain",
                "loss",
                "neither",
                "unknown",
            ),
            0,
        )
    )
    for direction, ab, answer, ac, early, lead, n in rows:
        need(
            direction in (-1, 0, 1)
            and answer in ("missing", "new_start", "first", "second", "neither")
        )
        need(all(v in (0, 1) for v in (ab, ac, early)) and lead >= 1 and n > 0)
        if (strict and not ab) or (before and not early):
            continue
        totals["pairs"] += n
        totals["extended"] += n * (direction == 1)
        totals["shorter"] += n * (direction == -1)
        totals["within_one_day"] += n * (direction != 0 and lead == 1)
        if answer in ("missing", "new_start") or (strict and not ac):
            if direction:
                totals["unknown"] += n
            continue
        totals["verified"] += n
        old = answer == "first" or (not direction and answer == "second")
        latest = answer == "second"
        totals["old"] += n * old
        totals["latest"] += n * latest
        totals["only_extend"] += n * (latest if direction > 0 else old)
        totals["only_shorten"] += n * (latest if direction < 0 else old)
        if direction:
            totals["edited_verified"] += n
            totals["gain"] += n * latest
            totals["loss"] += n * old
            totals["neither"] += n * (not old and not latest)
    need(
        totals["extended"] + totals["shorter"]
        == totals["unknown"] + totals["edited_verified"]
    )
    need(totals["latest"] - totals["old"] == totals["gain"] - totals["loss"])
    return dict(totals)


def summarize(data):
    need(data["files"] == manifest() and set(data["blocks"]) == set(BLOCKS))
    seen = set()
    output = {}
    for name in BLOCKS:
        block = data["blocks"][name]
        inputs = data["files"][name]
        for _, digest, _ in inputs:
            need(digest not in seen)
            seen.add(digest)
        need(len(block["volume"]) == len(inputs))
        for active, overlap, links, valid in block["volume"]:
            need(
                links >= active + overlap >= overlap >= 0
                and active >= overlap
                and valid > 0
            )
        columns = list(map(sum, zip(*block["volume"], strict=True)))
        offered, appeared, confirmed = block["future"]
        need(0 <= confirmed <= min(offered, appeared))
        r = Counter(block["recurrence"])
        matched = r["exact"] + r["start_only"] + r["ambiguous"]
        compare = matched + r["different"]
        forecasts = compare + r["already_started"] + r["no_third"] + r["no_file"]
        need(forecasts <= r.total() <= appeared)
        output[name] = {
            "days": len(inputs),
            "volume": columns,
            "future": block["future"],
            "repeated": [
                r.total(),
                r.total() - r["single"],
                forecasts,
                compare,
                matched,
                r["exact"],
            ],
            "strict": correction(block["edits"]),
            "early": correction(block["edits"], before=True),
            "relaxed": correction(block["edits"], strict=False),
        }
    return output


def priced_check():
    """Secondary check on existing restricted future quotes. Dates may overlap."""
    raw = (ROOT / "results/measured/catch-window-history.json").read_bytes()
    need(
        hashlib.sha256(raw).hexdigest()
        == "d23a6fc4739a8df7507250c2aac50d661ab382c979ea91ae326159538c6d152b"
    )
    result = {}
    for name, source in json.loads(raw)["data"].items():
        sets = []
        for value in source["7"].values():
            v = value["restricted"]
            a, b = v["same_start"], v["future"]
            need(0 <= a <= b and b > 0)
            sets.append((a, b))
        result[name] = [
            len(sets),
            sum(x == 0 for x, y in sets),
            list(max(sets, key=lambda p: p[0] / p[1])),
        ]
    return result


PIN = "74c27d6e71f89931667dd52cd7b08c7472b45b2395a53c57f2c99871e55789cc"


def frozen():
    raw = FILE.read_bytes()
    need(hashlib.sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def main():
    need(sys.argv[1:] in ([], ["--raw"]))
    data = frozen()
    if sys.argv[1:]:
        need(capture() == data)
    print(
        json.dumps(
            {"reports": summarize(data), "priced": priced_check()}, sort_keys=True
        )
    )


if __name__ == "__main__":
    main()
