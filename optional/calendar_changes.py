"""Measure a narrow, synthetic calendar feed with libical. Never install a calendar."""

import argparse
import ctypes as ct
import hashlib
import itertools
import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1] / "results/calendar-changes.json"
CLOCK = "%Y%m%dT%H%M%SZ"
UID = "jan-queen-sale@shop.example.invalid"
OTHER = "jan-single-sale@shop.example.invalid"
KEYS = (
    "UID",
    "DTSTAMP",
    "SEQUENCE",
    "STATUS",
    "DTSTART",
    "DTEND",
    "RRULE",
    "RECURRENCE-ID",
    "TRANSP",
)
FINAL = ("advance", "defer", "cancel")


def event(seq, hour, *, status="CONFIRMED", uid=UID, stamp=None):
    opening = datetime(2032, 1, 8, hour, tzinfo=timezone.utc)
    return {
        "UID": uid,
        "DTSTAMP": stamp or f"2032010{seq + 1}T120000Z",
        "SEQUENCE": str(seq),
        "STATUS": status,
        "DTSTART": opening.strftime(CLOCK),
        "DTEND": (opening + timedelta(minutes=30)).strftime(CLOCK),
        "TRANSP": "TRANSPARENT",
    }


def fixtures():
    initial = event(0, 9)
    update = event(1, 8)
    without = dict(update)
    del without["SEQUENCE"]
    data = {
        "original": [initial],
        "change": [update],
        "advance": [event(2, 6)],
        "defer": [event(2, 12)],
        "cancel": [event(2, 8, status="CANCELLED")],
        "other": [event(5, 15, uid=OTHER)],
        "foreign": [event(4, 15)],
        "tentative": [event(2, 8, status="TENTATIVE")],
        "local": [update | {k: update[k][:-1] for k in ("DTSTART", "DTEND")}],
        "day": [update | {"DTSTART": "20320108", "DTEND": "20320109"}],
        "recurring": [update | {"RRULE": "FREQ=DAILY;COUNT=2"}],
        "instance": [update | {"RECURRENCE-ID": "20320108T090000Z"}],
        "missing": [without],
        "two": [initial, event(0, 10, uid=OTHER)],
        "conflict": [event(1, 12, stamp="20320102T120100Z")],
        "restore": [event(3, 14)],
    }
    for name in FINAL:
        data[name + "_same"] = [data[name][0] | {"DTSTAMP": update["DTSTAMP"]}]
    return data


def render(items):
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//OfferWatch//Calendar lab//EN",
        "REFRESH-INTERVAL;VALUE=DURATION:PT1H",
    ]
    for fields in items:
        lines.append("BEGIN:VEVENT")
        for key, value in fields.items():
            attr = (
                ";VALUE=DATE" if key in ("DTSTART", "DTEND") and len(value) == 8 else ""
            )
            lines.append(f"{key}{attr}:{value}")
        lines.append("SUMMARY:Sale schedule")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return ("\r\n".join(lines) + "\r\n").encode("ascii")


def capture():
    """Read only this module's fixed local byte strings through libical 3's C API."""
    native = ct.CDLL("libical.so.3")
    version = subprocess.check_output(
        ["dpkg-query", "-W", "-f=${Version}", "libical3t64"], text=True, timeout=10
    )
    ptr, num, txt = ct.c_void_p, ct.c_int, ct.c_char_p

    def bind(name, restype, *args):
        f = getattr(native, name)
        f.restype = restype
        f.argtypes = args
        return f

    parse = bind("icalcomponent_new_from_string", ptr, txt)
    release = bind("icalcomponent_free", None, ptr)
    errors = bind("icalcomponent_count_errors", num, ptr)
    comp_type = bind("icalcomponent_string_to_kind", num, txt)(b"VEVENT")
    first = bind("icalcomponent_get_first_component", ptr, ptr, num)
    advance = bind("icalcomponent_get_next_component", ptr, ptr, num)
    prop_kind = bind("icalproperty_string_to_kind", num, txt)
    value = bind("icalproperty_get_value_as_string", txt, ptr)
    field = bind("icalcomponent_get_first_property", ptr, ptr, num)
    count = bind("icalcomponent_count_properties", num, ptr, num)
    sequence = bind("icalcomponent_get_sequence", num, ptr)

    def read(component, key):
        kind = prop_kind(key.encode("ascii"))
        if not kind or count(component, kind) > 1:
            raise ValueError("Unexpected calendar field")
        prop = field(component, kind)
        return value(prop).decode("ascii") if prop else None

    rows = {}
    for name, items in fixtures().items():
        body = render(items)
        calendar = parse(body)
        if not calendar:
            raise ValueError("Missing native calendar")
        try:
            events = []
            current = first(calendar, comp_type)
            while current:
                fields = {k: v for k in KEYS if (v := read(current, k)) is not None}
                events.append({"fields": fields, "get_sequence": sequence(current)})
                current = advance(calendar, comp_type)
            rows[name] = {
                "source": "other" if name == "foreign" else "seller",
                "sha256": hashlib.sha256(body).hexdigest(),
                "events": events,
                "errors": errors(calendar),
                "refresh": read(calendar, "REFRESH-INTERVAL"),
            }
        finally:
            release(calendar)
    return {"libical3t64": version, "rows": rows}


