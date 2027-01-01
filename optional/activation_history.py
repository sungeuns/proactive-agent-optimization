"""First observable promotion starts, using pinned PromoFull archives offline."""

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from . import change_history as c
from . import return_history as h
from . import return_more

OUT = c.OUT.with_name("activation-history.json")
SHA = {
    **{f"{v}.csv": digest for v, digest in c.SHA.items()},
    **h.SHA,
    **return_more.CHECKSUMS,
}
LAGS = (0, 1, 2, 3, 7)
DAY = timedelta(days=1)


@dataclass
class Snapshot:
    day: date
    offers: dict = field(default_factory=dict)
    blocked: set = field(default_factory=set)
    updated: dict = field(default_factory=dict)
    normalized: dict = field(default_factory=dict)
    priced: set = field(default_factory=set)
    midnight: set = field(default_factory=set)
    counts: Counter = field(default_factory=Counter)

    def add(self, row, match):
        """Keep the two dates separate so a pure start change is testable."""
        k = row["chainid"], row["storeid"], row["promotionid"]
        if k[:2] != match.group(1, 2) or not k[0].strip("0"):
            self.counts["uncertain_branch"] += 1
            return
        c.require(k[2].isdecimal())
        items = row.get("groups", row.get("promotionitems", ""))
        if not re.search(r'"itemcode": "[0-9]+"', items):
            self.blocked.add(k)
            self.counts["missing_item"] += 1
            return
        suffix = "datetime" if "promotionstartdatetime" in row else "date"
        start, end = (row.pop(f"promotion{x}{suffix}") for x in ("start", "end"))
        if not start.startswith("20") or not end.startswith("20"):
            self.blocked.add(k)
            self.counts["invalid_calendar"] += 1
            return
        # Fail closed if new inputs supply offsets, non-midnight times or a
        # different convention. There is no instant to derive in this sample.
        hour = row["promotionstarthour"]
        c.require(
            start[10:] == end[10:] == ("T00:00:00.000" if suffix == "datetime" else "")
        )
        c.require(hour in ("''", "00:00:00", "00:00:00.000"))
        updated = [row.pop("promotionupdate" + col, "") for col in ("time", "date")]
        terms = hashlib.sha256(json.dumps(row, sort_keys=True).encode()).digest()
        offer = c.Offer(
            date.fromisoformat(start[:10]), date.fromisoformat(end[:10]), terms
        )
        if offer.start >= offer.end:
            self.blocked.add(k)
            self.counts["nonpositive_window"] += 1
            return
        # Update dates are diagnostics only, never a proxy for public availability.
        times = [date.fromisoformat(t[:10]) for t in updated if t.startswith("20")]
        if times:
            self.updated[k] = max(*times, self.updated.get(k, date.min))
        if k in self.offers:
            if self.offers[k] == offer:
                self.counts["duplicates"] += 1
            else:
                self.blocked.add(k)
                self.counts["conflicts"] += 1
            return
        self.offers[k] = offer
        # Sensitivity from return_history. Defensively retain every actual rate.
        if row.get("discountrate") == "''":
            del row["discountrate"]
            self.normalized[k] = hashlib.sha256(
                json.dumps(row, sort_keys=True).encode()
            ).digest()
        if offer.start > self.day:
            if h.prices(items):
                self.priced.add(k)
            if hour != "''":
                self.midnight.add(k)


def read(path):
    with path.open("rb") as source:
        c.require(hashlib.file_digest(source, "sha256").hexdigest() == SHA[path.name])
    dates = {}
    old = csv.field_size_limit(32_000_000)
    try:
        with path.open(encoding="utf8", newline="") as source:
            for n, row in enumerate(c.restore(csv.DictReader(source)), 1):
                match = h.PATTERN.fullmatch(row.pop("file_name"))
                c.require(match)
                day = date.fromisoformat(match[3])
                if day not in dates:
                    dates[day] = Snapshot(day)
                dates[day].add(row, match)
    finally:
        csv.field_size_limit(old)
    c.require(dates)
    # One file is one read opportunity. Older days are a sensitivity only.
    snap = dates[max(dates)]
    c.require(snap.offers)
    audit = {
        "day": str(snap.day),
        "embedded_days": sorted(map(str, dates)),
        "rows": n,
        "latest_rows": len(snap.offers) + sum(snap.counts.values()),
        "exclusions_or_repeats": snap.counts,
        "blocked_keys": len(snap.blocked),
        "valid_keys": len(snap.offers.keys() - snap.blocked),
    }
    return dates, audit


