"""Verify the saved traces without running Node-RED or opening any sockets."""

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSIONS = {
    "node": "v24.19.0",
    "node-red": "5.0.12",
    "@node-red/nodes": "5.0.12",
    "mqtt": "5.15.2",
    "mosquitto": "2.0.22",
}


def seen(rev, event="seen", *, retained=False):
    return {"rev": rev, "event": event, "retained": retained}


def candidate(rev, amount, *, retained=False):
    return seen(rev, "recheck", retained=retained) | {"amount": amount}


def primary(file):
    first = candidate(2, 95000, retained=True)
    return {
        "subscriptions": 6,
        "events": [
            ["before_one", None],
            ["before_two", None],
            ["first", first],
            ["restart", seen(2, retained=True) if file else first],
            ["over", seen(3, "over")],
            ["renew", candidate(4, 94000)],
            ["repeat", seen(4)],
            ["old", seen(4)],
            ["wrong_sku", seen(4, "invalid")],
            ["malformed", seen(4, "invalid")],
            ["expired", seen(5, "expired")],
            ["old_after_end", seen(5)],
            ["live", candidate(6, 93000)],
            ["offline_live", None],
            ["offline_close", None],
            ["not_saved", None],
            ["resume", seen(8, "withdrawn", retained=True)],
            ["old_after_close", seen(8)],
            ["next", None],
            ["resume_next", candidate(9, 91000, retained=True)],
            ["clear_offline", None],
            ["restart_empty", None],
            ["replay_after_clear", seen(9) if file else candidate(7, 92000)],
            ["new_after_clear", candidate(10, 90000)],
            ["clear_online", seen(10, "unknown")],
            ["old_after_empty", seen(10)],
            ["empty_again", None],
            ["fresh", candidate(11, 89000)],
        ],
    }


def restart(checkpoint):
    return {
        "subscriptions": 6,
        "events": [
            ["seed", None],
            ["boot", candidate(1, 90000, retained=True)],
            ["first_restart", seen(1, retained=True)],
            ["before_flush", candidate(2, 92000)],
            [
                "after_early_crash",
                seen(2, retained=True)
                if checkpoint
                else candidate(2, 92000, retained=True),
            ],
            ["after_late_crash", seen(2, retained=True)],
            ["absent_live", None],
            ["absent_withdraw", None],
            ["absent_clear", None],
            ["lost_withdraw", None],
            [
                "late_when_cleared",
                seen(2, "unknown") if checkpoint else candidate(3, 91000),
            ],
            ["next_live", None],
            ["next_withdraw", None],
            ["visible_withdraw", seen(6, "withdrawn", retained=True)],
            ["late_when_preserved", seen(6)],
        ],
        "disk": [{"lastRev": n} for n in (1, 2 if checkpoint else 1, 2, 6)],
    }


def verify(data, suffix):
    flow = "checkpoint" if suffix == "-checkpoint" else "flow"
    blob = (ROOT / "examples/mqtt-node" / (flow + ".json")).read_bytes()
    arms = {
        "": {"memory": primary(False), "file": primary(True)},
        "-restart": {"file": restart(False)},
        "-checkpoint": {"checkpoint": restart(True)},
    }[suffix]
    expected = {
        "versions": VERSIONS,
        "flow_sha256": hashlib.sha256(blob).hexdigest(),
        "arms": arms,
    }
    if json.dumps(data, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError("unexpected Node-RED trace or flow digest " + suffix)
    counts = {}
    for name, arm in data["arms"].items():
        outputs = [value for _, value in arm["events"] if value is not None]
        counts[name] = {
            "subscriptions": arm["subscriptions"],
            "publishes": len(arm["events"]) - arm["subscriptions"],
            "outputs": len(outputs),
            "rechecks": sum(v["event"] == "recheck" for v in outputs),
        }
    return counts


def check():
    results = {}
    for suffix in ("", "-restart", "-checkpoint"):
        p = ROOT / "results" / f"mqtt-node{suffix}.json"
        results[p.stem] = verify(json.loads(p.read_bytes()), suffix)
    return results


if __name__ == "__main__":
    print(json.dumps(check(), indent=2))
