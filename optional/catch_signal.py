"""Verify the hour's raw merchant, device, TLS and pixel records without a network."""

import base64
import json
import sys
import zlib
from collections import Counter
from contextlib import nullcontext
from statistics import median

from tools.sale_times import unique

from . import catch_signal_audit as audit
from . import catch_signal_run as run
from . import catch_signal_stage_run as staged
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

INPUTS = "fd9412fc4eb435d72c929b453982e2a3ea76c12bd4d1720d0cbd00d9be479521"
STAGED = "dd940c05013fbc1de57d065f2a52b399ff54e5bf7f8b6ded34a6d122a1ea18e3"
PIN = "27fd1e6870e25d36f85b334d054230bfd6d0422c054aeab4b1c1f3f02d5c197c"
STAGE_PIN = "612aeae1bf461bd5c907bdf0e02fad813f64cab9557631bbfa7d56f54736c417"
PERIOD = 300000
DURATION = 12 * PERIOD
BOUND = 4 * 1024 * 1024


def expand(text):
    need(type(text) is str and 0 < len(text) < BOUND)
    body = base64.b64decode(text, validate=True)
    need(base64.b64encode(body).decode("ascii") == text)
    stream = zlib.decompressobj()
    raw = stream.decompress(body, BOUND + 1)
    need(
        len(raw) <= BOUND
        and stream.eof
        and not stream.unused_data
        and not stream.unconsumed_tail
    )
    result = json.loads(raw, object_pairs_hook=unique)
    need(type(result) is dict and canonical(result) == raw)
    return result


def read(ready=False):
    data = (staged.FILE if ready else run.FILE).read_bytes()
    need(digest(data) == (STAGE_PIN if ready else PIN))
    doc = json.loads(data, object_pairs_hook=unique)
    need(canonical(doc) == data)
    exact(doc["sources"], staged.sources() if ready else run.sources())
    need(digest(canonical(doc["sources"])) == (STAGED if ready else INPUTS))
    return doc


def frames(wave):
    result = expand(wave["frames"])
    need(set(result) == set(run.LABELS) == set(wave["scores"]))
    for label, row in result.items():
        score = run.display.grade(row, wave["drop"]["saved"], wave["drop"]["sale"])
        exact(score, wave["scores"][label])
    return result


def money(stat):
    need(
        set(stat) == set(run.lab.COUNTERS) | {"cpu_us", "bytes", "open", "subscribers"}
    )
    need(all(type(x) is int and x >= 0 for x in stat.values()))
    need(stat["rx"] + stat["tx"] == stat["bytes"])
    need(
        stat["busy"] <= stat["sync"]
        and stat["open"] <= stat["peak"] <= stat["connections"]
    )
    need(stat["subscribers"] <= stat["max_subscribers"] <= stat["peak"])
    need(stat["offline"] <= stat["connections"])
    return stat["bytes"]


def reconcile(stat, events):
    """Bound the unconfirmed responses without assigning HTTP 400 to a route."""
    # A station can reject an invalid check or a request before counting its
    # route. Preserve the full 400 count. Only the blackout can account for
    # additional non-503 Sync requests without a verified client result.
    gap = stat["sync"] - stat["busy"] - events["success"]
    lower = max(0, gap - stat["bad"])
    upper = min(gap, events["failed_during_outage"])
    need(lower <= upper)
    events["sync_gap"] = gap
    events["unconfirmed_min"] = lower
    events["unconfirmed_max"] = upper


