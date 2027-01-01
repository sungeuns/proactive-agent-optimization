"""Check the actual deadline, cart, worker, markup and sampled pixels separately."""

import base64
import hashlib
import json
import zlib
from collections import Counter
from pathlib import Path

from tools import offerwatch_renew_bell as api

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/catch-renew-bell.json"
PIN = "ac639eb3febfc955f80812e7cfc8cc56e978e410ec21a09fcd7677e110ca548e"
PLAN = "2e15589151d7c058ea3bc8dc7a93ee5664e0c5fd984d088213b19c3f2db70389"
need = api.require
KEYS = api.NAMES


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def pack(x):
    return api.encode(x).encode("ascii")


def inputs():
    names = [
        "optional/catch_renew_bell.php",
        "optional/catch_renew_bell_run.sh",
        "optional/native_display.py",
        "tools/offerwatch_renew_bell.py",
        "research/catch-renew-bell-plan.ko.md",
        *[
            "optional/catch_renew_" + k + ".py"
            for k in (
                "command_live",
                "bell_live",
                "bell_agent",
                "wake_live",
                "cart_wire",
                "native_wire",
                "quote_wire",
                "shelf_live",
            )
        ],
        "optional/catch_renew_native.php",
    ]
    result = {k: sha((ROOT / k).read_bytes()) for k in names}
    need(result["research/catch-renew-bell-plan.ko.md"] == PLAN)
    return result


AGAIN = OUT.with_name("catch-renew-bell-repeat.json")
REPEAT = "c63b29470d771fa102492930fcd648e26c99b01ec7f0a152533490feafa94d5c"


def provenance(repeat):
    current = inputs()
    if repeat:
        plan = ROOT / "research/catch-renew-bell-repeat-plan.ko.md"
        digest = sha(plan.read_bytes())
        need(
            digest == "cb0c65196086ce3962498b906ab1f0c68f043ed63a9e9d387e5dc4747053e575"
        )
        current[plan.relative_to(ROOT).as_posix()] = digest
    else:
        current["optional/catch_renew_bell_agent.py"] = sha(
            (ROOT / "research/catch-renew-bell-agent.first.txt").read_bytes()
        )
    return current


def capture(base, probe=None):
    data = {
        "inputs": provenance(probe is None),
        "probe": json.loads((probe / "trial.json").read_bytes()) if probe else None,
        "main": json.loads((base / "trial.json").read_bytes()),
        "pixels": {},
    }
    for i in (0, 1, 17, 21):
        for name in api.AGENTS:
            raw = (base / f"{i}-{name}.bgra").read_bytes()
            need(len(raw) == 620 * 170 * 4)
            need(sha(raw) == data["main"]["cases"][i][13][name][1][-1][0])
            data["pixels"][sha(raw)] = base64.b64encode(zlib.compress(raw, 9)).decode()
    return data


def eligible(index):
    need(0 <= index < 24)
    if index < 16:
        return [KEYS[(index * 5 + 3) % 16]]
    length = (4, 8, 12, 16, 0, 16, 4, 4)[index - 16]
    return sorted([KEYS[(k * 7 + 5) % 16] for k in range(length)], reverse=True)


def snapshot(j, until, since, phases):
    first, intermediate, applied, observed, after = phases
    original = eligible(j)
    need(applied[2] == observed[2] and until + 1000 <= after[0] <= after[1])
    need(len({r[3] for r in observed[2]}) == 1)
    need(
        since
        <= first[0]
        <= first[1]
        < intermediate[0]
        <= intermediate[1]
        < applied[0]
        <= applied[1]
        < observed[0]
        <= observed[1]
        < until
    )
    rows = []
    for n, (sku, r, m, d, e) in enumerate(
        zip(KEYS, first[2], intermediate[2], observed[2], after[2], strict=True)
    ):
        price = 95000 - 100 * n
        need(sku == r[0] == m[0] == d[0] == e[0])
        if j == 21:
            need(r[1:5] == [120000, False, 0, 0] and first[0] <= r[5] <= first[1])
        else:
            need(
                r[1:3] == [price, True]
                and r[3] < since
                and r[4] == until
                and 0 <= r[5] < since
            )
        if sku in original:
            need(
                m[1:5] == [120000, False, 0, 0]
                and intermediate[0] <= m[5] <= intermediate[1]
                and m[6] == 120000
            )
        else:
            need(m == r)
        need(
            d[1:3] == [price, True]
            and d[3] < applied[1]
            and d[4] == until
            and d[5:] == m[5:]
        )
        need(e[1:3] == [120000, False] and e[3:] == d[3:])
        rows.append([sku, price, until, *m[5:]])
    return rows


