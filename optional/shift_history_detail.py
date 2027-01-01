"""Separate first-observed announcements and repeated end changes under stricter identities."""

import argparse
import json
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import NamedTuple

from . import shift_history as h

OUT = h.OUT.with_name("shift-history-detail.json")
HISTORICAL = {
    "bareket": tuple(v for v in sorted(h.a.c.SHA) if v < 749),
    "citymarketshops": (675, 681, 682, 689, 695, 696),
}


class Notice(NamedTuple):
    start: date
    end: date
    terms: bytes
    items: str | None
    prices: str | None


class Capture(dict):
    def add(self, row):
        key = row["chainid"], row["storeid"], row["promotionid"]
        if key in self:
            return
        raw = row.get("groups", row.get("promotionitems", ""))
        if not hasattr(self, "lookup"):
            self.lookup = {}
        fingerprint = h.b.digest(raw.encode())
        if fingerprint not in self.lookup:
            self.lookup[fingerprint] = self.decode(raw)
        self[key] = self.lookup[fingerprint]

    @staticmethod
    def decode(raw):
        codes = set(re.findall(r'"itemcode": "([0-9]+)"', raw))
        prices = h.a.h.prices(raw)
        units = {}
        for (code, _, _, minimum, _, _), amount in prices.items():
            if re.fullmatch(r"1(?:[.]0+)?", minimum):
                units.setdefault(code, set()).add(amount)
        return (
            h.b.digest(",".join(sorted(codes)).encode()) if codes else None,
            h.b.digest(repr(sorted(prices.items())).encode()) if prices else None,
            {k for k, v in units.items() if len(v) == 1},
        )


def source(folder, seller, versions, known=None):
    series = []
    day_codes = []
    audits = {}
    for v in versions:
        name = f"{v}.csv" if seller == "bareket" and v < 749 else f"{seller}-{v}.csv"
        values = Capture()
        day, offers, audit = h.read(folder / name, values)
        checksum = known["files"][name]["sha256"] if known else h.a.SHA[name]
        h.require(audit["sha256"] == checksum)
        audits[name] = checksum
        if series and series[-1][0] == day:
            series.pop()
            day_codes.pop()
        h.require(not series or series[-1][0] < day)
        entries = {}
        codes = set()
        for k, v in offers.items():
            items, prices, units = values[k]
            entries[k] = Notice(v.start, v.end, v.terms, items, prices)
            if v.end > day:
                codes.update((k[:2], sku, v.start) for sku in units)
        series.append((day, entries))
        day_codes.append(codes)
    return series, day_codes, audits


def classify(series, sets):
    first = defaultdict(list)
    for i, keys in enumerate(sets):
        for key in keys:
            first[key].append(i)
    branches = [{k[:2] for k in data} for _, data in series]
    prior = set()
    previous = {}
    scheduled = []
    for i, keys in enumerate(sets):
        scheduled.append({k[:2] for k in keys if k[2] > series[i][0]})
        previous[i] = {k[:2] for k in keys if k[:2] in prior}
        prior.update(k[:2] for k in keys)
    labels = defaultdict(Counter)
    dates = defaultdict(Counter)
    for key, indices in first.items():
        branch, _, start = key
        i = indices[0]
        day = series[i][0]
        lead = (start - day).days
        label = ("first_" if not i else "new_") + (
            "before" if lead > 0 else "same" if not lead else "late"
        )
        stats = labels[label]
        stats["events"] += 1
        if i and branch in branches[i - 1]:
            stats["branch_present"] += 1
            if key[:2] not in scheduled[i - 1]:
                stats["no_prior_schedule"] += 1
                if key[:2] in previous[i]:
                    stats["known_no_prior_schedule"] += 1
            if key[:2] in previous[i]:
                stats["product_known"] += 1
        dates[label][str(day)] += 1
        stats["after_panel"] += int(start > series[-1][0])
        stats["one_day"] += int(lead == 1)
        stats["seen_again"] += int(len(indices) > 1)
        stats["next_same"] += int(len(indices) > 1 and indices[1] == i + 1)
        stats["no_next"] += int(i + 1 == len(series))
        stats["gap_then_return"] += int(len(indices) != indices[-1] - i + 1)
        stats["continuous_to_end"] += int(
            i + 1 < len(series) and len(indices) == len(series) - i
        )
        if i + 1 < len(series) and not (len(indices) > 1 and indices[1] == i + 1):
            stats["missing_next"] += 1
            stats["branch_missing_next"] += int(branch not in branches[i + 1])
        if lead > 0:
            due = next(
                (j for j, (stamp, _) in enumerate(series) if stamp >= start), None
            )
            if due is not None:
                stats["due"] += 1
                stats["due_same"] += int(due in indices)
    return {
        label: {"stats": dict(v), "by_first": dates[label]}
        for label, v in labels.items()
    }


