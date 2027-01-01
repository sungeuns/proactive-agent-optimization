"""Local WordPress observer activation and successive independent guest carts."""

import json
import statistics
import sys
import time
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_quotepulse_plugin as plug
from . import catch_renew_rulefeed_exports as exports
from . import catch_renew_rulerelay_hooks as hooks

FIXTURE = Path(__file__).with_suffix(".php")
PLUGIN = plug.ROOT / "tools/offerwatch_renew_nowfeed_hook.php"
DATA = plug.ROOT / "results/measured/catch-renew-nowfeed-hook.json"
PIN = "b766ebee13ed05637cb3e2a830edb2c2dfba985dc33532ce03de3f98947c4e85"
# (name, role, action data, effective two-unit discount percent after the action)
PLAN = [
    ("install", "activate", None, 0),
    ("instant", "write", [1, 2, 10], 10),
    ("price", "write", [1, 2, 15], 15),
    ("admin", "run", ["save_rule", [4, None, 7]], 7),
    ("same", "run", ["save_rule", [4, None, 7]], 7),
    ("invalid", "invalid", None, 7),
    ("off", "run", ["manage_status", [4, 0]], 0),
    ("off_again", "run", ["manage_status", [4, 0]], 0),
    ("on", "run", ["manage_status", [4, 1]], 7),
    ("bulk_off", "run", ["bulk_action", ["disable", [4]]], 0),
    ("bulk_on", "run", ["bulk_action", ["enable", [4]]], 7),
    ("remove", "run", ["delete_rule", [4]], 0),
    ("uninstall", "deactivate", None, 0),
    ("control_save", "run", ["save_rule", [0, None, 12]], 12),
    ("control_off", "run", ["manage_status", [5, 0]], 0),
]


def need(ok):
    if not ok:
        raise ValueError("NowFeed observer capture mismatch")


def sources():
    return {
        str(file.relative_to(plug.ROOT)): plug.sha(file.read_bytes())
        for file in (
            PLUGIN,
            FIXTURE,
            plug.FIXTURE,
            hooks.FIXTURE,
            exports.FIXTURE,
            hooks.HOOK,
            Path(plug.__file__),
        )
    }


def capture():
    out = {"zip": plug.ZIP, "sources": sources(), "steps": []}
    with patch.object(plug, "FIXTURE", FIXTURE), plug.shop() as call:
        out["context"] = call("context")
        out["initial"] = call("cart")
        at = (int(time.time()) // 60 - 1) * 60
        out["from"] = at
        for name, role, arg, _ in PLAN:
            if role == "run" and arg[0] == "save_rule":
                arg = ["save_rule", [arg[1][0], at, arg[1][2]]]
            op = call(role, arg)
            cart = call("cart")
            print(name, op["calls"], cart["value"]["total"], flush=True)
            out["steps"].append({"name": name, "op": op, "cart": cart})
        out["finish"] = int(time.time())
    return out


def request(item, active, signals, refresh, prior):
    need(item["active"] is active)
    need(item["calls"] == int(refresh) and item["arity"] == ([0] if refresh else []))
    names = ["start", *signals, "-101", *(["refresh"] if refresh else []), "-99"]
    need([key for key, _ in item["marks"]] == names)
    for _, ns in item["marks"]:
        need(type(ns) is int and ns > prior)
        prior = ns
    return prior


def guest(item, active, pct, prior):
    last = request(item, active, [], False, prior)
    unit = 960 * (100 - pct)
    total = 2 * unit + 97000
    need(
        item["value"]
        == {
            "lines": [[2, unit, 2 * unit], [1, 97000, 97000]],
            "raw": [[6, unit * 1000000], [6, 97000000000]],
            "steps": [2 * unit, total],
            "total": total,
        }
    )
    return last


def report(data):
    need(data["zip"] == plug.ZIP and data["sources"] == sources())
    need(
        data["context"]
        == {
            "versions": exports.VERSIONS,
            "zone": "Asia/Seoul",
            "offset": 32400,
            "product": 10,
            "other": 11,
        }
    )
    need(data["from"] % 60 == 0 and data["from"] < data["finish"] < data["from"] + 600)
    clock = guest(data["initial"], False, 0, 0)
    active = False
    previous = 289000
    results = {"changed": [], "same": [], "inactive_changes": []}
    elapsed = []
    for (name, role, arg, pct), step in zip(PLAN, data["steps"], strict=True):
        need(step["name"] == name)
        op = step["op"]
        signals = []
        refresh = active and role != "deactivate"
        if role in ("activate", "deactivate"):
            need(
                op["value"]
                == {
                    "name": "OfferWatch NowFeed local refresh observer",
                    "enabled": role == "activate",
                    "digest": plug.sha(PLUGIN.read_bytes()),
                }
            )
        elif role == "write":
            need(op["value"] == {"rule": 1, "product": 0})
            signals = ["saved"]
        else:
            need(op["value"] is True)
            if role == "run":
                if arg[0] == "save_rule":
                    signals = ["saved", "old"]
                if arg[0] == "delete_rule":
                    signals = ["old"]
        clock = request(op, active, signals, refresh, clock)
        if role in ("activate", "deactivate"):
            active = role == "activate"
        clock = guest(step["cart"], active, pct, clock)
        total = step["cart"]["value"]["total"]
        if refresh:
            t = dict(op["marks"])
            elapsed.append((t["refresh"] - t["start"]) // 1000)
            results["changed" if total != previous else "same"].append(name)
        elif total != previous:
            results["inactive_changes"].append(name)
        previous = total
    results["n_signals"] = len(elapsed)
    results["n_guest"] = 1 + len(data["steps"])
    results["dispatch_to_signal_us"] = [
        min(elapsed),
        statistics.median(elapsed),
        max(elapsed),
    ]
    return results


def frozen():
    raw = DATA.read_bytes()
    need(plug.sha(raw) == PIN)
    data = json.loads(raw)
    report(data)
    return data


def live():
    actual = report(capture())
    expected = report(frozen())
    need(
        all(actual[k] == v for k, v in expected.items() if k != "dispatch_to_signal_us")
    )
    return actual


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--live"]):
        sys.exit(
            "use no arguments for the archive or --live for a disposable local shop"
        )
    print(json.dumps(live() if sys.argv[1:] else report(frozen()), sort_keys=True))
