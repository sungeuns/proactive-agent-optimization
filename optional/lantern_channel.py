"""Reconcile native product reads, time cutoffs, decisions, carts and screens."""

import argparse
from datetime import datetime, timezone
from statistics import median
from zoneinfo import ZoneInfo

from tools import lantern_bulletin as b
from tools import lantern_channel as ch
from tools.lantern_bulletin_agent import fragment
from tools.lantern_channel_plain import plain
from tools.lantern_channel_watch import footer

from . import lantern_bulletin as base
from . import lantern_channel_resume as resumed
from . import lantern_channel_retry as retry
from . import lantern_channel_run as ab
from . import lantern_channel_zone as zone_run
from .lantern_channel_shop import lab, read, require
from .lantern_discovery import ROOT, sha

ZONES = dict(zip(("seoul", "utc", "york"), ab.clock.ZONES, strict=True))
CLOCK = tuple(prefix + zone for prefix in ("", "stable-") for zone in ZONES)
RESUME = ("resume-a", "resume-b")
PINS = {
    "seoul": "3ea4e6f7739752435eaf2f29a6708c53e61f63f9d3fff5cf29ffdd4c9873f825",
    "utc": "3263fc1bea9d7bd56f1af4ed6f02df4d1346aa3384a41b5b9613a11d99fcca08",
    "york": "1b086fa225d52e88cd201a5eac7095ebefa270c66aa5acf9e5d33f70a449a2b5",
    "stable-seoul": "36ec6a0b72f0450ce7787cab5d9ec5548d67c793d66a6248890c54e1da3f9cba",
    "stable-utc": "1c64e26e772a1423b27ae0ccdf8bf3703eca4ec030cbb63f9ab6737725e98710",
    "stable-york": "f58df54dfb0fa5a4cfc8c270295a09b7072898de9973fe79f6b641ca383dbfea",
    "open-a": "fa8f69cf3584907814169630041cc2079e9e505ed0fef9b350c1c1c310a50d10",
    "open-b": "3f963d4b9876f094111ac83be74a4f4376376a3024fd6f8517bc781047a173de",
    "short-a": "48a35c2bffe98ca5f9b03ed7367a43353d1bfffa836dc074f8a0054b6c5718f6",
    "short-b": "84b08f6780c136fd79add0dc8a39c49c79f5b72406033c69fb2223d67c0f2dea",
    "resume-a": "1ed49c8d6bf21a6a243eef5199780d2a623d05a7563bb002c6510c0ae035fc27",
    "resume-b": "cf010ae7529ff62c6deafba0fd9e4225715085a53eaf7c8e840cc9841ddda8c5",
    "retry-a": "23f0d1631f835ca6ff90b486c8c7668a6c6ee5e412b56fa560d5696ddda412e5",
    "retry-b": "f0d399a20643a1880f30781d9d2b4417acbc330058a93c89e916d3637cd1ef9f",
}


def load(key):
    file = ROOT / f"results/measured/lantern-channel-{key}.json"
    require(key in PINS and sha(file) == PINS[key], "Unrecognized measurement")
    data = read(file)
    require(lab.h.lab.canonical(data) == file.read_bytes(), "Noncanonical evidence")
    return data


def public(seller, case, zone):
    code = seller["code"]
    kst = datetime.fromtimestamp(seller["end"], b.KST).strftime("%Y-%m-%d %H:%M:%S KST")
    require(
        seller["body"] == base.render(case, code, seller["other"], kst)
        and seller["stored"] == seller["body"]["marker"],
        "Unexpected seller copy",
    )
    instant = datetime.fromisoformat(seller["utc"]).replace(tzinfo=timezone.utc)
    second = int(instant.timestamp())
    require(
        instant.astimezone(ZoneInfo(zone)).strftime("%Y-%m-%d %H:%M:%S")
        == seller["local"]
        and seller["issued"] // 1000
        <= second
        <= seller["saved"] // 1000
        < seller["end"],
        "Timestamp mismatch",
    )
    return second


def request(v):
    require(
        0 < v["start"] <= v["finish"]
        and v["wire"] > 0
        and v["us"] > 0
        and v["cpu"] > 0
        and 0 <= v["n"] <= 100,
        "Invalid public read",
    )


def same(a, b):
    require(
        a["id"] > 0
        and a["type"] == "simple"
        and a["sku"] == lab.SKU
        and a["is_password_protected"] is False
        and a["permalink"].startswith("http://offerwatch.invalid/")
        and b == {**a, "short_description": b["short_description"]},
        "Changed product identity",
    )


