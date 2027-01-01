"""Isolated repeated OpenClaw web_fetch and conditional HTTP against full seller exports."""

import argparse
import hashlib
import json
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from optional import lead_agent, skill_openclaw
from optional.placement import private_copy
from optional.return_agent import check, compact
from tools import board, lead_reader

ROOT = lead_agent.board_replay.ROOT
WORKER = Path(__file__).with_suffix(".cjs")
REPORT = ROOT / "results/revisit-agent.json"
SELLER = ROOT / "tools/lead.js"
SOURCE = ROOT / "results/revisit-woo.json"
FRAMES = (
    (0, "before"),
    (85, "sale"),
    (150, "shipping"),
    (255, "before_again"),
    (410, "sale_again"),
    (475, "shipping_again"),
    (615, "before_again"),
    (210, "fee"),  # Separate hidden-fee control during the first shipping discount.
)
# Align the public timestamp while keeping sale_again inside its recorded sale.
SECOND = json.loads(SOURCE.read_bytes())["phases"]["sale_again"]["copy"]["at"]
START = (
    (SECOND - next(t for t, name in FRAMES if name == "sale_again") + 899) // 900
) * 900
IDS = tuple(range(10, 15))
KINDS = ("table", "html", "json")
CAP = 100000
SHA = lead_agent.sha
CALLS = tuple(range(0, 1201, 60))
REVALIDATE = "no-cache, max-age=0, must-revalidate"
SOURCE_FILES = ("web-fetch-Be4KeoHy.mjs", "web-shared-I--zbgzN.mjs")


def contents():
    phases = json.loads(SOURCE.read_bytes())["phases"]
    frames = []
    for t, phase in FRAMES:
        at = START + t
        snapshot = phases[phase]["copy"]
        truth = {}
        rows = []
        for i in IDS:
            c = snapshot["items"][str(i)]
            check(
                c == phases[phase]["checks"][str(i)]["row"]
                and c["total"] == c["shipping"] + c["unit"] + c["fee"],
                "Unbound cart",
            )
            truth[i] = c["total"]
            rows.append([i, c["sku"], c["unit"], c["shipping"], at + 900])
        data = {
            "shop": lead_agent.ORIGIN,
            "mode": "first",
            "current": snapshot["csv"],
            "at": datetime.fromtimestamp(at, timezone(timedelta(hours=9))).strftime(
                "%Y-%m-%d %H:%M:%S"
            ),
            "fee": str(snapshot["cost"]),
            "free": "100000",
            "approved": "\n".join(f"{i} {sku}" for i, sku, *_ in rows),
        }
        doc = {
            "format": board.VERSION,
            "origin": data["shop"],
            "read": at,
            "rows": rows,
        }
        case = {"value": doc, "prior": {r[0]: r for r in rows}}
        table = lead_agent.page("table_changes", case)["body"]
        frames.append({"input": data, "table": table, "value": doc, "truth": truth})
    return frames


def frame(t, fee=False):
    if fee and 210 <= t < 255:
        return len(FRAMES) - 1
    return max(i for i, (start, _) in enumerate(FRAMES[:-1]) if t >= start)


def plans():
    result = {}
    for kind in KINDS:

        def add(
            name,
            *,
            kind=kind,
            ttl=None,
            bucket=None,
            times=CALLS,
            policy=REVALIDATE,
            action=None,
            freeze=False,
            delay=0,
        ):
            key = kind + "_" + name
            path = "/" + key + "/prices." + ("json" if kind == "json" else "html")
            calls = []
            for t in times:
                path_at = path + (f"?slot={(START + t) // bucket}" if bucket else "")
                method = action.get(t) if isinstance(action, dict) else action
                f = 0 if freeze else frame(max(0, t - delay), name == "fee")
                calls.append({"at": t, "path": path_at, "action": method, "frame": f})
            result[key] = {"kind": kind, "calls": calls, "policy": policy}
            if ttl is not None:
                result[key]["ttl"] = ttl

        add("fixed", policy=None)
        add("no_store", policy="no-store")
        add("revalidate")
        add("late", times=CALLS[2:])
        add("off", ttl=0)
        add("ttl1", ttl=1)
        add("half", bucket=30, times=range(0, 1201, 30))
        add("short", bucket=45, times=range(0, 1201, 45))
        add("etag_short", action="http", times=range(0, 1201, 45))
        add("minute", bucket=60)
        add("two", bucket=120, times=CALLS[::2])
        add("three", bucket=180, times=CALLS[::3])
        add("five", bucket=300, times=CALLS[::5])
        add("repeat_five", bucket=300)
        add("etag", action="http")
        add("etag_two", action="http", times=CALLS[::2])
        add("stalled", bucket=60, freeze=True)
        add("lag", bucket=60, delay=120)
        add("fee", bucket=60)
        add("mixed", times=(120, 300, 301), action={300: "off"})
        add(
            "restart",
            times=(120, 180, 300, 301, 1019, 1020),
            action={300: "new", 301: "fork"},
        )
    return result