def pick(rows, stream, rule):
    """Own policy for these single-instance UTC fixtures. No client sync is assumed."""
    head = None
    conflict = False
    for name in stream:
        snapshot = rows[name]
        if snapshot["source"] != "seller":
            continue
        for entry in snapshot["events"]:
            e = entry["fields"]
            if e["UID"] != UID:
                continue
            if (
                "RRULE" in e
                or "RECURRENCE-ID" in e
                or "SEQUENCE" not in e
                or e["STATUS"] not in ("CANCELLED", "CONFIRMED")
                or not all(e[k].endswith("Z") for k in ("DTSTART", "DTEND"))
            ):
                return "hold"
            if rule == "arrival" or head is None:
                head = entry
            elif rule == "stamp":
                if e["DTSTAMP"] > head["fields"]["DTSTAMP"]:
                    head = entry
            elif rule == "version":
                if entry["get_sequence"] > head["get_sequence"]:
                    head, conflict = entry, False
                elif entry["get_sequence"] == head["get_sequence"]:
                    conflict |= any(
                        e[k] != head["fields"][k]
                        for k in ("STATUS", "DTSTART", "DTEND")
                    )
            else:
                raise ValueError("Unknown selection rule")
    if head is None or conflict:
        return "hold"
    fields = head["fields"]
    return "cancelled" if fields["STATUS"] == "CANCELLED" else fields["DTSTART"]


def permutations(rows, same):
    summary = {}
    for rule in ("arrival", "stamp", "version"):
        metrics = {
            "n": 0,
            "right": 0,
            "right_start": 0,
            "stale_start": 0,
            "cancelled": 0,
            "revived": 0,
        }
        for action in FINAL:
            name = action + ("_same" if same else "")
            expected = {
                "advance": "20320108T060000Z",
                "defer": "20320108T120000Z",
                "cancel": "cancelled",
            }[action]
            for order in itertools.permutations(("original", "change", name)):
                for tail in ((), *((k,) for k in order)):
                    choice = pick(rows, order + tail, rule)
                    metrics["n"] += 1
                    metrics["right"] += choice == expected
                    if action == "cancel":
                        metrics["cancelled"] += choice == expected
                        metrics["revived"] += choice not in ("hold", "cancelled")
                    else:
                        metrics["right_start"] += choice == expected
                        metrics["stale_start"] += choice != expected and choice not in (
                            "hold",
                            "cancelled",
                        )
        summary[rule] = metrics
    return summary


def phases(period, lead, duration=30):
    """An earlier sale. Synthetic first poll waits 0 through period-1 whole minutes."""
    return {
        "before": sum(t < lead for t in range(period)),
        "during": sum(lead <= t < lead + duration for t in range(period)),
        "miss": sum(t >= lead + duration for t in range(period)),
        "total": period,
    }


def replay(observation):
    rows = observation["rows"]
    originals = fixtures()
    if not observation["libical3t64"] or rows.keys() != originals.keys():
        raise ValueError("Missing snapshots")
    for name, items in originals.items():
        expected = {
            "source": "other" if name == "foreign" else "seller",
            "sha256": hashlib.sha256(render(items)).hexdigest(),
            "events": [
                {"fields": fields, "get_sequence": int(fields.get("SEQUENCE", "0"))}
                for fields in items
            ],
            "errors": 0,
            "refresh": "PT1H",
        }
        if rows[name] != expected:
            raise ValueError(f"Unexpected native observation for {name}")
    extra = {
        "mixed_scope": ["two", "foreign", "other"],
        "absent": ["original", "change", "other"],
        "lost": ["original", "change", "original"],
        "conflicting": ["original", "change", "conflict"],
        "repaired": ["change", "conflict", "advance"],
        "cancel_then_stale": ["change", "cancel", "original", "change"],
        "cancel_then_new": ["change", "cancel", "restore", "cancel"],
        **{
            k: ["original", k]
            for k in ("day", "local", "missing", "tentative", "recurring", "instance")
        },
    }
    return {
        "distinct_stamp": permutations(rows, False),
        "same_second": permutations(rows, True),
        "checks": {
            name: {"stream": stream, "version": pick(rows, stream, "version")}
            for name, stream in extra.items()
        },
        "earlier_by_120min": {
            str(p): {
                str(lead): phases(p, lead) for lead in (5, 15, 60, 180, 360, 720, 1440)
            }
            for p in (60, 180, 360, 1440)
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    flags = parser.add_mutually_exclusive_group(required=True)
    flags.add_argument("--save", action="store_true")
    flags.add_argument("--native-check", action="store_true")
    flags.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.save:
        source = capture()
        data = {"native": source, "results": replay(source)}
        REPORT.write_text(
            json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf8"
        )
    else:
        data = json.loads(REPORT.read_bytes())
        if args.native_check and capture() != data["native"]:
            raise ValueError("Native parser observation changed")
        if replay(data["native"]) != data["results"]:
            raise ValueError("Stale calendar summary")
    print(json.dumps(data["results"]["same_second"]))