def clock(key, doc):
    stable = key.startswith("stable-")
    zone = ZONES[key.split("-")[-1]]
    hashes = ab.clock.sources()
    if stable:
        for path in (
            "optional/lantern_channel_zone.py",
            "research/lantern-channel-zone-plan.ko.md",
        ):
            hashes[path] = sha(path)
    require(
        doc["sources"] == hashes
        and doc["versions"]["timezone"] == zone
        and doc["requests"] == 45,
        "Changed clock setup",
    )
    ids = doc["ids"]
    require(
        len(set(ids)) == 100
        and ids[0] == doc["initial"]["id"]
        and doc["warm"]["n"] == 100,
        "Catalog",
    )
    cases = lab.corpus()
    request(doc["warm"])
    for j, (r, i) in enumerate(zip(doc["rows"], ab.clock.SAMPLE, strict=True)):
        s = r["seller"]
        cut = public(s, cases[i], zone)
        require(cut == r["cut"] and r["case"] == cases[i]["id"], "Wrong boundary")
        logs = r["reads"]
        order = list(ab.clock.routes(ids, cut))
        require(set(logs) == set(order), "Missing read")
        target = logs["list"]["product"]
        same(doc["initial"], target)
        notice = b.parse(fragment(target["short_description"]), lab.SKU)
        require(
            notice.selected == s["code"] and notice.end == s["end"], "Missing target"
        )
        prior = s["saved"]
        for mode in order[::-1] if j % 2 else order:
            v = logs[mode]
            request(v)
            require(
                prior <= v["start"]
                and v["n"] == len(v["ids"])
                and v["ids"] == sorted(set(v["ids"])),
                "Changed count or order",
            )
            require(
                v["product"] == (target if ids[0] in v["ids"] else None),
                "Unmatched public record",
            )
            prior = v["finish"]
        require(
            logs["list"]["ids"] == ids
            and logs["sale"]["ids"] == []
            and logs["namedOverlap"]["ids"] == ids[:1],
            "Unexpected control",
        )
        require(
            logs["local"]["product"] is None and logs["overlap"]["product"] == target,
            "Incorrect strict boundary",
        )
        if stable:
            require(
                logs["overlap"]["ids"] == ids[:1] and not logs["local"]["ids"],
                "Stable site returned unrelated data",
            )
    return {
        k: [
            sum(r["reads"][k]["product"] is not None for r in doc["rows"]),
            median(r["reads"][k]["n"] for r in doc["rows"]),
        ]
        for k in doc["rows"][0]["reads"]
    }


def screen(lane, end):
    require(
        type(lane["different"]) is bool and type(lane["ms"]) is int and lane["ms"] >= 0,
        "Invalid evidence",
    )
    if lane["send"] is not None:
        require(lane["send"] <= end - 600, "Too late")
    else:
        require(not lane["different"] and lane["first"] is None, "Phantom display")
    if lane["first"] is not None:
        require(
            lane["send"] is not None
            and lane["send"] <= lane["first"]
            and lane["first"] + lane["ms"] < end,
            "Expired display",
        )
    else:
        require(lane["ms"] == 0, "Unobserved display")


def lookup(readout, initial, previous):
    request(readout)
    require(
        readout["path"] == ch.path(previous)
        and readout["n"] == readout["total"] == len(readout["rows"]) < 100,
        "Wrong query or incomplete page",
    )
    hits = [v for v in readout["rows"] if v["id"] == initial["id"]]
    require(len(hits) <= 1, "Ambiguous update")
    if hits:
        same(initial, hits[0])
        return hits[0]["short_description"]
    return None