def measure():
    lab = private_copy(skill_openclaw)
    with tempfile.TemporaryDirectory() as temp:
        lab.SKILL = Path(temp).resolve()
        lab.WORKER = WORKER
        lab.FILES = ("inputs.json", "lead.js")
        (lab.SKILL / "lead.js").write_bytes(SELLER.read_bytes())
        inp = {"arms": plans(), "frames": contents(), "start": START}
        (lab.SKILL / "inputs.json").write_text(compact(inp))
        result = lab.measure()
        dist = lab.installed("openclaw").parent / "dist"
        result["chunks"] = {
            k: hashlib.sha256((dist / k).read_bytes()).hexdigest() for k in SOURCE_FILES
        }
        return result


def versions(frames, kind):
    """Exact raw and extracted texts, regenerated without saving a second copy."""
    values = []
    for f in frames:
        doc = f["value"]
        case = {"value": doc, "prior": {r[0]: r for r in doc["rows"]}}
        raw = {
            "table": f["table"],
            "html": board.visible(doc).decode(),
            "json": board.encode(doc).decode(),
        }[kind]
        text = lead_agent.reconstruction(
            "table_changes" if kind == "table" else kind, case, "markdown"
        )
        check(
            list(lead_agent.parse_rows(text, kind)) == doc["rows"], "Partial extraction"
        )
        values.append((raw, text))
    return values


def identify(arm, trace, variants):
    """Verify the cache behavior separately from scoring the tool's actual result."""
    cache = {}
    received = []
    validator = None
    for call, row in zip(arm["calls"], trace, strict=True):
        now, url, source, action = (call[k] for k in ("at", "path", "frame", "action"))
        status, conditional, size, cached, extractor, chars, digest = row
        direct = action == "http"
        obs = [
            i
            for i, pair in enumerate(variants)
            if SHA(pair[0 if direct else 1]) == digest
        ]
        check(len(obs) == 1, "Unknown response")
        seen = obs[0]
        received.append((now, seen))
        raw, text = variants[seen]
        check(size == (len(raw.encode()) if status == 200 else 0), "Size mismatch")
        if direct:
            check(
                status == (304 if source == validator else 200)
                and conditional == (validator is not None)
                and not cached
                and extractor == "http"
                and not chars
                and seen == source,
                "HTTP validator",
            )
            validator = source
            continue
        ttl = arm.get("ttl", 15) * 60
        shared = action not in ("off", "fork")
        hit = bool(shared and url in cache and now - cache[url][0] < ttl)
        check(
            not conditional
            and cached == hit
            and status == (0 if hit else 200)
            and seen == (cache[url][1] if hit else source),
            "Cache behavior",
        )
        if not hit and shared and ttl:
            cache[url] = (now, seen)
        expected = {"table": "readability", "html": "raw-html", "json": "json"}[
            arm["kind"]
        ]
        check(
            chars == len(text) + 313 and extractor == expected, "Incomplete extraction"
        )
    return received


WATCH = (10, 11)


def episodes(frames, fee):
    result = []
    for key in WATCH:
        begin = None
        for t in sorted({t for t, _ in FRAMES}):
            active = frames[frame(t, fee)]["truth"][key] <= CAP
            if active and begin is None:
                begin = t
            if not active and begin is not None:
                result.append((key, begin, t))
                begin = None
    return result


