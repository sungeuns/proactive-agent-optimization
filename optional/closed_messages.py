"""Measure recorded first opens on REES46's public messaging demo only."""

import argparse
import csv
import gzip
import hashlib
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

URL = "https://data.rees46.com/datasets/direct-messaging/messages-demo.csv.gz"
SHA = "b572f1f318c60203b715f0886bd07c251de6217cb69eeb4e653fa1ef8ebd1762"
RESULT = Path(__file__).resolve().parents[1] / "results/closed-messages.json"
CHANNELS = ("web_push", "mobile_push")
HEAD = (
    "channel",
    "message_type",
    "sent_at",
    "is_opened",
    "opened_first_time_at",
    "is_clicked",
    "clicked_first_time_at",
    "is_hard_bounced",
    "is_soft_bounced",
    "is_blocked",
)


class Stream:
    def __init__(self, src):
        self.src = src
        self.sha = hashlib.sha256()
        self.size = 0

    def read(self, n=-1):
        block = self.src.read(n)
        self.size += len(block)
        if self.size > 600000000:
            raise ValueError("Demo exceeds size limit")
        self.sha.update(block)
        return block


def project(raw, counts):
    """Select only push timing fields. Discard every source row afterwards."""
    with gzip.open(raw, "rt", encoding="utf-8", newline="") as f:
        rows = csv.reader(f, strict=True)
        header = next(rows)
        keep = [header.index(name) for name in HEAD]
        if len(set(header)) != len(header):
            raise ValueError("Repeated column")
        for row in rows:
            if len(row) != len(header):
                raise ValueError("Invalid width")
            channel = row[keep[0]]
            if channel not in (*CHANNELS, "email", "sms"):
                channel = "other"
            counts[channel] += 1
            if channel in CHANNELS:
                yield [row[i] for i in keep]


def lag(sent, stamp):
    if not stamp:
        return None
    return (datetime.fromisoformat(stamp) - sent).total_seconds()


def observe(c, opened, clicked, first, action):
    """One sent row, irrespective of whether tracking worked."""
    c["sent"] += 1
    if not opened and not clicked and first is None and action is None:
        c["no_record"] += 1
        return
    for label, flag, seconds in (("open", opened, first), ("click", clicked, action)):
        if flag != (seconds is not None):
            c[label + "_conflict"] += 1
        if seconds is not None and seconds < 0:
            c[label + "_before"] += 1
        if flag and seconds is not None and seconds >= 0:
            if seconds < 120:
                c[label + "_2m"] += 1
            if seconds < 900:
                c[label + "_15m"] += 1
            if seconds < 3600:
                c[label + "_1h"] += 1
            if seconds < 86400:
                c[label + "_24h"] += 1
            else:
                c[label + "_later"] += 1
            if seconds == 0:
                c[label + "_same_second"] += 1
    if clicked and action is not None and action >= 0:
        if not opened or first is None or first < 0:
            c["click_without_open"] += 1
        elif first == action:
            c["same_open_click"] += 1
        elif first > action:
            c["click_before_open"] += 1
        if opened and first is not None and 0 <= first < 86400 and action < 86400:
            c["both_24h"] += 1
            if first == action:
                c["both_same_second"] += 1
            c[
                ("early" if first < 900 else "late")
                + "_open_"
                + ("early" if action < 900 else "late")
                + "_click"
            ] += 1


def summary(counts):
    values = {
        name: counts[name]
        for name in (
            "sent",
            "no_record",
            "click_without_open",
            "same_open_click",
            "click_before_open",
            "both_24h",
            "both_same_second",
            "early_open_early_click",
            "early_open_late_click",
            "late_open_early_click",
            "late_open_late_click",
        )
    }
    for label in ("open", "click"):
        for field in (
            "conflict",
            "before",
            "same_second",
            "2m",
            "15m",
            "1h",
            "24h",
            "later",
        ):
            key = label + "_" + field
            values[key] = counts[key]
        values[label + "_15m_to_24h"] = counts[label + "_24h"] - counts[label + "_15m"]
    return values


