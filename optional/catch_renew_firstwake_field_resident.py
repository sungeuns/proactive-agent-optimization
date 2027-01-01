"""Offline replay of the warm-process control and paired single-process calls."""

import json
import statistics
import sys

from . import catch_renew_firstwake_field as study
from . import catch_renew_firstwake_field_resident_live as lab

OUT = study.OUT.with_name("catch-renew-firstwake-field-resident.json")
RAW = study.RAW.with_name(OUT.name)
PIN = "342763eb6a18ec52eea7edc28c74cf18880443dbefb2f03c1ea381059e10c3d1"


def verify(data):
    study.same(data["sources"], lab.sources())
    stage = data["run"]
    study.need(type(stage["child"]) is int and stage["pid"] != stage["child"])
    study.need(all(c["child"] == stage["child"] for c in stage["calls"]))
    # Reuse the original schedule, job lifecycle and quote oracle without
    # treating the extra resident worker as part of the cold-start trial.
    measured = study.verify_burst(data | {"sources": study.burst.sources()})
    comparison = data["compare"]
    study.same(comparison["actions"], (["candidate"] * 6 + ["hold"] * 2) * 8)
    study.need(set(comparison["ns"]) == {"single", "group"})
    times = {}
    for label, durations in comparison["ns"].items():
        study.need(
            len(durations) == 30 and all(type(t) is int and t > 0 for t in durations)
        )
        times[label] = statistics.median(durations) / 1_000_000
    return {
        "pin": PIN,
        "coldPin": study.BURST_PIN,
        "resident": measured,
        "functionOnly": {
            "pairs": 30,
            "itemsPerPair": 64,
            "validPerArm": 48,
            "medianMs": times,
        },
    }


def replay():
    return verify(study.signed(RAW, PIN))


def check():
    data = replay()
    study.same(study.lab.load(OUT), data)
    return data


def main():
    study.need(sys.argv[1:] in ([], ["--demo"]))
    result = check()
    if len(sys.argv) == 1:
        print(json.dumps(result, ensure_ascii=False))
        return
    print("한 프로세스에 유지한 견적 처리기 · 1초 안에 반환한 유효 후보")
    for r in result["resident"]["rounds"]:
        print(
            f"{r['group']}개씩 묶음 · {r['hits']}/{r['eligible']}건 · 마지막 반환 {r['lastReturnMs']}ms"
        )
    for key, duration in result["functionOnly"]["medianMs"].items():
        print(f"{key} 함수만 호출한 시간 중앙값 {duration:.3f}ms")


if __name__ == "__main__":
    main()
