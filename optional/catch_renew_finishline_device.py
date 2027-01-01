"""Read sampled Linux notification glyphs and audit the fixed private experiment."""

import hashlib
import itertools
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "catch-renew-finishline-device"
OUT = ROOT / "results/measured" / (NAME + ".json")
METHODS = ("one", "six", "compact", "fixed", "thin")
SCENES = ("burst", "long", "two", "stream", "revoke", "late", "again")
EXTENDED = (*SCENES, "tight")
LIMITS = {"one": 1, "six": 6, "thin": 12}
HOLD = 1150
REPS = 3


def need(ok):
    if not ok:
        raise ValueError("Invalid private desktop evidence")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def scenario(scene):
    """Each key is a new watch episode, even if the price is unchanged."""
    rows = {}
    for k in range(12):
        start = 100
        end = 1500 if scene == "tight" else 1900
        if scene == "long":
            end = 2900
        if scene == "stream":
            start += 90 * k
            end = 2400
        if scene == "two" and k >= 6:
            start = 600
        if scene == "late" and k >= 6:
            start = 1150
        if scene == "again":
            start, end = (100, 1600) if k < 6 else (1800, 3300)
        revoke = 550 if scene in ("revoke", "tight") and k in (1, 5) else None
        rows[k] = (k % 6 if scene == "again" else k, start, end, revoke)
    return rows


def lane(index, rep, method):
    j = METHODS.index(method)
    return (index + rep + j) % 4 if j < 4 else 4 + (index + rep) % 2


class Dispatch:
    """Explicit application queue. Dunst never has to choose which item waits."""

    def __init__(self, scene, method):
        self.rows = scenario(scene)
        self.method = method
        self.events = sorted(
            (t, k)
            for k, (_, a, _, _) in self.rows.items()
            for t in (a, a + 130, *([700] if scene in ("revoke", "tight") else []))
        )
        self.asked = set()
        self.waiting = []
        self.open = {}
        self.page = []

    def step(self, t):
        due = []
        while self.events and self.events[0][0] <= t:
            _, k = self.events.pop(0)
            due.append(k)
            if k not in self.asked:
                self.asked.add(k)
                self.waiting.append(k)

        def available(k):
            _, _, end, withdraw = self.rows[k]
            return end - 100 > t and (withdraw is None or t < withdraw)

        self.waiting = [
            k for k in self.waiting if available(k) and self.rows[k][2] - t >= HOLD
        ]
        emitted = []
        if self.method in LIMITS:
            n = LIMITS[self.method]
            for k in list(self.open):
                if not available(k) or (
                    len(self.open) + len(self.waiting) > n and t - self.open[k] >= HOLD
                ):
                    emitted.append([k, []])
                    del self.open[k]
            while self.waiting and len(self.open) < n:
                k = self.waiting.pop(0)
                self.open[k] = t
                emitted.append([k, [self.rows[k][0]]])
        else:
            before = self.page[:]
            self.page = [
                k if k is not None and available(k) else None for k in self.page
            ]
            if self.method == "compact":
                self.page = [k for k in self.page if k is not None]
            if not any(k is not None for k in self.page):
                self.page = []
            self.page.extend(self.waiting)
            self.waiting = []
            if self.page != before:
                emitted.append(
                    [-1, [24 if k is None else self.rows[k][0] for k in self.page]]
                )
        return due, emitted


def layout_key(v):
    need(type(v) is str and len(v) == 64 and set(v) <= set("0123456789abcdef"))
    return v


def decode(rows, lookup):
    out = []
    prev = -1
    for y, bottom, key in rows:
        need(prev < y <= bottom < 500)
        prev = bottom
        out.append((lookup.get(layout_key(key), -1), y))
    return out


def reference(doc):
    cal = doc["calibration"]
    controls = cal["controls"]
    need(len(controls) == 27 and controls[0] == controls[-1])
    keys = {}
    for i, styles in enumerate(controls[:-1]):
        need([len(rows) for rows in styles] == [12, 6, 12])
        for rows in styles:
            decode(rows, {})
            for y, z, key in rows:
                need(i == 24 or z - y >= 15)
                need(keys.setdefault(key, i) == i)
    lookup = {layout_key(k): decode(r, keys) for k, r in doc["images"].items()}
    need(lookup[cal["blank"]] == [])
    lookup["slow"] = [(-1, -1)]
    return lookup, decode(cal["oversize"], keys)


