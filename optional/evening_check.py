"""Offline consistency checks for the Evening captures. No signatures or keys are archived."""

import argparse
import json
from collections import Counter

from tools.sale_times import require

from . import agenda_check as prior
from . import evening_live as lab

verify_screen = prior.verify_screen
NONSALES = {"cancel", "cap", "replace"}
EARLY = {"first", "adapt", "rescue"}
HTML = {"html", "early"}


def same(actual, expected):
    """Use typed wire equality so True cannot stand in for 1."""
    require(
        json.dumps(actual, sort_keys=True, allow_nan=False)
        == json.dumps(expected, sort_keys=True, allow_nan=False)
    )


def interval(entry, left, right):
    require(set(entry) == {"before", "completed", "result"})
    require(type(entry["before"]) is type(entry["completed"]) is int)
    require(left <= entry["before"] < entry["completed"] <= right)
    return entry["result"]


def calibration(data, size):
    require(len(data["calibration"]) == size)
    for table in data["calibration"]:
        require(set(table) == {"wrong", "exact", "blank"})
        require(len(set(table.values())) == 3)
        require(
            all(bytes.fromhex(v).hex() == v and len(v) == 64 for v in table.values())
        )


def packet(row, field, sale, previous, read, begin):
    event = row[field]
    require(
        set(event)
        == {"before", "drained", "received", "completed", "status", "bytes", "verified"}
    )
    expected = {
        "product": 11,
        "sku": "LEAD-B",
        **sale,
        "previous": previous,
        "read": read,
    }
    same(event["verified"], expected)
    require(
        event["bytes"] == len(lab.c.compact({"action": lab.e.ACTION, "arg": expected}))
    )
    require(
        event["status"] == 204
        and begin
        <= event["before"]
        < event["drained"]
        <= event["received"]
        <= event["completed"]
        < (read + 1) * 1000
    )


def examine(case, row, *, spec=None):
    """Check seller and independent carts, returning the final instance/start/end in seconds."""
    if spec is None:
        spec = (24, 17, False) if case == "late" else lab.CASES[case]
    initial, final, _ = spec
    epoch = row["epoch"]
    require(type(epoch) is int and epoch % 1000 == 0)
    base = epoch // 1000
    edit = 10 if case == "late" else 5

    def at(sec):
        return epoch + 1000 * sec

    def saved(key, start, end, before, after):
        obj = interval(row[key], before, after)
        require(lab.e.k.UUID.fullmatch(obj["instance"]))
        same(
            obj, {"instance": obj["instance"], "start": base + start, "end": base + end}
        )
        return obj

    same(interval(row["initial"], at(-5), epoch), prior.HIGH)
    first = saved("first", 2, initial, at(2), at(3) - 1)
    packet(row, "notice", first, 0, base + 2, row["first"]["completed"])
    same(interval(row["active"], row["notice"]["completed"], at(edit)), prior.LOW)
    require(("clear" in row) == (case in ("replace", "cancel")))
    changed = final is not None and (initial != final or case == "replace")
    require(("edit" in row) == changed and ("change" in row) == changed)
    ready = at(edit)
    if "clear" in row:
        same(
            interval(row["clear"], ready, at(edit + 1) - 1),
            dict.fromkeys(("instance", "start", "end")),
        )
        ready = row["clear"]["completed"]
    sale = first if final else None
    if changed:
        replace = case == "replace"
        sale = saved("edit", edit if replace else 2, final, ready, at(edit + 1) - 1)
        require((sale["instance"] != first["instance"]) == replace)
        packet(
            row,
            "change",
            sale,
            0 if replace else base + initial,
            base + edit,
            row["edit"]["completed"],
        )
        ready = row["change"]["completed"]
    current = prior.LOW if final else prior.HIGH
    close = at(final or 17)
    same(interval(row["current"], max(ready, at(edit + 1)), at(edit + 2) - 1), current)
    same(
        interval(
            row["last"], max(row["current"]["completed"], close - 2000), close - 1
        ),
        current,
    )
    same(interval(row["after"], close + 1000, row["finish"]), prior.HIGH)
    return sale


def when(p, end, mode):
    chosen = p["prefer"]
    if mode in EARLY:
        chosen = max(p["earliest"], min(chosen, end - p["lead"]))
    return chosen * 1000