def decisions(readings, frames, fee=False):
    """Local re-entry needs a newer above-limit observation. Errors never rearm."""
    auth = {
        "origin": lead_agent.ORIGIN,
        "until": START + 1300,
        "watch": [
            [r[0], r[1], CAP] for r in frames[0]["value"]["rows"] if r[0] in WATCH
        ],
    }
    active = set()
    last = -1
    windows = episodes(frames, fee)
    first = [None] * len(windows)
    errors = wrong = unneeded = outdated = held = blind = duplicates = exact = 0
    appeared = {}
    same = 0
    for now, seen in readings:
        f = frames[seen]
        doc = f["value"]
        actual = frames[frame(now, fee)]["truth"]
        outdated += seen != frame(now, fee)
        if START + now >= doc["read"] + 900:
            held += 1
            continue
        chosen = lead_reader.select(board.encode(doc), auth, START + now)
        check(not chosen["missing"], "Missing watch")
        amounts = {i: p + ship for i, sku, p, ship, end in chosen["needs_cart"]}
        for key, price in amounts.items():
            if price != actual[key]:
                if actual[key] > CAP:
                    errors += 1
                else:
                    wrong += 1
            else:
                exact += 1
                index = next(
                    j
                    for j, (k, s, e) in enumerate(windows)
                    if k == key and s <= now < e
                )
                duplicates += index in appeared
                same += appeared.get(index) == price
                appeared[index] = price
        blind += len(amounts)
        if last >= doc["read"]:
            continue
        last = doc["read"]
        for key in amounts.keys() - active:
            if amounts[key] != actual[key]:
                unneeded += 1
                continue
            index = next(
                j for j, (k, s, e) in enumerate(windows) if k == key and s <= now < e
            )
            check(first[index] is None, "Repeated decision")
            first[index] = now
        active = set(amounts)
    delays = [t - s if t is not None else None for t, (_, s, e) in zip(first, windows)]
    cushion = sum(t is not None and e - t >= 60 for t, (_, s, e) in zip(first, windows))
    return {
        "old": outdated,
        "expired": held,
        "blind": blind,
        "blind_exact": exact,
        "blind_above": errors,
        "blind_amount": wrong,
        "blind_repeat": duplicates,
        "same": same,
        "unnecessary": unneeded,
        "delays": delays,
        "found": len(first) - first.count(None),
        "with_60s": cushion,
    }


def phases(windows, period):
    """Separate modeled sensitivity, ideal receipt at every poll, no network delay."""
    four = early = 0
    for shift in range(period):
        active = set()
        received = []
        for t in range(shift, 1201, period):
            low = {i: k for k, (i, s, e) in enumerate(windows) if s <= t < e}
            for i in low.keys() - active:
                received.append(windows[low[i]][2] - t)
            active = set(low)
        if len(received) == len(windows):
            four += 1
            early += min(received) >= 60
    return {"offsets": period, "all": four, "with_60s": early}


def report(capture):
    frames = contents()
    arms = plans()
    raw = capture["log"]
    check(
        set(arms) == set(raw) and set(capture["chunks"]) == set(SOURCE_FILES),
        "Missing run",
    )
    variants = {k: versions(frames, k) for k in KINDS}
    check(
        capture["source"]
        == [{k: SHA(variants[k][i][0]) for k in KINDS} for i in range(len(frames))],
        "Unexpected seller output",
    )
    results = {}
    for name, arm in arms.items():
        trace = raw[name]
        received = identify(arm, trace, variants[arm["kind"]])
        results[name] = {
            "visits": len(trace),
            "tool": sum(x[4] != "http" for x in trace),
            "gets": sum(bool(x[0]) for x in trace),
            "unchanged": sum(x[0] == 304 for x in trace),
            "body": sum(x[2] for x in trace),
            "chars": sum(x[5] for x in trace),
            "observed": [i for t, i in received],
            **decisions(received, frames, name.endswith("_fee")),
        }
    windows = episodes(frames, False)
    return {
        "capture": capture,
        "results": results,
        "windows": [[s, e] for i, s, e in windows],
        "phases": {str(p): phases(windows, p) for p in (30, 45, 60, 120, 180, 300)},
        "version": skill_openclaw.VERSION,
        "sources": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (SOURCE, WORKER, SELLER)
        },
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        data = report(measure())
        REPORT.write_text(compact(data) + "\n")
    else:
        data = json.loads(REPORT.read_bytes())
        check(report(data["capture"]) == data, "Result drift")
    print("Verified", sum(a["visits"] for a in data["results"].values()), "visits")


if __name__ == "__main__":
    main()