def traffic(doc, group, events, revisions):
    arm, count = run.GROUPS[group]
    old = None
    for wave in doc["waves"]:
        need(set(wave["traffic"]) == set(run.GROUPS))
        point = wave["traffic"][group]
        money(point)
        if old is not None:
            need(
                all(point[k] >= old[k] for k in old if k not in ("open", "subscribers"))
            )
        old = point
    stat = doc["stats"][group]
    money(stat)
    need(all(stat[k] >= old[k] for k in old if k not in ("open", "subscribers")))
    need(stat["subscribers"] == stat["open"] == 0 and stat["published"] == revisions)
    need(stat["check"] <= events["checks"] and stat["check"] >= events["responses"])
    reconcile(stat, events)
    need(stat["sync"] <= events["attempts"] and stat["revision"] <= events["ticks"])
    need(stat["revision"] >= events["numbered"])
    if arm in run.device.STREAMS:
        need(
            stat["pulses"] == 720
            and stat["echoes"] == (revisions - 1 if arm == "echo" else 0)
        )
        need(stat["dropped"] == int("receipt" in doc["waves"][3]["drop"]))
        need(stat["doubled"] == int("receipt" in doc["waves"][7]["drop"]))
        need(stat["max_subscribers"] <= count and stat["frames"] >= events["hints"])
        need(stat["revision"] == 0 and events["repairs"] <= 60 * count)
    else:
        need(
            not any(
                stat[k]
                for k in ("frames", "events", "pulses", "echoes", "dropped", "doubled")
            )
        )
    need(bool(stat["revision"]) == (arm == "poll"))
    return stat