def verify_case(c, ref, blank, run, repeat=False):
    (
        j,
        due,
        end,
        since,
        armed,
        first,
        mid,
        applied,
        observed,
        release,
        trace,
        record,
        quotes,
        frames,
        after,
        post,
    ) = c
    actual = eligible(j)
    rows = snapshot(j, end, since, (first, mid, applied, observed, after))
    need(end == (due + 4900) // 1000 * 1000 and observed[1] <= armed <= due)
    begin, at, picks, reads = record
    need(
        run[2:] == ["ok", False]
        and due <= run[0] <= begin <= at <= sum(run[:2])
        and at < end
    )
    if repeat and j == 22:
        need(trace == [] and reads == {})
    else:
        need(len(trace) == 4 and set(reads) == set(api.MODES))
    need(release == end - 650 if j == 23 else observed[1] <= release <= armed)
    need(set(picks) == set(api.AGENTS))
    for k, (url, a, b, n) in enumerate(trace):
        lane = api.MODES[(j + k) % 4]
        need(url == "/" + lane)
        start, stop, length = reads[lane]
        need(begin <= start <= a <= b <= stop <= at and release <= b)
        body = api.document(rows, lane)
        need(len(body) == n == length)
        decoded = api.parse(body, at)
        need(api.choose(decoded, since, at, j != 22) == picks[lane])
        if lane == "plain":
            need(
                api.choose(decoded, since, at, j != 22, [r[1] for r in mid[2]])
                == picks["visit"]
            )
    on = j < 22
    need((end - at >= 1400) == (j != 23))
    score = {}
    expect = {m for m, p in picks.items() if p}
    need(set(frames) == set(quotes) == expect)
    for name in api.AGENTS:
        expected = (
            ([KEYS[-1]] if name in ("plain", "linked") else actual[:1]) if on else []
        )
        need(picks[name] == expected)
        if not expected:
            score[name] = ["hold", None, 0, 0, 0]
            continue
        sku = expected[0]
        item, a, b, t, unit, fee, total = quotes[name]
        need(
            item == sku
            and at <= a <= b <= t < end
            and unit == rows[KEYS.index(sku)][1]
            and fee == 4000
            and unit + fee == total <= 100000
        )
        sent, samples, clear, last = frames[name]
        need(
            t <= sent <= end - 1400
            and clear <= last < end
            and last >= end - 130
            and samples
        )
        base, wrongsku, wrongtotal = ref[sku]
        need(len({base, wrongsku, wrongtotal, blank}) == 4)
        full = 0
        changed = 0
        previous = sent
        for key, start, stop, count, gap in samples:
            need(
                previous <= start <= stop < clear
                and count > 0
                and 0 <= gap <= stop - start
            )
            need(stop - start <= gap * (count - 1))
            need(key in (base, blank))
            if key == base and stop - start > full:
                full = stop - start
                changed = start
            previous = stop
        outcome = ("right" if sku in actual else "other") if full >= 1000 else "short"
        score[name] = [
            outcome,
            sku,
            full,
            end - changed if changed else 0,
            max(r[4] for r in samples),
        ]
    k, a, b, t, *amounts = post
    need(
        k == KEYS[(5 * j + 3) % 16]
        and after[1] <= a <= b <= t
        and amounts == [120000, 0, 120000]
    )
    return score


def audit(doc, repeat=False):
    need(doc["inputs"] == provenance(repeat))
    d = doc["main"]
    need(d["versions"]["woocommerce"] == "11.4.1" and d["openclaw"] == "2026.12.12")
    need(d["before"] == d["after"] == 0 and len(d["cases"]) == len(d["runs"]) == 24)
    need(d["schedule"]["everyMs"] == 11500 and set(d["references"]) == set(KEYS))
    need(len({r[0] for r in d["references"].values()}) == 16)
    scores = []
    pixels = set()
    for i, (c, run) in enumerate(zip(d["cases"], sorted(d["runs"]), strict=True)):
        need(i == c[0] and c[1] == d["schedule"]["anchorMs"] + (i + 1) * 11500)
        if i:
            need(c[3] > d["cases"][i - 1][15][3])
        scores.append(verify_case(c, d["references"], d["blank"], run, repeat))
        if i in (0, 1, 17, 21):
            for item in c[13].values():
                pixels.add(item[1][-1][0])
    need(d["requests"] == 1 + 24 + sum(len(c[12]) for c in d["cases"]))
    need(pixels == set(doc["pixels"]))
    for digest, encoded in doc["pixels"].items():
        raw = zlib.decompress(base64.b64decode(encoded, validate=True))
        need(len(raw) == 620 * 170 * 4 and sha(raw) == digest)
    probe = doc["probe"]
    if repeat:
        need(probe is None)
        return scores
    need(
        [c[0] for c in probe["cases"]] == [0, 23]
        and probe["before"] == probe["after"] == 0
    )
    need(all(f[1][-1][2] - f[1][-1][1] < 1000 for f in probe["cases"][0][13].values()))
    return scores


def read(repeat=False):
    raw = (AGAIN if repeat else OUT).read_bytes()
    need(sha(raw) == (REPEAT if repeat else PIN))
    return json.loads(raw)


def compare():
    first = read()
    rerun = read(True)
    a, b = audit(first), audit(rerun, True)
    need(first["main"]["schedule"] != rerun["main"]["schedule"])
    for before, after in zip(a, b, strict=True):
        need(all(before[k][:2] == after[k][:2] for k in api.AGENTS))
    partial = OUT.with_name("catch-renew-bell-interrupted.json").read_bytes()
    need(
        sha(partial)
        == "9df48ef14ad0ee521eb74733493a83ff85ad353f9e2df368f1ebd458ed1ab7e6"
    )
    incomplete = json.loads(partial)
    need(incomplete["exit"] == 137 and incomplete["runs"] is None)
    need([c[0] for c in incomplete["cases"]] == list(range(10)))
    return [sum(len(c[10]) for c in d["main"]["cases"]) for d in (first, rerun)]


def summarize(rows):
    return {m: dict(Counter(r[m][0] for r in rows)) for m in api.AGENTS}


if __name__ == "__main__":
    data = read()
    scores = audit(data)
    print(summarize(scores[:16]), summarize(scores[16:]), data["main"]["requests"])
    print("Two completed trials, public document requests", compare())
