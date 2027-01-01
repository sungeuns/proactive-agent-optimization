"""Audit synthetic public HTTP bytes against independent device-side predictions."""

import base64
import gzip
import json
from pathlib import Path

from .catch_renew_roster_kit import guarded
from .catch_renew_roster_python import ROUNDS, exact, need, sha, unique

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
STEM = "catch-renew-crossing-host"
PATH = ROOT / "results/measured" / (STEM + ".json")
PLAN = ROOT / "research" / (STEM + "-plan.ko.md")
LIVE = HERE / "catch_renew_crossing_host_live.py"
HELPER = HERE / "catch_renew_roster_python_live.py"
PIN = "63b029d40a0277b122c7964f7e0b7445bc75fefb88691c491e407a1362b94ab8"
ARMS = ("current", "partial-tag", "whole-tag", "always")
EDIT = ("anchor", "high", "gap", "full")
STEPS = ("anchor", "gap", "full", "idle", "revoked", "evicted", "expired")
HEADER = "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms"


def corpus(at):
    single = {v: [] for v in (1, 2, 3)}
    # Independent per-series facts, in KRW, plus identical observation times.
    for key, prices in {
        "A": (99000, 100001, 100000),
        "B": (100001, 100000, 100000),
        "C": (99000, 100001, 100000),
        "D": (99000, 100000, 100001),
        "E": (99000, 100000, 100000),
        "F": (99000, 100001, 100000),
    }.items():
        for i in range(16):
            for rev, total in enumerate(prices, 1):
                unit = 95000 if total == 99000 else 96000
                stock = 0 if key == "C" and rev == 2 else 1
                single[rev].append(
                    f"Lab,{key}{i:02},04524,{rev},{at + rev},{unit},{total - unit},{stock},{at + 5000}"
                )
    merged = [x for pair in zip(single[2], single[3], strict=True) for x in pair]
    return {
        k: ("\n".join([HEADER, *lines]) + "\n").encode("ascii")
        for k, lines in zip(EDIT, [*single.values(), merged], strict=True)
    }


def sizes(digits, body_len, code, conditional):
    get = "GET /public.csv HTTP/1.1\r\nHost: 127.0.0.1:" + ("0" * digits) + "\r\n"
    if conditional:
        get += 'If-None-Match: "' + "0" * 64 + '"\r\n'
    status = {304: "304 Not Modified", 200: "200 OK"}[code]
    reply = (
        f'HTTP/1.1 {status}\r\nDate: Thu, 01 Jan 1970 00:00:00 GMT\r\nCache-Control: no-cache\r\nETag: "'
        + "0" * 64
        + '"\r\n'
    )
    if code == 200:
        reply += f"Content-Type: text/csv\r\nContent-Length: {body_len}\r\n"
    return [len(get) + 2, len(reply) + 2 + body_len, body_len]


def check_wire(trial):
    mode, base = trial["mode"], trial["base"]
    data = corpus(base)
    if mode == "current":
        data["full"] = data["gap"]
    digests = {k: sha(raw) for k, raw in data.items()}
    edits = trial["edits"]
    need(len(edits) == 4)
    tags = {}
    previous = base
    for edit, label in zip(edits, EDIT, strict=True):
        t = edit[1]
        need(type(t) is int and previous <= t)
        previous = t
        source = "gap" if mode == "partial-tag" and label == "full" else label
        tag = tags[label] = '"' + digests[source] + '"'
        exact(edit, [label, t, digests[label], tag])
    need(edits[2][1] - edits[1][1] >= 20)
    names = ["anchor", "gap", "full", *(["idle"] * 32), "revoked", "evicted"]
    if mode != "always":
        names.append("refill")
    names.append("expired")
    digits = trial["digits"]
    need(type(digits) is int and 1 <= digits <= 5)
    current = None
    cache = None
    last = base
    groups = {}
    for row, name in zip(trial["wire"], names, strict=True):
        start, done = row[1:3]
        need(type(start) is type(done) is int and last <= start <= done)
        label = name if name in ("anchor", "gap") else "full"
        need(edits[EDIT.index(label)][1] <= start)
        new = tags[label]
        conn = (
            1
            if name == "anchor"
            else 3
            if name == "revoked"
            else 4
            if name in ("evicted", "refill", "expired")
            else 2
        )
        if name == "evicted":
            cache = None
        cond = mode != "always" and name not in ("anchor", "refill")
        code = 304 if cond and new == current else 200
        if code == 200:
            current = new
            cache = digests[label]
        size = len(data[label]) if code == 200 else 0
        exact(row, [name, start, done, conn, code, *sizes(digits, size, code, cond)])
        last = done
        stage = "evicted" if name == "refill" else name
        groups.setdefault(stage, []).append((start, done, cache, code))
    return groups, digests