def cadence(points, first, skipped):
    """Recover the earliest feasible slot, allowing late wakeups and skips."""
    slot = 0
    for asked, end in points:
        need(slot < 1000 and first + slot * 300 <= asked <= end)
        slot = max(slot + 1, (end - first + 299) // 300)
    scheduled = len(points) + skipped
    # A last transfer can span the boundary. The collector counts intervals
    # until that transfer ends, even when they fall beyond this round.
    need(999 <= scheduled and slot <= scheduled)
    if scheduled > 1000:
        need(points and scheduled == (points[-1][1] - first + 299) // 300)
    return max(0, scheduled - 1000)


def timeline(row, arm, wave, events, known, published):
    start = wave["start"]
    t, rev, status, armed = row["enroll"]
    need(rev == known and start <= t <= armed < start + PERIOD)
    need(status == ("waiting" if rev else "armed"))
    need(type(row["skip"]) is int and row["skip"] >= 0)
    events["skips"] += row["skip"]
    scheduled = []
    operations = []
    repairs = 0
    previous = armed
    for asked, value, end in row["ticks"]:
        need(arm == "poll" and previous <= asked <= end and asked < start + PERIOD)
        need(type(value) is int and 0 <= value <= 25)
        need(not value or (value in published and end >= published[value]["posted"]))
        events["ticks"] += 1
        events["numbered"] += int(value > 0)
        previous = end
        scheduled.append((asked, end))
        operations.append((asked, end))
    previous = armed
    updates = []
    for asked, reason, value, end in row["reads"]:
        need(previous <= asked <= end and asked <= start + PERIOD + 3000)
        need(type(value) is int and (value == 0 or known <= value <= 25))
        need(not value or (value in published and end >= published[value]["prepared"]))
        if not value and wave["down"] and asked <= wave["up"] and end >= wave["down"]:
            events["failed_during_outage"] += 1
        need(reason in {"open", "retry", "change", "repair", "timer"})
        if arm == "cold":
            need(reason == "timer")
            scheduled.append((asked, end))
        elif arm == "poll":
            need(reason in ("retry", "change"))
        else:
            need(reason != "timer")
        if reason == "repair":
            need(repairs < 5 and asked >= start + 30000 + repairs * 60000)
            repairs += 1
        events["attempts"] += 1
        events["success"] += int(value > 0)
        events["repairs"] += int(reason == "repair")
        events["retries"] += int(reason == "retry")
        events["opens"] += int(reason == "open")
        operations.append((asked, end))
        previous = end
        if value > known:
            updates.append((value, end))
            known = value
    if arm in ("poll", "cold"):
        events["tail_skips"] += cadence(
            scheduled, start + (wave["round"] - 1) * 25, row["skip"]
        )
    else:
        need(row["skip"] == 0)
        events["missed_repairs"] += 5 - repairs
    previous = armed
    for asked, end in sorted(operations):
        need(asked >= previous)
        previous = end
    need(len(updates) == len(row["changes"]))
    return updates, known


def device(label, record, doc, observed, meta, published, events):
    group = run.LABELS[label][0]
    arm = run.GROUPS[group][0]
    need(len(record["rounds"]) == 12)
    for name in ("cpu_us", "stream_cpu_us"):
        value = record[name]
        need(type(value) is int and value >= 0)
        events["client_us"] += value
    rev = 0
    last = doc["start"]
    for t, hint, initial in record["hints"]:
        need(arm in run.device.STREAMS and last <= t <= doc["finished"])
        need(type(hint) is int and 0 <= hint <= len(meta) and initial in (0, 1))
        need(not initial or hint)
        need(not hint or t >= published[hint]["posted"])
        events["hints"] += int(hint > 0)
        events["streams"] += initial
        events["lost"] += int(hint == 0)
        last = t
    for row, wave, frameset in zip(
        record["rounds"], doc["waves"], observed, strict=True
    ):
        updates, rev = timeline(row, arm, wave, events, rev, published)
        frame = frameset[label]
        seen = []
        for change, (number, at) in zip(row["changes"], updates, strict=True):
            need(
                number in meta and number == change["rev"] and at <= change["received"]
            )
            proof = meta[number]
            called = audit.checkout(change, proof)
            if change["watch"]["status"] == "fetch":
                need(proof["saved"] == wave["drop"]["saved"])
                need(meta[number - 1]["saved"] == wave["rise"]["saved"])
                need(meta[number - 1]["total"] > 100000 >= proof["total"])
                need(row["enroll"][3] < meta[number - 1]["saved"])
            events["checks"] += int("evidence_at" in change) + int("ask" in change)
            events["responses"] += int("evidence" in change) + int("basket" in change)
            events["carts"] += int("basket" in change)
            events["fetch"] += int(change["watch"]["status"] == "fetch")
            events["too_late"] += int(change["watch"]["status"] == "too_late")
            if called:
                seen.append(change)
        need(len(seen) == len(frame["sends"]) <= 1)
        if seen:
            result = seen[0]
            begin, identifier, end = frame["sends"][0]
            need(
                result["id"] == identifier
                and result["quote"]["issued_ms"] <= begin <= end <= result["done"]
            )
            need(begin < result["quote"]["start_before_ms"])
        need(not frame["runs"] or seen)
    need(record["last"] == rev)
    events["recovered"] += int(rev == len(meta))


def prep(doc, meta, published):
    setups = doc["preparation"]
    exact(sorted(setups), ["echo-ready", "poll-ready"])
    for group, state in setups.items():
        need(len(state["rows"]) == len(meta))
        for index, entry in enumerate(state["rows"], 1):
            item = meta[index]
            need(entry["sha256"] == item["sha256"] and item["bytes"] == entry["bytes"])
            commit = published[index]
            need(
                type(entry["ready"]) is int
                and commit["posted"] <= entry["ready"] <= commit["notified"]
            )
            need(
                all(
                    type(entry[k]) is int and entry[k] > 0
                    for k in ("stored", "cpu_ns", "elapsed_ns")
                )
            )
        stat = doc["stats"][group]
        nonbusy = stat["sync"] - stat["busy"]
        for key in ("hits", "fallback"):
            need(type(state[key]) is int and state[key] >= 0)
        need(state["hits"] <= nonbusy)
        need(nonbusy - stat["bad"] <= state["hits"] + state["fallback"] <= stat["sync"])


def percentile(data, p):
    if not data:
        return None
    return sorted(data)[(len(data) * p + 99) // 100 - 1]


def compare(summary, candidate, controls):
    most = max(summary[k]["timely"] for k in controls)
    smallest = min(summary[k]["bytes"] for k in controls)
    best = min(summary[k]["bytes"] for k in controls if summary[k]["timely"] == most)
    result = summary[candidate]
    passed = result["timely"] >= most and not any(
        result[k] for k in ("wrong", "duplicates", "unsafe")
    )
    return {
        "best_count": most,
        "best_bytes": best,
        "cheapest": smallest,
        "ratio": round(best / result["bytes"], 3),
        "all_ratio": round(smallest / result["bytes"], 3),
        "match": passed,
        "ten": passed and best >= 10 * result["bytes"],
        "hundred": passed and best >= 100 * result["bytes"],
    }


def grade(doc, ready=False):
    with staged.layout() if ready else nullcontext():
        meta = audit.merchant(doc)
        commits = [doc["initial"]] + [
            wave[key]
            for wave in doc["waves"]
            for key in ("rise", "drop")
            if "receipt" in wave[key]
        ]
        published = dict(enumerate(commits, 1))
        need(set(published) == set(meta))
        if ready:
            prep(doc, meta, published)
        need(set(doc["templates"].values()) == {"blank", "exact", "wrong"})
        need(
            set(doc["stats"]) == set(run.GROUPS)
            and set(doc["devices"]) == set(run.LABELS)
        )
        pulse = doc["pulses"]
        need(type(pulse["cpu_us"]) is int and pulse["cpu_us"] > 0)
        need(len(pulse["times"]) == 720)
        for i, t in enumerate(pulse["times"]):
            need(
                type(t) is int
                and doc["start"] + 2500 + i * 5000 <= t <= doc["finished"]
            )
        observed = [frames(wave) for wave in doc["waves"]]
        stats = {name: Counter() for name in run.GROUPS}
        for label, (name, _) in run.LABELS.items():
            device(
                label,
                expand(doc["devices"][label]),
                doc,
                observed,
                meta,
                published,
                stats[name],
            )
        out = {}
        for name, (_, n) in run.GROUPS.items():
            stat = traffic(doc, name, stats[name], len(meta))
            labels = [k for k, v in run.LABELS.items() if v[0] == name]
            rows = [[wave["scores"][k] for k in labels] for wave in doc["waves"]]
            counts = [sum(x["timely"] for x in scores) for scores in rows]
            flat = [x for scores in rows for x in scores]
            good = [x for x in flat if x["timely"]]
            times = [x["first_ms"] for x in good]
            out[name] = {
                **stat,
                **stats[name],
                "opportunities": n * 12,
                "timely": len(good),
                "counts": counts,
                "shown": sum(x["shown"] for x in flat),
                "wrong": sum(x["wrong"] for x in flat),
                "unknown": sum(x["unknown"] for x in flat),
                "strict_clear": sum(not x["unknown"] for x in good),
                "duplicates": sum(x["runs"] > 1 or x["sends"] > 1 for x in flat),
                "unsafe": sum(
                    x["shown"] and (x["margin_ms"] is None or x["margin_ms"] <= 0)
                    for x in flat
                ),
                "coverage": sum(x["covered"] for x in flat),
                "gap_ms": max(x["gap_ms"] for x in flat),
                "samples": sum(s[k]["samples"] for s in observed for k in labels),
                "median_ms": median(times) if times else None,
                "p95_ms": percentile(times, 95),
                "visible_min": min((x["ms"] for x in good), default=None),
                "margin_min": min((x["margin_ms"] for x in good), default=None),
            }
            if ready and name in doc["preparation"]:
                rows = doc["preparation"][name]["rows"]
                out[name].update(
                    prepare_us=sum(r["cpu_ns"] for r in rows) // 1000,
                    compressed_max=max(r["stored"] for r in rows),
                )
        if ready:
            targets = {
                k: ["poll-one", "poll-ready"] for k in ("echo-one", "echo-ready")
            }
        else:
            targets = {
                f"{arm}-{n}": [f"cold-{n}", f"poll-{n}"]
                for n in (1, 10)
                for arm in run.device.STREAMS
            }
        return {
            "groups": out,
            "checks": {
                key: compare(out, key, controls) for key, controls in targets.items()
            },
            "matched": {
                key: compare(out, key, [key.replace("echo-", "poll-")])
                for key in targets
            }
            if ready
            else {},
        }


if __name__ == "__main__":
    need(len(sys.argv) == 1)
    for improved in (False, True):
        result = grade(read(improved), improved)
        print("prepared" if improved else "initial", result["checks"], flush=True)
