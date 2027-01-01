"""Reconcile the matched price experiment without a server, clock or desktop."""

import json
from statistics import median

from . import catch_signal as recorded
from . import catch_signal_audit as ref
from . import catch_span_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

INPUTS = "de54574738ef34adf7d32052c90498263467835ef1588d763cb92f9922eb9647"
PIN = "9e5952198acc77676c2ae1a45408f26b516c8fc358b1aca2587126c33a71ed12"
P = run.proto
clock = ref.clock


def read():
    raw = run.FILE.read_bytes()
    need(digest(raw) == PIN)
    obj = json.loads(raw, object_pairs_hook=P.unique)
    need(canonical(obj) == raw)
    return obj


def sources(w, ids):
    t = w["t"]
    sale = t + (3000 if w["case"] == "short" else 5000)
    raw = []
    for i, (e, (offset, v)) in enumerate(
        zip(w["edits"], run.sequence(w["case"]), strict=True)
    ):
        keep = w["case"] == "fee" and i > 0
        unit, fee = (95000, 7000) if v == "F" else (v * 1000 - 4000, 4000)
        clock(t + offset, e["start"], e["saved"], e["prepared"], sale - 1)
        clock(e["saved"] // 1000, e["observed"], e["prepared"] // 1000)
        if i:
            clock(w["edits"][i - 1]["prepared"], e["start"])
        exact(
            [e[k] for k in ("unit", "fee", "sku", "sale", "keep")],
            [unit, fee, ref.SKU, sale, keep],
        )
        ref.basket(e["cart"], unit, fee, sale, e["saved"], e["prepared"])
        exact(
            e["product"],
            {
                "id": ids[0],
                "sku": ref.SKU,
                "currency": "KRW",
                "minor": 0,
                "stock": True,
                "price": str(unit),
                "regular": "120000",
                "html": ref.markup(unit),
            },
        )
        # A fee edit leaves the original sale interval intact.
        at = w["edits"][0] if keep else e
        tail = f"KR:::{fee} KRW,in_stock,{ref.stamp(e['observed'])}\n"
        expected = [
            f"{ref.HEADER}\n{ref.SKU},WC-{ids[0]},120000 KRW,{unit} KRW,"
            f"{ref.stamp(sec)}/{ref.stamp(sale // 1000)},{tail}"
            f"{ref.PEER},WC-{ids[1]},120000 KRW,,,{tail}"
            for sec in range(at["start"] // 1000, at["saved"] // 1000 + 1)
        ]
        need(e["csv"] in expected)
        if "posted" in e:
            clock(e["prepared"], e["posted"], sale - 1)
        if not raw or raw[-1][1] != unit + fee:
            raw.append([e["saved"], unit + fee])
    return raw


def crossing(rows, cap):
    # The first observation cannot by itself trigger a new watch.
    for i in range(len(rows) - 1, -1, -1):
        if rows[i][1] > cap:
            return rows[i + 1][0] if i + 1 < len(rows) else None
    return None


def projection(rows, posted, mode):
    if mode == "full":
        return rows
    if mode == "pair":
        return rows[-2:]
    if mode == "clock":
        return rows[-1:]
    if mode == "seen":
        return []
    # Independently compute all previous amounts whose *last* occurrence
    # strictly dominates the later values, using the clock of its successor.
    pairs = [
        [rows[i + 1][0], p]
        for i, (_, p) in enumerate(rows[:-1])
        if rows[i + 1][0] > posted - 1370 and p > max(v for _, v in rows[i + 1 :])
    ]
    return pairs[:1] if mode == "peak" else pairs


def expected_view(probe, slot, row, history, kind, mode):
    clock(slot, probe["at"], probe["end"], row["sale"] - 1)
    clock(row["posted"], probe["end"])
    msg = P.decode(probe["body"].encode(), kind, mode, probe["end"])
    expected = {
        "mode": mode,
        "sku": ref.SKU,
        "scope": "KR-63122-1-KRW",
        "v": 1,
        "posted": row["posted"],
        "end": row["sale"],
        "unit": row["unit"],
        "fee": row["fee"],
        "rows": projection(history, row["posted"], mode),
    }
    exact(msg, expected)
    return msg


def validate_device(w, name, raw, frame):
    kind, mode, cap = run.LANES[name]
    t = w["t"]
    first, last = w["edits"][0], w["edits"][-1]
    slot = t + w["lag"]
    log = w["logs"][name]
    a = log["first"]
    posted = t + run.sequence(w["case"])[0][0] + 650
    start = expected_view(a, posted, first, raw[:1], kind, mode)
    clock(a["end"], w["edits"][1]["start"])
    need(start["unit"] + start["fee"] == raw[0][1])
    if w["case"] == "withdraw":
        clock(slot - 600, log["withdraw"], slot)
        need(set(log) == {"first", "withdraw"} and not frame["sends"])
        return
    b = log["last"]
    data = expected_view(b, slot, last, raw, kind, mode)
    rows = data["rows"]
    when = b["end"]
    if mode in ("peak", "bands"):
        evidence = max(
            (at for at, p in rows if at > start["posted"] and p > cap), default=None
        )
    elif mode == "seen":
        evidence = when if raw[0][1] > cap else None
    else:
        evidence = crossing(raw[:1] + [r for r in rows if r[0] > start["posted"]], cap)
    deadline = min(evidence + 5000, data["end"]) if evidence else None
    check = deadline is not None and deadline > when + 3630
    exact(
        log["review"],
        {
            "from_ms": evidence,
            "until_ms": deadline,
            "action": "check" if check else "quiet",
        },
    )
    need(len(frame["sends"]) == int(log.get("identifier") is not None))
    base = {"first", "last", "review"}
    if not check:
        need(set(log) == base)
        return
    base.update(("request", "received", "cart"))
    clock(when, log["request"], log["received"])
    if w["case"] == "cart":
        exact(log["cart"], {"status": "unavailable"})
        need(set(log) == base)
        return
    ref.basket(log["cart"], 95000, 4000, last["sale"], log["request"], log["received"])
    if w["case"] == "delay":
        need(log["cart"]["at"] - log["request"] >= 330)
    if "late" in log:
        need(set(log) == base | {"late"} and log["late"] >= deadline - 3630)
        clock(log["received"], log["late"])
        return
    need(set(log) == base | {"card", "identifier", "done", "reopen"})
    exact(log["reopen"], {"allow": False})
    issue = log["card"]["issued_ms"]
    clock(log["received"], issue, deadline - 3631)
    exact(
        log["card"],
        {
            "sku": ref.SKU,
            "status": "local_card",
            "total": 99000,
            "currency": "KRW",
            "duration_ms": 3500,
            "issued_ms": issue,
            "start_before_ms": deadline - 3630,
            "remove_by_ms": deadline,
        },
    )
    if log["identifier"] is None:
        need(log["done"] >= deadline - 3630)
    else:
        ((begin, identifier, stop),) = frame["sends"]
        need(identifier == log["identifier"] and begin < deadline - 3630)
        clock(issue, begin, stop, log["done"])


def wave(w, case, ids, previous):
    exact([w["case"], w["lag"]], list(case))
    t = w["t"]
    need(t % 1000 == 0)
    raw = sources(w, ids)
    frames = recorded.expand(w["frames"])
    need(set(w["logs"]) == set(w["stats"]) == set(frames) == set(run.LANES))
    scores = {}
    for name, (kind, mode, cap) in run.LANES.items():
        f = frames[name]
        validate_device(w, name, raw, f)
        log = w["logs"][name]
        s = w["stats"][name]
        recorded.money(s)
        delta = {k: n - previous.get(name, {}).get(k, 0) for k, n in s.items()}
        need(all(v >= 0 for v in delta.values()))
        need(s["open"] == s["errors"] == s["bad"] == s["busy"] == 0)
        need(
            delta["check"] == int("cart" in log)
            and delta["revision"] == 1 + int("last" in log)
        )
        origin = crossing(raw, cap)
        end = w["edits"][-1]["sale"]
        cutoff = min(origin + 5000, end) if origin else None
        eligible = (
            w["case"] not in ("withdraw", "cart")
            and cutoff is not None
            and cutoff > t + w["lag"] + 3630
        )
        # Coverage is relative to the observation window even for stale offers.
        # The grade itself always uses the true, cap-specific earlier deadline.
        seen = run.display.grade(f, t, end)
        margin = cutoff - f["clear"] if cutoff and f["clear"] else None
        ontime = (
            eligible
            and seen["timely"]
            and origin <= f["sends"][0][0]
            and margin > 0
            and f["sends"][0][0] + 3630 < cutoff
        )
        shown = seen["shown"]
        scores[name] = {
            "eligible": eligible,
            "timely": ontime,
            "shown": shown,
            "false": not eligible and shown,
            "unresolved": not seen["covered"] or (not shown and bool(f["unknown"])),
            "origin": origin,
            "cutoff": cutoff,
            "margin": margin,
            "delay": f["first"] - t if shown and f["first"] else None,
            "samples": f["samples"],
            "ms": f["ms"],
            "gap": f["gap"],
            "unknown": f["unknown"],
            "wrong": f["wrong"],
            "runs": f["runs"],
            "body": sum(
                len(log[k]["body"].encode()) for k in ("first", "last") if k in log
            ),
            "tls": delta["bytes"],
            "carts": delta["check"],
            "fetched": log.get("last", {}).get("at", t) - t,
            "received": log.get("received", t) - t if "received" in log else None,
            "bound": log.get("review", {}).get("from_ms"),
        }
    return scores


def audit(doc):
    exact(doc["sources"], run.sources())
    need(digest(canonical(doc["sources"])) == INPUTS)
    exact(doc["before"], doc["after"])
    need(
        not doc["before"]["orders"]
        and sorted(doc["templates"].values()) == ["blank", "exact", "wrong"]
    )
    ids = ref.identities(doc["waves"][0]["edits"][0])
    result = []
    prev = {}
    after = 0
    for w, setup in zip(doc["waves"], run.CASES, strict=True):
        need(w["edits"][0]["start"] > after)
        result.append(wave(w, setup, ids, prev))
        after = w["t"] + 5300
        prev = w["stats"]
    return result


def summary(report):
    out = {}
    for kind in ("html", "api"):
        for mode in P.MODES:
            rows = [
                r
                for wave in report
                for label, r in wave.items()
                if run.LANES[label][:2] == (kind, mode)
            ]
            a = {
                k: sum(r[k] for r in rows)
                for k in (
                    "timely",
                    "eligible",
                    "false",
                    "body",
                    "tls",
                    "carts",
                    "unknown",
                    "wrong",
                    "unresolved",
                    "samples",
                )
            }
            correct = [r for r in rows if r["timely"]]
            a["minimum"] = min((r["margin"] for r in correct), default=None)
            a["delay"] = median(r["delay"] for r in correct) if correct else None
            out[kind + "-" + mode] = a
    return out


if __name__ == "__main__":
    for key, row in summary(audit(read())).items():
        print(key, row)