def detect(series):
    output = {}
    for identity in ("id", "items", "prices", "terms"):
        rows = Counter()
        events = Counter()
        for seq, stop in h.chains(series, "id", "end"):
            sample = h.replay(seq, stop, "end")
            if not sample or sample[1] < 2:
                continue
            first = next(i for i, (d, s) in enumerate(seq) if s.start <= d < s.end)
            seen = seq[first:]
            changes = [
                idx
                for idx in range(1, len(seen))
                if seen[idx][1].end != seen[idx - 1][1].end
            ]
            if identity != "id":
                field = getattr(seen[0][1], identity)
                if field is None or any(getattr(r, identity) != field for _, r in seen):
                    continue
                if any(r.start != seen[0][1].start for _, r in seen):
                    continue
            events[tuple(str(seen[j][0]) for j in changes)] += 1
            rows[sample] += 1
        output[identity] = {
            "rows": [[*key, n] for key, n in sorted(rows.items())],
            "times": [[list(k), n] for k, n in sorted(events.items())],
        }
    return output


def report(series, codes):
    entries = [
        {(k[:2], k[2], v.start) for k, v in offers.items() if v.end > day}
        for day, offers in series
    ]
    return {
        "dates": [str(d) for d, _ in series],
        "campaigns": classify(series, entries),
        "items": classify(series, codes),
        "multiple": detect(series),
        "strict_end": h.score(series, "end", "terms"),
    }


def run(folder, old_bareket, old_city):
    current = h.verify(json.loads(h.OUT.read_bytes()))["sellers"]
    result = {}
    for seller, p in (("bareket", old_bareket), ("citymarketshops", old_city)):
        ss, cc, _ = source(folder, seller, h.VERSIONS, current[seller])
        before, items, audit = source(p, seller, HISTORICAL[seller])
        if seller == "bareket":
            before = before + ss
            items = items + cc
        result[seller] = {
            "main": report(ss, cc),
            "additional": report(before, items),
            "extra_files": audit,
        }
    return result


def verify(result):
    h.require(result.keys() == h.SELLERS.keys())
    main = h.verify(json.loads(h.OUT.read_bytes()))["sellers"]
    for seller, panels in result.items():
        h.require(main[seller]["end"]["terms"] == panels["main"]["strict_end"])
        expected_dates = sorted({f["day"] for f in main[seller]["files"].values()})
        h.require(expected_dates == panels["main"]["dates"])
        h.require(len(panels["extra_files"]) == len(HISTORICAL[seller]))
        for name, checksum in panels["extra_files"].items():
            h.require(h.a.SHA[name] == checksum)
        for part in ("main", "additional"):
            data = panels[part]
            h.require(
                len(data["dates"]) == len(set(data["dates"]))
                and data["dates"] == sorted(data["dates"])
            )
            for group in ("campaigns", "items"):
                for label, values in data[group].items():
                    st = Counter(values["stats"])
                    h.require(
                        all(
                            type(n) is int and 0 <= n <= st["events"]
                            for n in st.values()
                        )
                    )
                    h.require(sum(values["by_first"].values()) == st["events"])
                    h.require(
                        all(
                            d in data["dates"]
                            and ((d == data["dates"][0]) == label.startswith("first_"))
                            and type(n) is int
                            and n > 0
                            for d, n in values["by_first"].items()
                        )
                    )
                    h.require(st["continuous_to_end"] <= st["next_same"])
                    h.require(st["branch_missing_next"] <= st["missing_next"])
                    h.require(
                        st["gap_then_return"]
                        <= st["seen_again"] - st["continuous_to_end"]
                    )
                    h.require(
                        st["events"]
                        == st["no_next"] + st["next_same"] + st["missing_next"]
                    )
                    h.require(st["next_same"] <= st["seen_again"] <= st["events"])
                    h.require(
                        st["product_known"] <= st["branch_present"] <= st["events"]
                    )
                    h.require(
                        st["known_no_prior_schedule"]
                        <= st["no_prior_schedule"]
                        <= st["branch_present"]
                    )
                    h.require(st["known_no_prior_schedule"] <= st["product_known"])
                    if label.endswith("before"):
                        h.require(
                            st["due_same"]
                            <= st["due"]
                            == st["events"] - st["after_panel"]
                        )
            for values in data["multiple"].values():
                summary = h.summarize(values["rows"])
                h.require(
                    summary["multiple"]
                    == summary["registered"]
                    == sum(n for _, n in values["times"])
                )
            h.require(
                h.summarize(data["strict_end"]["rows"]) == data["strict_end"]["totals"]
            )
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", nargs=3, type=Path)
    p.add_argument("--replay", nargs=3, type=Path)
    opt = p.parse_args()
    if opt.measure:
        OUT.write_text(
            json.dumps(verify(run(*opt.measure)), sort_keys=True, indent=2) + "\n"
        )
    result = verify(json.loads(OUT.read_bytes()))
    if opt.replay:
        h.require(run(*opt.replay) == result)
    for seller, panels in result.items():
        for part in ("main", "additional"):
            data = panels[part]
            print(
                seller,
                part,
                {k: v["stats"]["events"] for k, v in data["items"].items()},
            )