def schedule(row, case, lane, mode, p):
    epoch = row["epoch"]
    first = row["first"]["result"]
    same(interval(lane["begin"], epoch, epoch + 999), {"state": "armed", "next": None})
    due = when(p, first["end"], mode)

    def receive(label, source, state):
        expected = {"state": state, "next": due, "hide": [], "alerts": []}
        same(interval(lane[label], row[source]["completed"], due - 1), expected)

    receive("open", "notice", "scheduled")
    require(lane["open"]["completed"] < epoch + 5000)
    forward = lab.CASES[case][2] if case in lab.CASES else False
    require(("adjust" in lane) == (mode in lab.UPDATES and forward))
    if "adjust" in lane:
        updated = row["edit"]["result"]
        if first["instance"] != updated["instance"]:
            state = "unmatched"
        else:
            prev = due
            due = when(p, updated["end"], mode)
            state = "earlier" if due < prev else "later" if due > prev else "same"
            require(lane["adjust"]["completed"] < prev)
        receive("adjust", "change", state)
    return due


def check_markup(lane, due, mode, live, p):
    require(("markup" in lane) == (mode in HTML))
    if mode not in HTML:
        return False, due
    item = lane["markup"]
    require(set(item) == {"page", "traffic"})
    prior.traffic(item["traffic"], due, due + 999, [200])
    expected = prior.LOW if live else prior.HIGH
    same(item["page"], {"unit": expected["unit"], "sale": bool(live), "check_at": None})
    return not live or expected["total"] > p["item"][2], item["traffic"][-1][1]


def decision(r, mode, p, first, live, due, earliest, limit, index, finish):
    """Validate one ordered private cart attempt and compute any next allowed attempt."""
    require(
        set(r)
        == {
            "at",
            "alerts",
            "hide",
            "traffic",
            "values",
            "proof",
            "checked",
            "state",
            "next",
            "spent",
        }
    )
    stamp, done = r["at"], r["checked"]
    require(type(stamp) is type(done) is int)
    require(due <= earliest <= stamp < due + 1000 and stamp < done <= finish)
    require(stamp >= p["earliest"] * 1000 and done < p["until"] * 1000)
    require(
        type(r["spent"]) is int and r["spent"] == index <= limit and r["hide"] == []
    )
    if mode not in EARLY:
        require(stamp >= p["prefer"] * 1000)
    truth = prior.LOW if live else prior.HIGH
    values = [truth[k] for k in ("unit", "shipping", "fee", "total")]
    same(r["values"], values)
    over = values[-1] > p["item"][2]
    prior.traffic(
        r["traffic"], stamp, done, [200, 200, 201] if over else [200, 200, 201, 200]
    )
    require(r["traffic"][0][0] < due + 1000)
    same(r["proof"], None if over else live)
    alert = []
    next_due = None
    if over:
        state = "above"
    else:
        require(live and live["start"] * 1000 <= stamp < done < live["end"] * 1000)
        expires = min(p["until"] * 1000, live["end"] * 1000 - 1000, done + 30000)
        target = when(p, live["end"], mode)
        if (live["instance"], live["start"]) != (first["instance"], first["start"]):
            state = "replaced"
        elif done + 3400 > expires:
            state = "short"
        elif stamp < target:
            if index < limit and target > done and live["end"] > first["end"]:
                state = "deferred"
                next_due = target
            else:
                state = "premature"
        else:
            state = "checked"
            alert = [
                {
                    "number": 1,
                    "total": 100000,
                    "sku": "LEAD-B",
                    "checked": done,
                    "expires": expires,
                    "hide_by": min(expires - 150, done + 9000),
                }
            ]
    same(r["alerts"], alert)
    require(r["state"] == state and r["next"] == next_due)
    return next_due