CODEC = ROOT / "results/measured" / (STEM + "-codec.json")
CODEC_PIN = "9ef9259e1ee9ab10a07a5a790dcb323081a4cd04cfca1cb9606d4884e4e7208d"


def audit(t):
    need(
        set(t)
        == {
            "mode",
            "protocol",
            "base",
            "digits",
            "wire",
            "edits",
            "revoked",
            "evicted",
            "reads",
        }
    )
    groups, digests = check_wire(t)
    base = t["base"]
    need(type(base) is type(t["revoked"]) is type(t["evicted"]) is int)
    since = base
    rows = t["reads"]
    need(len(rows) == len(STEPS))
    edits = t["edits"]
    for i, (r, name) in enumerate(zip(rows, STEPS, strict=True)):
        packet = groups[name]
        need(r["name"] == name and r["mirror"] == packet[-1][2])
        need(set(r) == {"name", "since", "notices", "start", "end", "mirror", "output"})
        need(all(type(r[k]) is int for k in ("since", "start", "end")))
        if name == "gap":
            need(since <= edits[1][1])
        if name == "full":
            need(since <= edits[-1][1] and r["start"] - r["since"] >= 340)
        if name in ("revoked", "evicted"):
            need(since <= t[name] <= packet[0][0])
        need(
            since
            <= packet[0][0]
            <= packet[-1][1]
            <= r["since"]
            <= r["start"]
            <= r["end"]
        )
        if name == "expired":
            need(packet[0][0] >= base + 5000)
        else:
            need(r["end"] < base + 4000)
        prefix = "B" if i not in (0, 6) else ""
        if (
            prefix
            and digests["gap"] != digests["full"]
            and r["mirror"] == digests["full"]
        ):
            prefix = "AB"
        allowed = [
            f"{c}{k:02}"
            for c in prefix
            for k in range(16)
            if not (i >= 4 and c == "B" and k == 0)
        ]
        expected = [
            {"sku": sku, "revision": 3, "total": 100000, "until": base + 5000}
            for sku in allowed
        ]
        exact(
            r["output"], {"status": "check" if expected else "empty", "items": expected}
        )
        events = r["notices"]
        expected_event = name == "expired" or (
            name == "full" and t["mode"] in ("whole-tag", "always")
        )
        need(type(events) is list and len(events) == int(expected_event))
        need(all(type(ts) is int and since <= ts <= r["start"] for ts in events))
        if name == "full":
            need(all(ts >= edits[-1][1] for ts in events))
        if name == "expired":
            need(all(ts >= base + 4000 for ts in events))
        since = r["end"]

    def count(name):
        return len(rows[STEPS.index(name)]["output"]["items"])

    return {
        "get": len(t["wire"]),
        "not_modified": sum(x[4] == 304 for x in t["wire"]),
        "full": count("full"),
        "revoked": count("revoked"),
        "recovered": count("evicted"),
        "expired": count("expired"),
        "notices": [len(x["notices"]) for x in rows],
        "total_bytes": sum(x[5] + x[6] for x in t["wire"]),
        "idle_bytes": sum(x[5] + x[6] for x in t["wire"] if x[0] == "idle"),
    }


def verify_primary(doc):
    exact(
        {k: v for k, v in doc.items() if k != "trials"},
        {
            "python": "3.12.13",
            "sdk": "2.4.1",
            "client": sha(LIVE.read_bytes()),
            "helper": sha(HELPER.read_bytes()),
            "plan": sha(PLAN.read_bytes()),
            "app": sha(guarded()),
        },
    )
    expected = [(p, m) for i, p in enumerate(ROUNDS) for m in ARMS[:: -1 if i else 1]]
    exact([(x["protocol"], x["mode"]) for x in doc["trials"]], expected)
    result = {}
    last = 0
    for t in doc["trials"]:
        need(t["base"] >= last)
        result[t["protocol"] + "/" + t["mode"]] = audit(t)
        last = t["reads"][-1]["end"]
    return result


