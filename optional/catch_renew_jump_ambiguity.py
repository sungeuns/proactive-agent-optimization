"""Count conflicting outcomes even with an exact product, endpoint prices and weekdays."""

import json
import sys
from datetime import date
from pathlib import Path

from . import catch_renew_jump as trial

check, sha, encode = trial.check, trial.sha, trial.encode
PLAN = trial.PLAN.with_name("catch-renew-jump-ambiguity-plan.ko.md")
PLAN_SHA = "58e3ac499929930c484759f88afa2915b7bf0b58ccf91a739ca2ff7ff0863b10"
OUT = trial.OUT.with_name("catch-renew-jump-ambiguity.json")
PIN = "6269e48a71bd09707963f983c8ddb69582c0ce5f21523a4a9f756fbfccedc28c"


def counts(groups):
    ambiguous = [(a, b) for a, b in groups.values() if a and b]
    return {
        "keys": len(groups),
        "rows": sum(a + b for a, b in groups.values()),
        "eligible": sum(b for _, b in groups.values()),
        "conflicting_keys": len(ambiguous),
        "minimum_errors": sum(min(a, b) for a, b in ambiguous),
        "lost_if_no_outside": sum(b for _, b in ambiguous),
        "outside_if_no_loss": sum(a for a, _ in ambiguous),
    }


def matched(panels, weekdays, distance):
    plain = {}
    calendar = {}
    for product in panels[0]:
        prices = [p.get(product, 0) for p in panels]
        for i in range(len(prices) - distance):
            j = i + distance
            start, end = prices[i], prices[j]
            if start <= 0 or end <= 0 or 0 in prices[i:j]:
                continue
            normal = next((-prices[k] for k in range(j - 1, i, -1) if prices[k] < 0), 0)
            yes = int(end < normal)
            key = (product, start, end)
            plain.setdefault(key, [0, 0])[yes] += 1
            calendar.setdefault((*key, weekdays[i], weekdays[j]), [0, 0])[yes] += 1
    return {"price": counts(plain), "weekday": counts(calendar)}


def sources():
    check(sha(PLAN.read_bytes()) == PLAN_SHA)
    data = Path(__file__).read_bytes()
    return {
        "plan": PLAN_SHA,
        "primary": trial.PIN,
        "code": sha(data.replace(PIN.encode(), b"") if PIN else data),
    }


def validate(doc):
    comparison = trial.verify()
    check(
        doc["sources"] == sources()
        and doc["groups"].keys() == comparison["groups"].keys()
    )
    for name, group in doc["groups"].items():
        original = comparison["groups"][name]["summary"]
        check(group.keys() == original.keys())
        for key, options in group.items():
            truth = original[key]["status"]
            for result in options.values():
                check(
                    result["rows"] == truth["complete"]
                    and result["eligible"] == truth["renewed"]
                )
                check(
                    0
                    <= result["conflicting_keys"]
                    <= result["minimum_errors"]
                    <= min(result["lost_if_no_outside"], result["outside_if_no_loss"])
                )
                check(result["lost_if_no_outside"] <= result["eligible"])
                check(
                    result["outside_if_no_loss"] <= result["rows"] - result["eligible"]
                )
            check(
                options["weekday"]["minimum_errors"]
                <= options["price"]["minimum_errors"]
            )
    return doc


def replay():
    earlier = sorted(trial.base.verify()["schedule"])
    data = {}
    for name, panels in trial.inputs():
        days = earlier if name == "earlier" else trial.ext.GROUPS[name][0]
        weekdays = [date.fromisoformat(d).weekday() for d in days]
        data[name] = {str(h): matched(panels, weekdays, h) for h in trial.STEPS}
    return validate({"sources": sources(), "groups": data})


def verify():
    raw = OUT.read_bytes()
    check(sha(raw) == PIN)
    return validate(json.loads(raw))


if __name__ == "__main__":
    if sys.argv[1:] == ["--measure"] and not PIN:
        result = replay()
        raw = encode(result)
        with OUT.open("xb") as output:
            output.write(raw)
        print(sha(raw))
    elif sys.argv[1:] in ([], ["--replay"]):
        result = verify()
        if len(sys.argv) > 1:
            check(encode(result) == encode(replay()))
    else:
        raise ValueError("Use --replay to read the local corpus")
    for name, series in result["groups"].items():
        print(name, series["7"])