def score(row, case, m, live, *, policy=None, mode=None, due=None):
    """Validate a lane. A supplemental study verifies its own refresh before passing due in ms."""
    mode = m if mode is None else mode
    require(mode in lab.MODES)
    epoch = row["epoch"]
    lane = row["lanes"][m]
    p = lab.grant(epoch, case, mode) if policy is None else policy
    opening = schedule(row, case, lane, mode, p)
    if due is None:
        require("refresh" not in lane)
        due = opening
    else:
        require(
            "refresh" in lane
            and type(due) is int
            and p["earliest"] * 1000 <= due <= p["prefer"] * 1000
        )
        refresh = interval(
            lane["refresh"], lane["open"]["completed"], min(opening, due)
        )
        require(refresh["next"] == due)
    skip, earliest = check_markup(lane, due, mode, live, p)
    checks = lane["checks"]
    limit = 2 if mode == "rescue" else 1
    require(
        isinstance(checks, list) and (not checks if skip else 1 <= len(checks) <= limit)
    )
    if skip:
        due = None
    first = row["first"]["result"]
    for i, r in enumerate(checks, 1):
        require(due is not None and r["at"] >= row["current"]["completed"])
        due = decision(r, mode, p, first, live, due, earliest, limit, i, row["finish"])
        if due is not None:
            earliest = max(due, r["checked"])
    require(due is None)
    last = checks[-1] if checks else {"alerts": []}
    evidence = (live["start"] * 1000, live["end"] * 1000, 97500) if live else None
    duration, gap, left = verify_screen(lane, row, evidence, last)
    eligible = case not in NONSALES
    target = (
        max(p["earliest"], min(epoch // 1000 + 14, live["end"] - p["lead"])) * 1000
        if eligible
        else None
    )
    visible = duration > 0
    require(not visible or eligible)
    if visible:
        require(lane["closed"] <= row["finish"])
        require(lane["sent"] + 3000 <= last["alerts"][0]["hide_by"])
    stamp = last.get("at")
    return {
        "visible": duration,
        "gap": gap,
        "shown_at": live["end"] * 1000 - epoch - left if visible else None,
        "before_preferred": visible and stamp < epoch + 14000,
        "left": left,
        "timely": visible and target <= stamp < target + 1000,
        "early": visible and stamp < target,
        "late": visible and stamp >= target + 1000,
        "target": target - epoch if eligible else None,
        "permitted_target": (when(p, live["end"], mode) - epoch if eligible else None),
        "public": int("markup" in lane),
        "private": sum(len(r["traffic"]) for r in checks),
        "carts": len(checks),
        "times": [r["at"] - epoch for r in checks],
        "state": last.get("state", "filtered"),
        "adjust": lane.get("adjust", {}).get("result", {}).get("state"),
    }


def verify(data):
    require(set(data) == {"kit", "cases", "calibration"})
    require(data["kit"] == lab.t.b.base.digest(lab.kit.core()))
    calibration(data, len(lab.MODES))
    require(tuple(data["cases"]) == tuple(lab.CASES))
    finish = 0
    out = {}
    instances = set()
    for i, (case, row) in enumerate(data["cases"].items()):
        allowed = {
            "epoch",
            "initial",
            "lanes",
            "first",
            "notice",
            "active",
            "current",
            "last",
            "after",
            "finish",
            "edit",
            "change",
            "clear",
        }
        require(set(row) <= allowed)
        for lane in row["lanes"].values():
            require(
                set(lane)
                <= {
                    "checks",
                    "begin",
                    "open",
                    "adjust",
                    "markup",
                    "sent",
                    "closed",
                    "frames",
                }
            )
        require(row["initial"]["before"] > finish)
        finish = row["finish"]
        pos = i % len(lab.MODES)
        require(tuple(row["lanes"]) == lab.MODES[pos:] + lab.MODES[:pos])
        live = examine(case, row)
        ids = {row["first"]["result"]["instance"]}
        if live:
            ids.add(live["instance"])
        require(not instances.intersection(ids))
        instances.update(ids)
        out[case] = {
            "eligible": case not in NONSALES,
            "opening": row["notice"]["bytes"],
            "change": row.get("change", {}).get("bytes", 0),
            "methods": {m: score(row, case, m, live) for m in lab.MODES},
        }
    return out


def summarize(report):
    modes = next(iter(report.values()))["methods"]
    result = {}
    for m in modes:
        rows = [case["methods"][m] for case in report.values()]
        counts = Counter(
            {
                k: sum(r[k] for r in rows)
                for k in ("timely", "early", "late", "public", "private", "carts")
            }
        )
        counts["displays"] = sum(r["visible"] > 0 for r in rows)
        counts["max_gap"] = max(r["gap"] for r in rows)
        counts["revisions"] = sum(r.get("adjust") is not None for r in rows)
        counts["eligible"] = sum(c["eligible"] for c in report.values())
        counts["openings"] = len(rows)
        counts["open_bytes"] = sum(c.get("opening", 0) for c in report.values())
        counts["adjust_bytes"] = sum(
            c.get("change", 0)
            for c in report.values()
            if c["methods"][m].get("adjust") is not None
        )
        require(
            counts["displays"] == counts["timely"] + counts["early"] + counts["late"]
        )
        result[m] = dict(counts)
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--accept", action="store_true")
    accept = cli.parse_args().accept
    raw = (lab.RAW if accept else lab.REPORT).read_bytes()
    data = json.loads(raw)
    require(raw == lab.c.compact(data) + b"\n")
    report = verify(data)
    print(json.dumps(summarize(report), indent=2))
    if accept:
        require(lab.REPORT.resolve() == lab.REPORT and lab.REPORT != lab.RAW)
        lab.REPORT.write_bytes(raw)


if __name__ == "__main__":
    main()