def displays(key, doc):
    require(
        doc["sources"] == ab.sources()
        and doc["group"] == key
        and doc["versions"]["timezone"] == ZONES["seoul"],
        "Display setup",
    )
    total = 2
    for r, (case, kind) in zip(doc["rows"], ab.events(key), strict=True):
        s = r["seller"]
        public(s, case, ZONES["seoul"])
        registration = r["registration"]
        request(registration)
        grant = r["grant"]
        target = {"shipping": 109200, "denied": None}.get(kind, lab.TARGET)
        end = s["end"] * 1000
        base.bill(r["truth"], target, s["saved"], end)
        delay = 4000 if kind == "expired" else 2000 if key.startswith("short") else 1000
        require(
            r["case"] == case["id"]
            and r["kind"] == kind
            and grant["allowed"] is (kind != "revoked")
            and grant["zone"] == ("JP" if kind == "shipping" else "KR"),
            "Treatment assignment",
        )
        require(
            grant["start"]
            <= registration["start"]
            <= registration["finish"]
            <= s["issued"]
            <= s["saved"]
            <= r["truth"]["start"]
            <= r["truth"]["finish"]
            <= r["start"]
            < grant["until"]
            and r["tick"] == registration["start"] + delay <= r["start"],
            "Mismatched poll delay",
        )
        total += 3
        active = False
        if kind == "revoked":
            require(
                r["state"] == "retry" and not r["poll"] and r["contrast"] is None,
                "Revoked read",
            )
        else:
            (readout,) = r["poll"]
            html = lookup(readout, r["initial"], registration["start"])
            require(
                r["tick"]
                <= r["cursor"]
                <= readout["start"]
                <= readout["finish"]
                <= r["start"]
                and r["state"] == "notice",
                "Read timing",
            )
            control = r["contrast"]
            request(control)
            same(r["initial"], control["item"])
            text = control["item"]["short_description"]
            require(
                control["equal"]
                and html.replace(' data-ow-code=""', "").replace(" data-ow-code", "")
                == text
                and control["start"] >= r["start"],
                "Unpaired comparison",
            )
            total += 2
            try:
                item = b.parse(fragment(html), lab.SKU)
                raw = b.parse(fragment(text), lab.SKU)
            except ValueError:
                require(
                    case["id"] == "n16"
                    and b.parse(fragment(footer(html)), lab.SKU).selected == s["code"],
                    "Unexplained parsing failure",
                )
            else:
                require(
                    item.selected == s["code"]
                    and item.text == raw.text
                    and item.end == raw.end == s["end"]
                    and raw.source == "plain",
                    "Unequal information",
                )
                active = r["start"] < end
        require(
            (kind != "expired" or r["start"] >= end)
            and set(r["lanes"]) == set(ab.MODES),
            "Controls or lanes",
        )
        if active:
            require(
                r["answer"] in ("A", "B", "N") and r["inferMs"] > 0, "Missing inference"
            )
        else:
            require(
                r["answer"] is None and not r["bills"] and r["inferMs"] is None,
                "Inactive decision",
            )
        used = {}
        for mode, lane in r["lanes"].items():
            val = None
            if active:
                require(lane["at"] >= r["start"], "Before receipt")
                if mode == "marker":
                    val = item.selected if lane["at"] <= end - 600 else None
                elif mode == "rule":
                    val = plain(text, lab.SKU)
                else:
                    val = raw.choose(mode, r["answer"])
            require(lane["choice"] == val, "Selection drift")
            i = lane["bill"]
            if i is not None:
                require(
                    val
                    and type(i) is int
                    and 0 <= i < len(r["bills"])
                    and lane["at"] <= end - 600
                    and r["bills"][i]["code"] == val,
                    "Unbound cart",
                )
                used[i] = min(used.get(i, lane["at"]), lane["at"])
            if lane["send"] is not None:
                require(
                    kind == "sale"
                    and i is not None
                    and val == s["code"]
                    and r["bills"][i]["finish"] <= lane["send"],
                    "Unconfirmed alert",
                )
            screen(lane, end)
        for i, bill in enumerate(r["bills"]):
            if bill is not None:
                require(i in used, "Extraneous cart")
                base.bill(
                    bill, target if bill["code"] == s["code"] else None, used[i], end
                )
                total += 2
    require(total == doc["requests"], "HTTP accounting")
    return scores(doc["rows"])


def scores(rows):
    valid = [r for r in rows if r["kind"] == "sale"]
    return {k: sum(r["lanes"][k]["ms"] >= 500 for r in valid) for k in ab.MODES}