def aggregate(rows):
    days = defaultdict(Counter)
    missing = Counter()
    for ch, kind, sent, opened, first, clicked, action, hard, soft, blocked in rows:
        if ch not in CHANNELS or kind not in ("bulk", "trigger", "transactional"):
            raise ValueError("Unexpected channel or type")
        if not {opened, clicked, hard, soft, blocked} <= {"t", "f"}:
            raise ValueError("Unexpected status")
        if not sent:
            missing[ch] += 1
            continue
        at = datetime.fromisoformat(sent)
        bad = "t" in (hard, soft, blocked)
        observe(
            days[ch, at.date(), kind, bad],
            opened == "t",
            clicked == "t",
            lag(at, first),
            lag(at, action),
        )
    spans = {}
    for ch in CHANNELS:
        dates = {d for name, d, _, _ in days if ch == name}
        if dates:
            spans[ch] = {
                "first": min(dates).isoformat(),
                "last": max(dates).isoformat(),
                "days": len(dates),
            }
    if not spans:
        raise ValueError("No push data")
    lo = max(
        datetime.fromisoformat(s["first"]).date() for s in spans.values()
    ) + timedelta(days=1)
    hi = min(datetime.fromisoformat(s["last"]).date() for s in spans.values())
    outputs = {}
    common = set.intersection(
        *[{d for name, d, _, _ in days if name == ch} for ch in spans]
    )
    for ch in spans:
        by_type = defaultdict(Counter)
        stats = defaultdict(Counter)
        day_totals = defaultdict(Counter)
        for (name, d, kind, bad), counts in days.items():
            if name != ch:
                continue
            stats["all"].update(counts)
            if lo <= d and (hi - d).days >= 2:
                stats["main"].update(counts)
                day_totals[d].update(counts)
                if d in common:
                    stats["same_dates"].update(counts)
                by_type[kind].update(counts)
                if not bad:
                    stats["no_failure_flag"].update(counts)
                if (hi - d).days >= 8:
                    stats["seven_days"].update(counts)
        exclusions = {}
        for label in ("open", "click"):
            pairs = [
                [
                    stats["main"][label + "_15m"] - entry[label + "_15m"],
                    stats["main"][label + "_24h"] - entry[label + "_24h"],
                ]
                for entry in day_totals.values()
                if stats["main"][label + "_24h"] > entry[label + "_24h"]
            ]
            pairs.sort(key=lambda pair: pair[0] / pair[1])
            exclusions[label] = {
                "valid": len(pairs),
                "low": pairs[0] if pairs else None,
                "high": pairs[-1] if pairs else None,
            }
        outputs[ch] = dict(
            missing_sent=missing[ch],
            included_days=len(day_totals),
            common_days=len(day_totals.keys() & common),
            omit_one_day=exclusions,
            by_type={k: summary(v) for k, v in by_type.items()},
            **{
                s: summary(stats[s])
                for s in ("all", "main", "no_failure_flag", "seven_days", "same_dates")
            },
        )
    return {
        "span": spans,
        "start": str(lo),
        "end_exclusive": str(hi - timedelta(days=1)),
        "cutoff": str(hi),
        "channels": outputs,
    }


def check(report):
    meta = report["archive"]
    if meta["sha256"] != SHA or meta["bytes"] != 347600742 or meta["source"] != URL:
        raise ValueError("Unexpected public demo")
    if sum(meta["counts"].values()) != 10000000:
        raise ValueError("Incomplete sample")
    for ch in CHANNELS:
        data = report["channels"][ch]
        if data["all"]["sent"] + data["missing_sent"] != meta["counts"][ch]:
            raise ValueError("Incomplete push projection")
        combined = Counter()
        for block in data["by_type"].values():
            combined.update(block)
        if dict(combined) != data["main"]:
            raise ValueError("Inconsistent message types")
        for key in ("all", "main", "same_dates", "no_failure_flag", "seven_days"):
            block = data[key]
            if (
                not 0
                <= block["both_same_second"]
                <= block["both_24h"]
                <= min(block["open_24h"], block["click_24h"])
            ):
                raise ValueError("Invalid event pairing")
            if (
                sum(
                    block[f"{a}_open_{b}_click"]
                    for a in ("early", "late")
                    for b in ("early", "late")
                )
                != block["both_24h"]
            ):
                raise ValueError("Missing crossing")
            for event in ("open", "click"):
                window = [
                    block[event + "_" + field] for field in ("2m", "15m", "1h", "24h")
                ]
                if (
                    window != sorted(window)
                    or window[-1] > block["sent"]
                    or window[3] - window[1] != block[event + "_15m_to_24h"]
                ):
                    raise ValueError("Inconsistent cumulative counts")


def calculate(stream):
    raw = Stream(stream)
    counts = Counter()
    report = aggregate(project(raw, counts))
    report["archive"] = {
        "source": URL,
        "bytes": raw.size,
        "sha256": raw.sha.hexdigest(),
        "counts": counts,
    }
    check(report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--stdin", action="store_true", help="verify using gzipped public demo on stdin"
    )
    args = parser.parse_args()
    saved = json.loads(RESULT.read_text(encoding="utf-8"))
    check(saved)
    if args.stdin and calculate(sys.stdin.buffer) != saved:
        raise ValueError("Recomputed result differs")
    print("Aggregate checks passed" if not args.stdin else "Public demo reproduced")


if __name__ == "__main__":
    main()