def response_size(encoding, mode, code, n, port, conditional):
    test = "a" * 66
    date = "Thu, 01 Jan 1970 00:00:00 GMT"
    validator, tag, condition = (
        ("Last-Modified", date, "If-Modified-Since")
        if mode == "time"
        else ("ETag", test, "If-None-Match")
    )
    request = f"GET /public.csv HTTP/1.1\r\nHost: 127.0.0.1:{'0' * port}\r\nAccept-Encoding: {encoding}\r\n"
    if conditional:
        request += f"{condition}: {tag}\r\n"
    status = {200: "200 OK", 304: "304 Not Modified"}[code]
    response = f"HTTP/1.1 {status}\r\nDate: {date}\r\nCache-Control: no-cache\r\nVary: Accept-Encoding\r\n{validator}: {tag}\r\n"
    if code == 200:
        if encoding == "gzip":
            response += "Content-Encoding: gzip\r\n"
        response += f"Content-Type: text/csv\r\nContent-Length: {n}\r\n"
    return [code, len(request) + 2, len(response) + 2 + n, n]


def verify_codec(doc, codec):
    exact(
        {k: v for k, v in codec.items() if k != "results"},
        {
            "reference": PIN,
            "plan": sha(
                (ROOT / "research" / (STEM + "-codec-plan.ko.md")).read_bytes()
            ),
            "probe": sha(
                (HERE / "catch_renew_crossing_host_codec_live.py").read_bytes()
            ),
        },
    )
    cases = [(a, m) for a in ("identity", "gzip") for m in ("time", "tag", "always")]
    stats = {}
    aliases = 0
    for record, trial in zip(codec["results"], doc["trials"], strict=True):
        need(set(record) == {"gzip", "trials"})
        raw = corpus(trial["base"])
        dates = {key: t // 1000 for key, t, *_ in trial["edits"]}
        delay = trial["edits"][-1][1] - trial["edits"][-2][1]
        aliases += sum((ms + delay) // 1000 == 0 for ms in range(1000))
        zipped = {
            k: base64.b64decode(v, validate=True) for k, v in record["gzip"].items()
        }
        need(set(zipped) == {"anchor", "gap", "full"})
        for k, b in zipped.items():
            need(gzip.decompress(b) == raw[k])
        for (encoding, mode), obs in zip(cases, record["trials"], strict=True):
            need(obs["mode"] == mode and obs["encoding"] == encoding)
            need(set(obs) == {"encoding", "mode", "wire", "digits", "last"})
            need(type(obs["digits"]) is int and 1 <= obs["digits"] <= 5)
            total = stats.setdefault(
                encoding + "/" + mode,
                {"gets": 0, "full": 0, "bytes": 0, "idle_bytes": 0, "gap": 0},
            )
            cache = None
            need(len(obs["wire"]) == 35)
            for i, row in enumerate(obs["wire"]):
                key = ("anchor", "gap", "full")[min(i, 2)]
                cond = mode != "always" and i > 0
                reuse = cond and (
                    dates[cache] == dates[key] if mode == "time" else cache == key
                )
                if not reuse:
                    cache = key
                n = 0 if reuse else len((zipped if encoding == "gzip" else raw)[key])
                expected = response_size(
                    encoding, mode, 304 if reuse else 200, n, obs["digits"], cond
                )
                exact(row, [*expected, len(raw[cache])])
                total["gets"] += 1
                total["bytes"] += row[1] + row[2]
                if i >= 3:
                    total["idle_bytes"] += row[1] + row[2]
                if i == 1:
                    total["gap"] += int(cache == "gap")
                if i == 2:
                    total["full"] += int(cache == "full")
            need(obs["last"] == sha(raw[cache]))
    return {"same_second": aliases, "http": stats}


def read(path, pin):
    raw = path.read_bytes()
    need(sha(raw) == pin)
    return json.loads(raw, object_pairs_hook=unique)


def verify():
    primary = read(PATH, PIN)
    codec = read(CODEC, CODEC_PIN)
    return {"main": verify_primary(primary), "replay": verify_codec(primary, codec)}


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2))
