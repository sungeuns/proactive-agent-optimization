"""Validate per-device timers and compare two complete cohorts, failures included."""

import json
import sys
from collections import Counter

from tools.offerwatch_renew_reprice_duration import duration

from . import catch_renew_reprice as study
from . import catch_renew_reprice_duration_capture as capture
from .catch_renew_dispatch import need, sha
from .catch_renew_shelfstart_woo import same

PINS = {
    "first": "613603670e7d017d72b1ee17556ef4fb39cbe0c99f5ecb56275c710f16204854",
    "repeat": "6a1a36b40972814e9cb9818c6fb608e5181188a9ede35e409dd868cc2d31ce4a",
}
OUT = capture.path("first").with_name("catch-renew-reprice-duration.json")


def timers(case):
    expiry = case["start"] + 4000
    for lane, timer in zip(case["lanes"], case["timers"], strict=True):
        if not lane["issued"]:
            need(timer is None)
            continue
        began, done, _ = lane["issued"]
        now, ms = timer
        need(began <= now <= done)
        expected = duration(expiry, now // study.MS)
        need(type(ms) is int and ms == expected and 1100 <= ms <= 3680)
        need(now // study.MS + ms == expiry - 320)


def read(key):
    raw = capture.path(key).read_bytes()
    need(sha(raw) == PINS[key])
    d = json.loads(raw)
    need(d["mode"] == key and d["sources"] == capture.sources())
    for case in d["shop"]["runs"]:
        timers(case)
    return d["shop"]


def compare(fixed, adaptive):
    paired = []
    for a, b in zip(fixed["runs"], adaptive["runs"], strict=True):
        for k in (
            "store",
            "scene",
            "sku",
            "format",
            "method",
            "burden",
            "eligible",
            "bytes",
        ):
            need(a[k] == b[k])
        paired.append((a, b))
    return {
        m: dict(
            Counter(
                a["screen"] + " -> " + b["screen"]
                for a, b in paired
                if a["method"] == m and a["scene"] == "normal"
            )
        )
        for m in study.METHODS
    }


def payload():
    result = study.payload(pins=PINS, fetch=read)
    prior = study.payload()
    same(json.loads(study.OUT.read_bytes()), prior, "fixed duration")
    result["ordinaryPairs"] = compare(prior, result)
    return result


def main():
    result = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(result, indent=2) + "\n")
    same(json.loads(OUT.read_bytes()), result, "adjusted duration")
    print("duration", result["total"], result["ordinaryPairs"])


if __name__ == "__main__":
    main()
