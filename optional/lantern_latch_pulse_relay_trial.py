"""Cross-check private routing events against fresh carts and virtual display frames."""

import io
import json
import re
import zipfile

from . import lantern_latch_pulse_relay_run as run
from . import lantern_latch_pulse_wake_trial as wake
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/lantern-latch-pulse-relay.json"
PIN = "03a51eaed660b7613de406816cac6fcb3ab6f785cb9b55b9609b0980cf23bbec"
SECOND = FILE.with_name("lantern-latch-pulse-relay-repeat.json")
SECOND_PIN = "9e7eb72162e31c87379b82ad9d68b15f0903aeb558da093f819638d857a1d0e9"
SUPPLEMENT = ROOT / "research/lantern-latch-pulse-relay-repeat-plan.ko.md"
PLAN = "7e4fda023a2dcf07905fa3ec4087e344dcacd2e98469f09a3e0a59a96ea59379"
clock = wake.clock
CAPS = (100000, 100000, 100000, 100000, 103000, 90000, 100000)


def read(repeat=True):
    raw = (SECOND if repeat else FILE).read_bytes()
    exact(digest(raw), SECOND_PIN if repeat else PIN)
    exact(digest(SUPPLEMENT.read_bytes()), PLAN)
    data = json.loads(raw)
    need(raw == canonical(data))
    return data


def header(doc):
    exact(
        sorted(doc),
        sorted(
            [
                "after",
                "approved_until",
                "before",
                "enroll",
                "final",
                "logs",
                "package",
                "rows",
                "sources",
                "template",
                "views",
                "withdraw",
            ]
        ),
    )
    sources = run.sources()
    with zipfile.ZipFile(io.BytesIO(run.kit.build())) as kit:
        package = {
            k: digest(kit.read(k))
            for k in kit.namelist()
            if k.endswith((".php", ".py"))
        }
        # The first measurement preceded the candidate cleanup. Reconstruct
        # exactly the three CLI constructor changes and verify the old hash.
        if "tools/lantern_latch_pulse_fresh.py" not in doc["package"]:
            key = "tools/lantern_latch_pulse_relay.py"
            before = re.sub(
                rb"(?m)^ +from \.lantern_latch_pulse_fresh import FreshRelay\n\n",
                b"",
                kit.read(key),
            )
            original = before.replace(b"relay = FreshRelay(", b"relay = Relay(")
            exact(
                digest(original),
                "44cd7d6a25c2255e65b741bc3025d4ecddfadb2b2b4396b9eb43752960ef728c",
            )
            sources[key] = package[key] = digest(original)
            del package["tools/lantern_latch_pulse_fresh.py"]
    exact(doc["sources"], sources)
    exact(doc["package"], package)
    exact(run.CAPS, CAPS)
    exact(run.SKUS, wake.SKUS)
    exact(run.SERIES, wake.SERIES)
    exact(run.PANELS, wake.screen.run.PANELS)
    exact(sorted(doc["template"].values()), sorted([*run.PANELS, "blank"]))
    need(all(re.fullmatch("[0-9a-f]{64}", key) for key in doc["template"]))
    exact(sorted(doc["before"]), ["orders", "sessions"])
    exact(doc["before"]["orders"], 0)
    clock(doc["before"]["sessions"])
    exact(doc["after"], doc["before"])
    clock(doc["approved_until"])
    exact(len(doc["rows"]), 2)
    exact(sorted(doc["logs"]), ["once", "retry"])
    exact(sorted(doc["views"]), ["1", "2", "4", "7"])


def events(log, earliest, publication, groups):
    exact(sorted(log), ["events", "opened", "sent"])
    records = log["events"]
    times = {}
    for (at, row), (reason, slots) in zip(records, groups, strict=True):
        times[reason] = at
        exact(
            row,
            {
                "reason": reason,
                "slots": slots,
                "may_display": False,
                "through": 1 if reason == "startup" else 2,
            },
        )
    clock(
        earliest,
        log["opened"],
        times["startup"],
        publication,
        log["sent"],
        *(t for k, t in times.items() if k != "startup"),
    )
    need(times["signal"] - publication < 1000)
    need(abs(times["timer"] - times["startup"] - 12000) <= 500)
    if "retry" in times:
        need(abs(times["retry"] - times["signal"] - 3000) <= 350)
    return times


def grade(doc):
    header(doc)
    approval = doc["approved_until"] * 1000
    baseline = wake.publication(doc["rows"][0], 0, approval)
    last = baseline["published"]
    for cap, (budget, (start, item, stop)) in zip(CAPS, doc["enroll"], strict=True):
        exact(cap, budget)
        clock(last, start, stop)
        exact(item, wake.reply("enrolled", 1, {}))
        last = stop
    ready = max(v["events"][0][0] for v in doc["logs"].values())
    sale = wake.publication(doc["rows"][1], ready, approval, baseline)
    boards = [baseline["board"], sale["board"]]
    work = wake.screen.pending(boards)
    exact(sorted(work), list(wake.SKUS))
    # Derive the first eligible slot list separately from the listener.
    eligible = [
        i
        for i, cap in enumerate(CAPS[:6], 1)
        if any(boards[1][k] <= cap < boards[0][k] for k in wake.SKUS)
    ]
    exact(eligible, [1, 2, 3, 4])
    by_slot = events(
        doc["logs"]["retry"],
        last,
        sale["published"],
        [("startup", []), ("signal", eligible), ("retry", [2, 4]), ("timer", [4])],
    )
    once = events(
        doc["logs"]["once"],
        last,
        sale["published"],
        [("startup", []), ("signal", [1]), ("timer", [1])],
    )
    start, item, stop = doc["withdraw"]
    clock(max(by_slot["signal"], once["signal"]), start, stop, by_slot["retry"])
    exact(item, wake.reply("withdrawn", 1, {}))
    ends = sale["data"]["until"]
    clock(by_slot["retry"] + 700, ends[wake.A], min(by_slot["timer"], once["timer"]))
    rows, ids = {}, set()
    last = stop
    for name, at in (
        ("1", by_slot["signal"]),
        ("2", by_slot["retry"]),
        ("4", by_slot["timer"]),
        ("7", once["timer"]),
    ):
        panel = doc["views"][name]
        selected = {k: v for k, v in work.items() if at + 700 < ends[k]}
        rows[name] = wake.display(panel, max(at, last), sale, selected, work, ids)
        last = panel["samples"][-1][2]
        rows[name]["wake_ms"] = at - sale["data"]["at"]
        if name == "1":
            clock(last, by_slot["retry"])
        elif name == "2":
            clock(last, by_slot["timer"])
    start, receipt, stop = doc["final"]
    clock(last, start, stop, approval)
    exact(receipt, {"updated": 0, "sent": False, "may_display": False})
    return {
        "views": rows,
        "notifications": len(ids),
        "publish_ms": sale["published"] - sale["data"]["at"],
        "retry_ms": by_slot["retry"] - by_slot["signal"],
        "deadlines_ms": [ends[k] - sale["data"]["at"] for k in wake.SKUS],
    }


if __name__ == "__main__":
    print(json.dumps([grade(read(False)), grade(read())], sort_keys=True))
