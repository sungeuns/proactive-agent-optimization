"""Offline evidence for four cart readers after the original price promise expires."""

import json
from collections import Counter

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_window_pair_shop as pair
from . import lantern_latch_pulse_gap_window_recheck_shop_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

s, base, prior, p = pair.s, pair.base, pair.prior, run.p
SKU = s.SKUS[0]
FILE = run.FILE
PIN = "17acdfc9a58372868d76dab3fcc4071a2bd902f6788b5d624cf4d80d2e3e851b"
HOLD = {
    "other": "idle",
    "late": "late",
    "revoked": "unavailable",
    "withdraw": "withdrawn",
}
ARMS = ("current_html", "current_json", "pulse_html", "pulse_json")


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(raw == canonical(doc) and digest(raw) == PIN)
    return doc


def evidence(row, prices, earliest):
    """Recover the ledger from checkout observations and Woo save times."""
    tables = []
    t = earliest
    end = 0
    for i, (step, pair_) in enumerate(zip(row["steps"], prices, strict=True)):
        length = 12000 if i == len(prices) - 1 else 5000
        edit, t = pair.audit.edit(step["edit"], t, pair_, length)
        if tables:
            need(tables[-1][0] < edit["at"] < end)
        end = edit["until"]
        board, t = base.carts(step["carts"], edit, t, end)
        tables.append((edit["at"], board))
        if not i:
            exact(sorted(row["enroll"]), sorted(ARMS))
            for k in row["order"]:
                t = prior.observed(row["enroll"][k], t, prior.resume())
    return tables, edit, t


def requests(row, tables, sale, t):
    name = row["case"]
    applied = tables[-1][0]
    raw = row["notice"].encode()
    notice = p.parse(raw)
    exact(raw.decode(), run.release(tables, sale).decode())
    exact(p.digest(notice), row["pin"])
    exact(notice["items"], [s.SKUS[1] if name == "other" else SKU])
    exact(notice["applied"], applied)
    exact(notice["firm"], applied + 5000)
    exact(notice["sale"], sale)
    exact("withdraw" in row, name == "withdraw")
    for field in (
        "remember",
        "requests",
        *(("withdraw",) if name == "withdraw" else ()),
    ):
        exact(sorted(row[field]), sorted(ARMS))
    for arm in row["order"]:
        result = "skipped" if name == "other" else "remembered"
        t = prior.observed(row["remember"][arm], t, {"status": result})
    if name == "withdraw":
        for arm in row["order"]:
            t = prior.observed(row["withdraw"][arm], t, pair.CLOSED)
    returned = row["returned"]
    earliest = sale - 4200 if name == "late" else applied + 5010
    s.clock(t, applied + 5000, earliest, returned, sale - 1)
    for arm in row["order"]:
        first, again = row["requests"][arm]
        want = (
            {"status": HOLD[name]}
            if name in HOLD
            else {
                "status": "refresh",
                "scope": 0,
                "returned_at": returned,
                "until": sale,
            }
        )
        t = prior.observed(first, max(returned, t), want)
        t = prior.observed(again, t, want if name in HOLD else {"status": "consumed"})
    for field in ("confirmed", "at", "review", "carts", "first", "retry"):
        exact(field in row, name not in HOLD)
    return t


def packet(log, arm, tables, at, sale, t):
    first, body, last = log["call"]
    s.clock(t, first, last, sale - 1)
    wire = body.encode()
    got = run.http.decode(wire, arm)
    exact(run.http.render(got, arm).decode(), body)
    # Carts, rather than the publisher's own comparison code, are the oracle.
    path = tables if arm.startswith("pulse") else [tables[0], tables[-1]]
    exact(run.decode(arm, got, tables[0], tables[-1][0]), path)
    counts = log["counts"]
    exact(
        sorted(counts),
        sorted(
            (
                "requests",
                "cached",
                "request_bytes",
                "response_headers",
                "gzip_bytes",
                "total_bytes",
            )
        ),
    )
    need(all(type(n) is int and n >= 0 for n in counts.values()))
    exact(counts["requests"], 1)
    exact(counts["cached"], 0)
    parts = [counts[key] for key in ("gzip_bytes", "request_bytes", "response_headers")]
    need(min(parts) > 0 and sum(parts) == counts["total_bytes"])
    # X-Revision is the common application clock. Only current-price fixtures
    # use an ETag. Include this difference when reporting transfer costs.
    media = "text/html" if arm.endswith("html") else "application/json"
    headers = ["HTTP/1.1 200 OK", f"X-Revision: {tables[-1][0]}"]
    if arm.startswith("current"):
        headers.append(f'ETag: "{digest(wire)}"')
    headers.extend(
        [
            f"Content-Type: {media}",
            "Content-Encoding: gzip",
            f"Content-Length: {parts[0]}",
        ]
    )
    exact(parts[2], len(("\r\n".join(headers) + "\r\n\r\n").encode()))
    info = {"at": at, "firm": min(at + 5000, sale), "pin": log["pin"]}
    prior.public(
        path,
        info
        | {
            "sale": sale,
            "current": run.paired.paths.encode("current_html", path[-1][1]).decode(),
            "resume": log["snapshot"],
        },
        sale,
    )
    origin = prior.crossing(path, 100000)
    state = pair.expected_view(info, origin, path[-1][1][SKU], None)
    t = prior.observed(log["receive"], last, state)
    return t, info, origin