def compare(k, old, new):
    if k in new.blocked:
        return "ambiguous"
    current = new.offers.get(k)
    if not current:
        return "unobserved"
    if current == old:
        return "identical"
    if current.start == old.start:
        return "same_start_other_change"
    direction = "earlier" if current.start < old.start else "later"
    if (current.terms, current.end) == (old.terms, old.end):
        return direction + "_only"
    return direction + "_other_change"


def score(snapshots):
    """A distinct branch, promotion ID and scheduled day is one candidate."""
    c.require([s.day for s in snapshots] == sorted({s.day for s in snapshots}))
    branches = defaultdict(dict)
    first = {}
    for snap in snapshots:
        for k, offer in snap.offers.items():
            if k not in snap.blocked:
                branches[k[:2]][snap.day] = snap
                first.setdefault((k, offer.start), snap)
    counts = Counter(eligible=0, ahead=0, same_day=0, late=0)
    campaigns = set()
    planned = set()
    leads, starts, late = Counter(), Counter(), Counter()
    later, last_notice, active = Counter(), Counter(), Counter()
    checked_after_days = Counter()
    lagged = {str(n): Counter(ahead=0, identical=0) for n in LAGS}
    for (k, day), snap in first.items():
        panel = branches[k[:2]]
        if day <= min(panel):
            counts["left_censored"] += 1
            continue
        if day > max(panel):
            counts["right_censored"] += 1
            continue
        counts["eligible"] += 1
        campaign = k[0], k[2], day
        campaigns.add(campaign)
        original = snap.offers[k]
        lead = (day - snap.day).days
        after = panel[min(d for d in panel if d >= day)]
        seen = after.offers.get(k)
        # Reverse denominator. Which starts actually listed during their
        # window in the first available snapshot could have been anticipated?
        if (
            k not in after.blocked
            and seen
            and seen.start == day < seen.end
            and after.day < seen.end
        ):
            active["listed"] += 1
            active["announced"] += int(lead > 0)
            active["identical"] += int(lead > 0 and seen == original)
        yesterday = day - DAY in panel
        if yesterday:
            counts["prior_day_sampled"] += 1
            counts["prior_day_sampled_ahead"] += int(lead > 0)
            today = panel.get(day)
            if (
                today
                and k not in today.blocked
                and k in today.offers
                and today.offers[k].start == day
            ):
                counts["listed_on_start_with_prior_sample"] += 1
                counts["listed_on_start_with_prior_knowledge"] += int(lead > 0)
        if lead <= 0:
            counts["same_day" if not lead else "late"] += 1
            counts["first_at_or_after_end"] += int(snap.day >= original.end)
            counts["fallback_update_predates_start"] += int(
                snap.updated.get(k, date.max) < day
            )
            if lead < 0:
                late[str(-lead)] += 1
            continue
        counts["ahead"] += 1
        planned.add(campaign)
        leads[str(lead)] += 1
        starts[str(day)] += 1
        counts["ahead_midnight_field"] += int(k in snap.midnight)
        counts["ahead_item_prices"] += int(k in snap.priced)
        checked_after_days[str((after.day - day).days)] += 1
        counts["checked_on_start"] += int(after.day == day)
        prior = panel[max(d for d in panel if d < day)]
        last_notice[
            "no_second_sample" if prior.day == snap.day else compare(k, original, prior)
        ] += 1
        result = (
            "outside_window"
            if after.day >= original.end
            else compare(k, original, after)
        )
        later[result] += 1
        if (
            result == "same_start_other_change"
            and seen.end == original.end
            and snap.normalized.get(k, original.terms)
            == after.normalized.get(k, seen.terms)
        ):
            counts["only_empty_top_rate"] += 1
        counts["identical_with_item_prices"] += int(
            result == "identical" and k in snap.priced
        )
        for n in LAGS:
            if n < lead:
                lagged[str(n)]["ahead"] += 1
                lagged[str(n)]["identical"] += int(result == "identical")
    return {
        "branches": len(branches),
        "campaign_starts": len(campaigns),
        "campaign_starts_ahead_any_branch": len(planned),
        "distinct_keys_and_starts": len(first),
        "counts": counts,
        "lead_days": leads,
        "late_days": late,
        "ahead_by_start": starts,
        "last_before_vs_first": last_notice,
        "first_at_or_after_vs_first": later,
        "checked_after_days": checked_after_days,
        "listed_at_first_in_window": active,
        "assumed_delay_days": lagged,
    }


