"""Check the cost and outcome of shorter renewal and backup intervals."""

import json
from hashlib import sha256
from statistics import median

from . import catch_renew_firstrecall as screens
from . import catch_renew_firstrecall_priority_live as live

need = live.need
OUT = live.ROOT / "results/catch-renew-firstrecall-priority.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "7a3831b0fa0d7ed479238bbfed08b6de75063c9e8732ea1c2cb68192b57866ff"


def summarize(data):
    need(data["sources"] == live.sources() and data["browser"])
    groups = {}
    keys = ["fast", "repair", "urgent", "watch"]
    for row, (case, phase) in zip(data["trials"], live.SCHEDULE, strict=True):
        need(row["case"] == case and row["phase"] == phase)
        ready = row["ready"]
        start, begin, commit = row["frozen"], row["begin"], row["commit"]
        need(
            max(ready["seen"]) == ready["start"]
            and ready["start"] + 500 + phase
            <= start
            <= begin
            <= commit
            <= row["resume"] - 850
        )
        if type(case) is int:
            need(begin >= start + case)
        answer = row["result"]
        campaign = answer["campaign"]
        need(
            answer["revoked"] == ["C5", "C4"]
            and campaign["counts"] == {"denied": 2, "taken": 2, "revoked": 2}
            and campaign["budgetLeft"] == 2800
            and campaign["leftA"] == campaign["leftB"] == 0
            and begin <= campaign["at"] <= commit
        )
        for i, (card, price) in enumerate(
            zip(row["cards"], [1000, 1200, 1100, 1300], strict=True)
        ):
            need(
                card["first"] == ready["seen"][i]
                and card["last"] > commit + 1000
                and card["nFrames"] > 60
            )
            for k in keys:
                g = groups.setdefault(f"{case}/{k}", {})
                for tag in [
                    "connect",
                    "messages",
                    "pushBytes",
                    "calls",
                    "getBytes",
                    "incomplete",
                    "n",
                    "within150",
                    "peers",
                    "paused",
                    "within500",
                ]:
                    g.setdefault(tag, 0)
                g.setdefault("lag", [])
                states = screens.check_frame(card, k, price)
                need(any(s == "taken" and t <= card["first"] for t, s, _ in states))
                seq = [(t, s) for t, s, _ in states if t > card["first"]]
                if i >= 2:
                    need(states[-1][1] == "revoked" and states[-1][0] >= begin)
                    lag = max(0, states[-1][0] - commit)
                    g["lag"].append(lag)
                    g["n"] += 1
                    g["within150"] += int(lag <= 150)
                    g["within500"] += int(lag <= 500)
                else:
                    need(
                        states[-1][1] == "taken" and all(s != "revoked" for _, s in seq)
                    )
                    g["paused"] += int(any(s == "unknown" for _, s in seq))
                    g["peers"] += 1
                con, count, size = card["push"][k]
                need(
                    (con == count == size == 0)
                    if k == "fast"
                    else (con == 1 and count > 0 and 59 * count <= size <= 61 * count)
                )
                g["connect"] += con
                g["messages"] += count
                g["pushBytes"] += size
                for t, code, length in card["calls"][k]:
                    need(t >= card["frames"][k][0][0] - 50 and t <= card["last"] + 50)
                    need((code, length) in [(0, 0), (200, 0), (200, 59), (200, 61)])
                    g["calls"] += 1
                    g["getBytes"] += length
                    g["incomplete"] += int(length == 0)
    for g in groups.values():
        g["median"] = median(g["lag"])
        g["max"] = max(g.pop("lag"))
    return {
        "counts": groups,
        "scope": "Local Chromium. Application payloads on the wire exclude headers, framing, status initialization and incomplete replies.",
    }


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def check():
    result = summarize(frozen())
    need(result == json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print(json.dumps(check()["counts"]["slow/watch"]))