def schedule(group, line):
    ticks = group["ticks"]
    stop = group["end"]
    scene = group["scene"]
    trial = Dispatch(scene, line["method"])
    logs = iter(line["events"])
    refs = {}
    send = replace = closes = 0
    for t, upper in zip(ticks, ticks[1:] + [stop], strict=True):
        need(0 <= t < upper)
        due, wants = trial.step(t)
        if not (wants or due):
            continue
        when, keys, moves = next(logs)
        need(when == t and keys == due and [m[:2] for m in moves] == wants)
        last = t
        for k, rows, a, b, prev, new in moves:
            need(last <= a <= b <= upper and prev == refs.get(k, 0))
            last = b
            if rows:
                need(new > 0)
                if prev:
                    need(new == prev)
                    replace += 1
                else:
                    need(new not in refs.values())
                send += 1
                refs[k] = new
            else:
                need(new == 0 and refs.pop(k) == prev and prev > 0)
                closes += 1
    need(not refs and next(logs, None) is None and not trial.events)
    return [send, replace, closes]


def lengths(times, stationary):
    """Run interval, split on missing samples and gaps >100 ms."""
    lengths = []
    before = None
    for t, y in times:
        if y is None:
            before = None
        else:
            if before is None or t - before[0] > 100 or (stationary and y != before[1]):
                lengths.append([t, t])
            else:
                lengths[-1][1] = t
            before = (t, y)
    return [b - a for a, b in lengths]


def inspect_series(scene, frames):
    rows = scenario(scene)
    samples = [[] for _ in rows]
    late = stale = bad = unknown = dupes = 0
    for t, card in frames:
        current = {}
        if any(k == -1 for k, y in card):
            unknown += 1
        for sku, y in card:
            if sku in (-1, 24):
                continue
            hits = [
                (k, cancel)
                for k, (product, start, end, cancel) in rows.items()
                if product == sku and start <= t < end
            ]
            if not hits:
                bad += 1
                continue
            k, cancel = hits[0]
            if cancel is not None and t >= cancel:
                late = max(late, t - cancel)
                stale += int(t - cancel >= 100)
                continue
            if k in current:
                dupes += 1
                current[k] = None
            else:
                current[k] = y
        for k in rows:
            samples[k].append((t, current.get(k)))
    counts = []
    cleared = 0
    for stationary in (True, False):
        totals = []
        for k, (_, _, _, cancel) in rows.items():
            if cancel is None:
                bands = lengths(samples[k], stationary)
                valid = sum(x >= 1000 for x in bands)
                totals.append(valid)
                if stationary and valid == 1:
                    last = max(t for t, y in samples[k] if y is not None)
                    sku, _, end, _ = rows[k]
                    cleared += int(
                        any(
                            last < t < end
                            and all(key not in (-1, sku) for key, _ in card)
                            for t, card in frames
                        )
                    )
        counts.append([totals.count(1), sum(n > 1 for n in totals)])
    return {
        "eligible": len(totals),
        "anchored": counts[0][0],
        "content": counts[1][0],
        "cleared": cleared,
        "extra_runs": counts[1][1],
        "duplicates": dupes,
        "revoked_lag": late,
        "stale": stale,
        "wrong": bad,
        "unclear": unknown,
        "observed": len(frames),
    }


def unpack_parallel(doc):
    need(
        doc["parallel"]
        == sha(
            (
                ROOT / "optional/catch_renew_finishline_device_parallel_live.py"
            ).read_bytes()
        )
    )
    workers = doc["workers"]
    need(len(workers) == 6)
    w = workers[0]
    controls = []
    images = {}
    groups = {}
    for i, worker in enumerate(workers):
        need(
            worker["slot"] == i
            and worker["version"] == w["version"]
            and worker["blank"] == w["blank"]
        )
        refs = worker["controls"]
        need(len(refs) == 27 and refs == workers[(0, 1, 0, 1, 4, 4)[i]]["controls"])
        if i in (0, 1, 4):
            controls.append(refs)
        for key, rows in worker["images"].items():
            need(images.setdefault(key, rows) == rows)
        for group in worker["groups"]:
            need(len(group["lanes"]) == 1)
            line = group["lanes"][0]
            key = group["rep"], group["scene"], line["method"]
            need(line["screen"] == i and key not in groups)
            groups[key] = group
    need(len(groups) == REPS * len(EXTENDED) * len(METHODS))
    lookup, _ = reference(
        {
            "calibration": {
                "controls": [list(x) for x in zip(*controls, strict=True)],
                "oversize": [],
                "blank": w["blank"],
            },
            "images": images,
        }
    )
    return w["version"], lookup, groups