def attempt(row, arm, stage, state, t, ids):
    name = row["case"]
    first = stage == "first"
    log = row[stage][arm]
    quote = row["carts"][SKU][1]
    info = state["info"]
    start, answer, end = log["submit"]
    roles = ["primary", "backup"] if name == "direct" else ["backup"]
    if not first:
        roles = ["backup"] if name == "direct" else ["primary"]
    exact(log["roles"], roles)
    s.clock(t, start, end, quote["at"] + 1599)
    cutoff = min(quote["at"] + 1600, info["firm"] - 3630)
    expected = bool(first and state["origin"])
    status = (
        ("uncertain" if name == "ambiguous" else "accepted") if expected else "empty"
    )
    exact(answer, {"status": status, "route": roles[0] if expected else None})
    exact(len(log["notify"]), int(expected))
    inputs = {
        k: {"online": k in roles, "authorized": True} for k in ("primary", "backup")
    }
    pair.checks(log, inputs, start, end, status)
    if expected:
        call = log["notify"][0]
        number = call["id"]
        token = (row["screens"][arm]["screen"], number)
        need(type(number) is int and 0 < number < 2**32 and token not in ids)
        ids.add(token)
        s.clock(start, call["start"], call["at"], end)
        need(call["at"] < cutoff)
        exact(
            call,
            {
                "id": number,
                "start": call["start"],
                "at": call["at"],
                "ack": name != "ambiguous",
                "role": roles[0],
                "origin": state["origin"],
                "cutoff": cutoff,
                "key": f"{SKU}={quote['total']}",
            },
        )
        state.update(call=call, outcome=status)
    view = pair.expected_view(
        info, state["origin"], quote["total"], state.get("outcome")
    )
    return prior.observed(log["after"], end, view)


def check_reads(row, tables, edit, t, ids):
    sale = edit["until"]
    _, t = base.carts(row["confirmed"], edit, t, sale)
    at = row["at"]
    s.clock(t, at, sale - 1)
    states = {}
    for k in ("review", "first", "retry"):
        exact(sorted(row[k]), sorted(ARMS))
    t = at
    for arm in row["order"]:
        log = row["review"][arm]
        t, info, origin = packet(log, arm, tables, at, sale, t)
        states[arm] = {"info": info, "origin": origin}
    for group in ("current", "pulse"):
        exact(states[group + "_html"], states[group + "_json"])
    _, t = base.carts(row["carts"], edit, t, sale)
    for stage in ("first", "retry"):
        if stage == "retry":
            t += 100
        for arm in row["order"]:
            t = attempt(row, arm, stage, states[arm], t, ids)
    return states, max(t, min(at + 5000, sale) + 10)


def screen_result(row, arm, state, tables, start, stop, idx):
    panel = row["screens"][arm]
    exact(panel["screen"], (ARMS.index(arm) + idx) % 4)
    samples = panel["samples"]
    s.clock(start, samples[0][0], samples[0][2], row["steps"][0]["edit"][0])
    s.clock(stop, samples[-1][0], samples[-1][2])
    first = row["first"][arm]["submit"][0] if state else row["returned"]
    retry = row["retry"][arm]["submit"][0] if state else first
    spans, gap, unknown = s.periods(samples, first, retry, tables[-1][1])
    exact(spans[s.SKUS[1]], [])
    call = state.get("call")
    exact(len(spans[SKU]), int(bool(call)))
    result = {
        "frames": len(samples),
        "gap_ms": gap,
        "unknown": unknown,
        "ms": 0,
        "role": None,
    }
    if call:
        (span,) = spans[SKU]
        need(not span["wrong"] and not span["shared"])
        firm = state["info"]["firm"]
        s.clock(call["start"], span["first"], span["cleared"], firm - 1)
        result.update(
            ms=span["ms"],
            role=call["role"],
            outcome=state["outcome"],
            after_return_ms=span["first"] - row["returned"],
            after_read_ms=span["first"] - row["at"],
            slack_ms=firm - span["cleared"],
        )
    return result


