"""Offline selection for a single approved store, product and time interval. No network."""

import json
import re

MODES = ("item", "both", "priced", "reserve")


def require(value):
    if not value:
        raise ValueError("Invalid local watch or unsupported public change")


def number(value, minimum=0, maximum=4102444800):
    require(type(value) is int and minimum <= value <= maximum)
    return value


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def extract(frame):
    """Accept one complete lab frame, with one id and one data line, or an idle comment."""
    require(type(frame) is str and 0 < len(frame) <= 512 and frame.isascii())
    if frame == ": idle\n\n":
        return None
    m = re.fullmatch(r"id: ([1-9][0-9]{0,9})\ndata: (\{[ -~]+\})\n\n", frame)
    require(m)
    row = json.loads(m[2], object_pairs_hook=unique)
    require(isinstance(row, dict) and set(row) in ({"sku", "at"}, {"sku", "at", "krw"}))
    require(type(row["sku"]) is str and re.fullmatch("[A-Z0-9_-]{1,32}", row["sku"]))
    number(row["at"], 1)
    if "krw" in row:
        number(row["krw"], 1, 999999999)
    return number(int(m[1]), 1, 9999999999), row


class Watch:
    """One in-memory grant. A signal only spends an attempt on a current checkout."""

    def __init__(self, mode, sku, begin, end, threshold, reserve):
        require(
            mode in (*MODES, "scheduled")
            and type(sku) is str
            and re.fullmatch("[A-Z0-9_-]{1,32}", sku)
        )
        self.mode = mode
        self.sku = sku
        self.begin = number(begin, 1)
        self.end = number(end, begin + 1)
        self.reserve = number(reserve, begin, end - 1)
        self.threshold = number(threshold, 1, 999999999)
        self.left = 2
        self.cursor = 0
        self.checked = False
        self.last = begin - 1
        self.closed = False

    def stop(self):
        self.closed = True

    def consider(self, now, frame):
        """Call once per local second, after the owner checks permission, including quiet ticks."""
        number(now, self.last + 1)
        if self.closed or now >= self.end or not self.left:
            self.stop()
            return "stop"
        signal = extract(frame)
        reason = "idle"
        chosen = False
        if signal:
            seq, data = signal
            require(
                ("krw" in data) == (self.mode in ("priced", "reserve", "scheduled"))
            )
            if data["sku"] != self.sku:
                reason = "elsewhere"
            elif seq <= self.cursor:
                reason = "duplicate"
            elif not self.begin <= data["at"] <= now or now - data["at"] > 1:
                reason = "expired"
            else:
                self.cursor = seq
                if data.get("krw", 1) > self.threshold:
                    reason = "above"
                else:
                    chosen = True
                    reason = "signal"
        if self.mode in ("reserve", "scheduled"):
            if now >= self.reserve and not self.checked:
                self.checked = True
                if not chosen:
                    reason = "regular"
                    chosen = True
            elif (
                self.mode == "reserve"
                and chosen
                and not self.checked
                and self.left == 1
            ):
                reason = "held"
                chosen = False
        self.last = now
        self.left -= int(chosen)
        if not self.left:
            self.stop()
        return reason


def rehearse(case):
    """Single watch. Synthetic quotes are supplied separately as an offline test fixture."""
    require(
        type(case) is dict
        and set(case)
        == {"sku", "begin", "threshold", "changes", "totals", "regular_second"}
    )
    totals = case["totals"]
    require(type(totals) is list and 2 <= len(totals) <= 60)
    for value in totals:
        number(value, 1, 999999999)
    begin = number(case["begin"], 1)
    sku = case["sku"]
    require(type(case["changes"]) is list and len(case["changes"]) <= len(totals))
    records = {}
    for row in case["changes"]:
        require(type(row) is dict and set(row) == {"kind", "second", "wire"})
        i = number(row["second"], 0, len(totals) - 1)
        require(i not in records and row["kind"] in ("item", "shipping"))
        event = extract(row["wire"])
        require(event and "krw" in event[1])
        records[i] = (row["kind"], event)
    regular = begin + number(case["regular_second"], 1, len(totals) - 1)
    report = {}
    for key in MODES:
        watch = Watch(key, sku, begin, begin + len(totals), case["threshold"], regular)
        checks = []
        for i in range(len(totals)):
            frame = ": idle\n\n"
            if i in records:
                kind, (seq, row) = records[i]
                if key != "item" or kind == "item":
                    data = dict(row)
                    if key in ("item", "both"):
                        del data["krw"]
                    frame = (
                        "id: "
                        + str(seq)
                        + "\ndata: "
                        + json.dumps(data, separators=(",", ":"))
                        + "\n\n"
                    )
            reason = watch.consider(begin + i, frame)
            if reason in ("regular", "signal"):
                checks.append([i, reason, totals[i]])
                if totals[i] <= 100000:
                    watch.stop()
            if watch.closed:
                break
        report[key] = {
            "checkouts": checks,
            "including_open": 1 + len(checks),
            "eligible_quote": bool(checks and checks[-1][-1] <= 100000),
        }
    return report


def main():
    import argparse
    from pathlib import Path

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("example", type=Path)
    args = cli.parse_args()
    try:
        with args.example.open("rb") as f:
            data = f.read(16385)
        require(len(data) <= 16384)
        result = rehearse(json.loads(data.decode("utf-8"), object_pairs_hook=unique))
    except (ValueError, RecursionError, OSError):
        cli.error("Unsupported offline fixture")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