def build(bareket, others):
    sellers = defaultdict(list)
    for name in sorted(SHA):
        seller = name.split("-")[0] if "-" in name else "bareket"
        sellers[seller].append((others if "-" in name else bareket) / name)
    report = {}
    for seller, paths in sellers.items():
        samples = {}
        snapshots, dates = [], {}
        for path in paths:
            daily, samples[path.name] = read(path)
            snapshots.append(daily[max(daily)])
            for day, snap in daily.items():
                if day in dates:
                    earlier = dates[day]
                    c.require(
                        earlier.offers == snap.offers
                        and earlier.blocked == snap.blocked
                    )
                else:
                    dates[day] = snap
        report[seller] = {
            "samples": samples,
            **score(snapshots),
            "all_embedded_dates": score([dates[d] for d in sorted(dates)]),
        }
    return {"source": c.SOURCE, "sha256": SHA, "sellers": report}


def validate_score(row):
    n = Counter(row["counts"])
    ahead, total = n["ahead"], n["eligible"]
    c.require(all(value >= 0 for value in n.values()))
    c.require(
        n["left_censored"] + n["right_censored"] + total
        == row["distinct_keys_and_starts"]
    )
    c.require(ahead + n["same_day"] + n["late"] == total)
    c.require(n["prior_day_sampled_ahead"] <= min(n["prior_day_sampled"], ahead))
    c.require(
        n["listed_on_start_with_prior_knowledge"]
        <= n["listed_on_start_with_prior_sample"]
        <= n["prior_day_sampled"]
        <= total
    )
    c.require(
        row["campaign_starts_ahead_any_branch"]
        <= min(ahead, row["campaign_starts"])
        <= total
    )
    c.require(n["first_at_or_after_end"] <= n["late"])
    c.require(n["fallback_update_predates_start"] <= total - ahead)
    for name in (
        "lead_days",
        "ahead_by_start",
        "checked_after_days",
        "last_before_vs_first",
        "first_at_or_after_vs_first",
        "late_days",
    ):
        dist = row[name]
        c.require(all(count >= 0 for count in dist.values()))
        c.require(sum(dist.values()) == (n["late"] if name == "late_days" else ahead))
    c.require(row["checked_after_days"].get("0", 0) == n["checked_on_start"])
    later = Counter(row["first_at_or_after_vs_first"])
    c.require(n["only_empty_top_rate"] <= later["same_start_other_change"])
    c.require(
        n["identical_with_item_prices"]
        <= min(n["ahead_item_prices"], later["identical"])
    )
    c.require(max(n["ahead_item_prices"], n["ahead_midnight_field"]) <= ahead)
    active = Counter(row["listed_at_first_in_window"])
    # A changed end may have shortened or extended the listed window.
    c.require(
        active["announced"]
        <= later["identical"]
        + later["same_start_other_change"]
        + later["outside_window"]
    )
    c.require(
        active["identical"]
        == later["identical"]
        <= active["announced"]
        <= active["listed"]
        <= total
    )
    identical = later["identical"]
    for delay in LAGS:
        lag = row["assumed_delay_days"][str(delay)]
        c.require(
            lag["ahead"]
            == sum(v for d, v in row["lead_days"].items() if int(d) > delay)
        )
        c.require(0 <= lag["identical"] <= min(lag["ahead"], identical))
        identical = lag["identical"]
    c.require(row["assumed_delay_days"]["0"]["identical"] == later["identical"])


def validate(report):
    c.require(report["sha256"] == SHA and report["source"] == c.SOURCE)
    names = set()
    for seller, row in report["sellers"].items():
        for name, entry in row["samples"].items():
            c.require(
                name not in names
                and (
                    name.startswith(seller + "-")
                    if seller != "bareket"
                    else "-" not in name
                )
            )
            names.add(name)
            c.require(max(entry["embedded_days"]) == entry["day"])
            c.require(0 < entry["valid_keys"] <= entry["latest_rows"] <= entry["rows"])
        validate_score(row)
        validate_score(row["all_embedded_dates"])
    c.require(names == SHA.keys())


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--rebuild", nargs=2, type=Path, metavar=("BAREKET", "OTHER_SELLERS")
    )
    args = cli.parse_args()
    report = build(*args.rebuild) if args.rebuild else json.loads(OUT.read_bytes())
    validate(report)
    if args.rebuild:
        OUT.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf8"
        )
    for seller, row in report["sellers"].items():
        n = row["counts"]
        print(
            seller,
            n["ahead"],
            "/",
            n["eligible"],
            dict(row["first_at_or_after_vs_first"]),
        )


if __name__ == "__main__":
    main()