def wake(w, reg, previous, item, s, start, has_panel):
    (row,) = w["reads"]
    text = lookup(row, item, previous)
    ready = w["ready"]
    end = s["end"] * 1000
    require(
        w["returned"] >= row["finish"] >= row["start"] >= reg["start"] + start,
        "Invalid scheduled read",
    )
    require(
        w["state"]
        in ("ready", "repeat", "unchanged", "empty", "no_candidate", "unconfirmed"),
        "Unknown outcome",
    )
    if w["state"] == "unconfirmed":
        require(w["cursor"] == previous, "Lost pending verification")
    else:
        require(previous <= w["cursor"] <= row["start"], "Cursor drift")
    require(
        (text is None) == (w["state"] == "unchanged")
        and (text == "") == (w["state"] == "empty"),
        "Wrong change classification",
    )
    if text:
        note = b.parse(fragment(footer(text)), lab.SKU)
        require(
            note.selected == s["code"]
            and note.end == s["end"]
            and row["start"] >= s["saved"],
            "Wrong public coupon",
        )
    require(
        len(w["carts"]) == int(w["state"] in ("ready", "unconfirmed")),
        "Unexpected guest count",
    )
    if w["carts"]:
        (c,) = w["carts"]
        require(
            text
            and c["code"] == s["code"].lower()
            and c["http"] == [200, 201, 200]
            and c["wire"] > 0
            and row["finish"] <= c["start"] <= c["finish"] <= w["returned"]
            and c["start"] < end,
            "Cart without matching notice",
        )
    require((ready is not None) == (w["state"] == "ready"), "Receipt drift")
    if ready is not None:
        require(
            ready
            == {"sku": lab.SKU, "coupon": s["code"], "krw": lab.TARGET, "until": end}
            and w["carts"][0]["finish"] <= end - 600,
            "Wrong quote or late receipt",
        )
    if has_panel:
        screen(w, end)
        if w["send"] is not None:
            require(ready and w["send"] >= w["returned"], "Displayed without receipt")
    else:
        require("send" not in w, "Extra display")
    return 1 + 2 * len(w["carts"])


def persisted(key, doc):
    follow = key.startswith("retry")
    source = retry if follow else resumed
    require(
        doc["sources"] == source.sources()
        and doc["group"] == key
        and doc["versions"]["timezone"] == ZONES["seoul"],
        "Resume setup",
    )
    cases = (
        retry.events(key)
        if follow
        else [
            (case, 1100 if int(case["id"][1:]) % 2 else 0)
            for case, _ in ab.events("short-" + key[-1])[::-1]
        ]
    )
    total = 2
    score = {"agent": 0} if follow else {k: 0 for k in resumed.MODES}
    for r, (case, delay) in zip(doc["rows"], cases, strict=True):
        s = r["seller"]
        public(s, case, ZONES["seoul"])
        item = r["item"]
        same(item, item)
        reg = r["registration"]
        request(reg)
        require(
            r["case"] == case["id"]
            and item["short_description"] == ""
            and s["issued"] >= max(reg["finish"], reg["start"] + delay),
            "Publication schedule",
        )
        base.bill(r["truth"], lab.TARGET, s["saved"], s["end"] * 1000)
        total += 3
        if follow:
            wakes = r["wakes"]
            require(
                r["delay"] == delay
                and len(wakes) == 1 + int(wakes[0]["state"] in ("empty", "unchanged")),
                "Unjustified retry",
            )
            previous = reg["start"]
            for i, w in enumerate(wakes):
                total += wake(
                    w, reg, previous, item, s, (i + 1) * 1000, i == len(wakes) - 1
                )
                previous = w["cursor"]
            score["agent"] += wakes[-1]["ms"] >= 500
            if delay == 2100:
                require(
                    not any(w["carts"] for w in wakes)
                    and wakes[-1]["returned"] <= s["issued"],
                    "Outside window",
                )
        else:
            require(
                r["later"] is bool(delay) and set(r["lanes"]) == set(resumed.MODES),
                "Assignment drift",
            )
            for i, k in enumerate(resumed.MODES):
                w = r["lanes"][k]
                total += wake(w, reg, reg["start"], item, s, (i + 1) * 1000, True)
                score[k] += w["ms"] >= 500
            first = r["lanes"]["early"]
            total += wake(r["again"], reg, first["cursor"], item, s, 2000, False)
            require(
                r["again"]["reads"][0]["start"] >= r["lanes"]["late"]["returned"],
                "Early restart",
            )
            require(
                not first["ready"]
                or (not r["again"]["carts"] and not r["again"]["ready"]),
                "Repeated guest or receipt",
            )
    require(total == doc["requests"], "Missing request count")
    return score


def check(key, doc):
    base.versions(doc)
    require(
        len({r["seller"]["code"] for r in doc["rows"]}) == len(doc["rows"]),
        "Reused code",
    )
    if key in CLOCK:
        return clock(key, doc)
    if key in ab.GROUPS:
        return displays(key, doc)
    return persisted(key, doc)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rerun", choices=PINS)
    key = p.parse_args().rerun
    if key:
        if key in CLOCK:
            zone = ZONES[key.split("-")[-1]]
            doc = (zone_run if key.startswith("stable-") else ab.clock).measure(zone)
        else:
            doc = (
                ab if key in ab.GROUPS else resumed if key in RESUME else retry
            ).measure(key)
        print(key, check(key, doc))
        return
    for key in PINS:
        print(key, check(key, load(key)))


if __name__ == "__main__":
    main()