def inspect_line(line, group, lookup):
    scene = group["scene"]
    stop = max(x[2] for x in scenario(scene).values()) + 180
    ticks = group["ticks"]
    need(ticks[0] < 100 and ticks[-1] < stop <= group["end"])
    sent, refresh, closed = schedule(group, line)
    frames = [(t, lookup[h]) for h, times in line["spans"] for t in times]
    need(not frames[0][1] and not frames[-1][1])
    for (t, _), a, b in zip(frames, ticks, ticks[1:] + [group["end"]], strict=True):
        need(a <= t < b)
    gap = max(t1 - t0 for (t0, _), (t1, _) in itertools.pairwise(frames))
    out = inspect_series(scene, frames)
    out.update(send=sent, replaced=refresh, close=closed, gap=gap)
    return out


def audit(doc, parallel=False):
    need(doc["source"] == sha((ROOT / "optional/native_display.py").read_bytes()))
    need(
        doc["renderer"]
        == sha((ROOT / "optional/catch_renew_finishline_device_live.py").read_bytes())
    )
    clip = []
    if parallel:
        scenes = EXTENDED
        version, lookup, parts = unpack_parallel(doc)
    else:
        scenes = SCENES
        version = doc["version"]
        lookup, clip = reference(doc)
        need(len(doc["groups"]) == REPS * len(scenes))
    totals = {name: {} for name in METHODS}
    extra = {name: {} for name in METHODS}
    by_case = {name: [] for name in scenes}
    for rep in range(REPS):
        for idx, scene in enumerate(scenes):
            per = []
            for m, name in enumerate(METHODS):
                if parallel:
                    group = parts[rep, scene, name]
                    line = group["lanes"][0]
                else:
                    group = doc["groups"][rep * len(scenes) + idx]
                    need((group["rep"], group["scene"]) == (rep, scene))
                    need([x["method"] for x in group["lanes"]] == list(METHODS))
                    line = group["lanes"][m]
                need(line["screen"] == lane(idx, rep, name))
                out = inspect_line(line, group, lookup)
                acc = (extra if scene == "tight" else totals)[name]
                for key, v in out.items():
                    if key in ("gap", "revoked_lag"):
                        acc[key] = max(acc.get(key, 0), v)
                    else:
                        acc[key] = acc.get(key, 0) + v
                per.append(
                    [
                        out[k]
                        for k in ("anchored", "content", "send", "unclear", "cleared")
                    ]
                )
            by_case[scene].append(per)
    return {
        "version": version,
        "clip": [k for k, _ in clip],
        "totals": totals,
        "extra": extra,
        "scenes": by_case,
    }


PARALLEL = OUT.with_name(NAME + "-parallel.json")
PLAN = ROOT / "research" / (NAME + "-plan.ko.md")
CONTROL = ROOT / "research" / (NAME + "-control.ko.md")
SECOND = ROOT / "research" / (NAME + "-parallel-plan.ko.md")
PINS = {
    OUT: "e35da759fbffd59379da7f3bfd979387e64e8712720d8ec4320095f86054fa6a",
    PARALLEL: "e5ae278caaeea408b461127ed1d9fe30bd0955559c9403352ce960e9c8009297",
    PLAN: "7afc9601b59f4d597fa4431184a16ac8aa36cecf22030f36ae151f4e82ee8a14",
    CONTROL: "a8469b3316edc9c641064aa2dc0593880fc21db3a9ec2734aa02522bfd3b5609",
    SECOND: "0272ccd28e64d254c1e1cbc921837116f0f3c274fd8b7c5759d7bbd3b20cb616",
}


def verified():
    need(all(sha(f.read_bytes()) == expected for f, expected in PINS.items()))
    return {
        "shared": audit(json.loads(OUT.read_bytes())),
        "parallel": audit(json.loads(PARALLEL.read_bytes()), True),
    }


if __name__ == "__main__":
    print(json.dumps(verified(), separators=(",", ":")))