def paired(cases):
    eligible = {k for k, v in cases.items() if v["eligible"]}
    wins = {
        arm: {name for name in eligible if cases[name]["screens"][arm]["ms"] >= 3000}
        for arm in ARMS
    }
    out = {}
    for key, a, b in (
        ("html", "current_html", "pulse_html"),
        ("json", "current_json", "pulse_json"),
        ("current", "current_html", "current_json"),
        ("pulse", "pulse_html", "pulse_json"),
    ):
        first, second = wins[a], wins[b]
        out[key] = {
            "first": a,
            "second": b,
            "both": sorted(first & second),
            "first_only": sorted(first - second),
            "second_only": sorted(second - first),
            "neither": sorted(eligible - first - second),
        }
    return out


def grade(doc):
    exact(doc["sources"], run.sources())
    exact(run.ARMS, ARMS)
    exact(doc["before"], doc["after"])
    exact(sorted(doc["before"]), ["orders", "sessions"])
    exact(doc["before"]["orders"], 0)
    exact(len(doc["templates"]), 4)
    for template in doc["templates"]:
        exact(sorted(template.values()), sorted([*run.old.PANELS, "blank"]))
        need(all(len(k) == 64 and bytes.fromhex(k).hex() == k for k in template))
    methods = {arm: Counter() for arm in ARMS}
    cases = {}
    ids = set()
    earliest = gap = carts = notice_bytes = 0
    for idx, (row, (name, prices)) in enumerate(
        zip(doc["cases"], run.CASES, strict=True)
    ):
        exact(row["case"], name)
        exact(row["order"], ARMS[idx % 4 :] + ARMS[: idx % 4])
        exact(sorted(row["screens"]), sorted(ARMS))
        tables, edit, t = evidence(row, prices, earliest)
        t = requests(row, tables, edit["until"], t)
        count = 2 * len(prices) + 2
        states = {}
        if name not in HOLD:
            states, t = check_reads(row, tables, edit, t, ids)
            count += 4
        rise, t = pair.audit.edit(row["rise"], t, run.base.H, 5000)
        _, stop = base.carts(row["rise_carts"], rise, t, rise["until"])
        eligible = bool(prior.crossing(tables, 100000)) and name != "withdraw"
        output = {}
        for arm, totals in methods.items():
            panel = screen_result(
                row, arm, states.get(arm, {}), tables, earliest, stop, idx
            )
            output[arm] = panel
            gap = max(gap, panel["gap_ms"])
            totals["eligible"] += eligible
            totals["controls"] += not eligible
            totals["timely"] += eligible and panel["ms"] >= 3000
            totals["missed"] += eligible and panel["ms"] < 3000
            totals["unwanted"] += not eligible and panel["role"] is not None
            totals["shown"] += panel["role"] is not None
            totals["primary"] += panel["role"] == "primary"
            totals["backup"] += panel["role"] == "backup"
            totals["accepted"] += panel.get("outcome") == "accepted"
            totals["uncertain"] += panel.get("outcome") == "uncertain"
            totals["frames"] += panel["frames"]
            totals["unknown"] += panel["unknown"]
            if states:
                review = row["review"][arm]
                totals.update(review["counts"])
                totals["body"] += len(review["call"][1].encode())
        carts += count
        notice_bytes += len(row["notice"].encode())
        earliest = max(d["samples"][-1][2] for d in row["screens"].values())
        cases[name] = {"eligible": eligible, "screens": output, "carts": count}
    exact(sum(d["shown"] for d in methods.values()), len(ids))
    return {
        "methods": methods,
        "cases": cases,
        "paired": paired(cases),
        "gap_ms": gap,
        "notice_bytes": notice_bytes,
        "carts": carts,
    }


if __name__ == "__main__":
    print(json.dumps(grade(read()), sort_keys=True))
