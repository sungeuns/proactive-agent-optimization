"""Audit the six-way, matched coupon display trial without a shop or language model."""

from statistics import median

from tools.lantern_limit_text import parse_limit

from . import lantern_blend as base
from . import lantern_limit_run as exp
from .lantern_blend import exact, fields, lab, number, ordered, require, scale, v

NAME = "results/measured/lantern-limit.json"
PIN = "ca6497eed68ee7f42855c42f0493a291965abe418911567b432213e887fbd348"
MODES = ("rules", "model", "hybrid", "marker", "fixed", "live")
ALL = tuple(range(51, 71))
RACES = {"corrected", "oldtag", "silent"}


PILOT = "results/measured/lantern-limit-pilot.json"
PILOT_PIN = "a1485cc5e8c9a689c1cb178e0113080ca22e4d9e54c5385b02696ee4058dbab8"


def load(*, pilot=False):
    p = lab.ROOT / (PILOT if pilot else NAME)
    require(v.e.sha(p) == (PILOT_PIN if pilot else PIN), "Different limit evidence")
    doc = lab.read(p)
    require(lab.h.lab.canonical(doc) == p.read_bytes(), "Noncanonical archive")
    return doc


def setup(doc, pilot):
    hashes = exp.sources()
    if pilot:
        hashes["optional/lantern_limit_run.py"] = (
            "34c37ba9421fb79ec63e1807a69626a32cec927e5cf4bee79bb7bd00c025c183"
        )
    fields(
        doc,
        "writer sources setup versions catalog pages vary rows orders requests guests warm withheld",
    )
    require(
        doc["writer"] == "limit" and doc["sources"] == hashes and exp.MODES == MODES,
        "Unknown experiment",
    )
    response(doc["warm"])
    # The exact same fixture, cart and catalog as the prior 20-item study.
    projection = {k: val for k, val in doc.items() if k not in ("warm", "withheld")}
    projection.update(writer="blend", sources=base.exp.sources())
    return base.setup(projection)


def response(pair):
    require(
        type(pair) is list and len(pair) == 2 and number(pair[1]) > 0, "Model timing"
    )
    return {"two": 2, "all": 0, "unsure": None}[pair[0]]


def publication(source, mode, texts, index, flaw):
    actual = source["limit"]
    visible = 2 if flaw == "priorpage" and mode != "live" else actual
    body = texts[visible][index]
    attr = 2 - visible if flaw in ("oldtag", "priortag") else visible
    if mode in ("fixed", "live"):
        body = "할인 적용은 최대 2개" if visible else "대상 전부 할인"
    mark = f' data-ow-limit="{attr}"' if mode == "marker" else ""
    header = v.published(source, "html")[0].splitlines()[:4]
    lines = [*header, f"<p{mark}>{body}</p>", "<ul>"]
    for pid, sku, cost in source["items"]:
        lines.append(f"<li>{pid} {sku} {cost}원 대상</li>")
    return "\n".join([*lines, "</ul>", ""]), body, attr if mode == "marker" else visible


def page_read(entry, page, html, last):
    fields(entry, "cache cpu data finish n path start us wire")
    fields(entry["data"], "id slug link status content")
    fields(entry["data"]["content"], "protected rendered")
    live = page.slug == "ow-return"
    end = v.base.public(entry, page, html, last, dynamic=live)
    require(
        (live or entry["cache"] is None)
        and entry["us"] < (end - entry["start"] + 1) * 1000,
        "Public observation drift",
    )
    return end


def interpretation(log, mode, text, stated):
    answer = stated
    if mode in ("rules", "hybrid"):
        answer = parse_limit(text)
    if mode == "model" or (mode == "hybrid" and answer is None):
        [item] = log["model"]
        answer = response(item)
        require(
            item[1] <= log["finish"] - log["reads"][0]["finish"] + 1,
            "Inconsistent inference cost",
        )
    else:
        exact(log["model"], [])
    exact(log["caps"], [] if answer is None else [answer])
    return answer


def phase(row, k, enroll, case, texts, pages, last, pilot):
    kind, _, left, _, right, better = case
    source = row["before" if enroll else "after"]
    log = row["baseline" if enroll else "arms"][k]
    idx = left if enroll else right
    prior = row["baseline"][k]
    active = enroll or prior["status"] == "enrolled"
    access = active and (enroll or kind != "withdraw")
    page = pages[int(k == "live")]
    saves = iter(log["saves"])
    if active and k != "live":
        last = v.save(next(saves), page, k, last)
    end = ordered(log, last)
    last = log["start"]
    reads = iter(log["reads"])
    ticks = 0
    cap = None
    if access:
        html, text, stated = publication(
            source,
            k,
            texts,
            idx,
            kind if enroll and (pilot or kind.startswith("prior")) else None,
        )
        last = page_read(next(reads), page, html, last)
        cap = interpretation(log, k, text, stated)
    else:
        exact([log["model"], log["caps"]], [[], []])
    # For both budgets a candidate needs a transition from 2 to 0.
    # The invoice independently constrains the actual current charge.
    eligible = not enroll and access and prior["caps"] == [2] and cap == 0
    race = eligible and kind in RACES
    fields(
        log,
        "start finish reads saves model carts caps consent status candidate state repeat"
        + (" change final" if race else ""),
    )
    candidate = None
    if not active:
        status = "inactive"
    elif not access:
        ticks, status = 1, "revoked"
    elif cap is None:
        ticks, status = 1, "abstained" if enroll else "unverified"
    elif enroll:
        ticks, status = 4, "enrolled"
    elif not eligible:
        ticks, status = 4, "unchanged"
    else:
        [cart] = log["carts"]
        rank = base.best((ALL, 0), 302700 if better else 297700)
        last, net = scale.invoice(cart, source, base.RANKS[rank], last)
        compare = html
        if race:
            last = base.coupon(
                log["change"], source["items"], (ALL, 2), last, original=source
            )
            if kind != "silent" and k != "live":
                last = v.save(next(saves), page, k, last)
            if kind != "silent" or k == "live":
                compare = publication(log["change"], k, texts, left, kind)[0]
        if kind == "during":
            ticks, status = 6, "revoked"
        elif net != (302700 if better else 297700):
            ticks, status = 6, "unverified"
        else:
            last = page_read(next(reads), page, compare, last)
            if html != compare:
                ticks, status = 7, "unverified"
            else:
                ticks, status = 10, "ready"
                candidate = base.candidate(source, rank)
    if not eligible:
        exact(log["carts"], [])
    require(not list(reads) and not list(saves), "Unaccounted publication or read")
    revoked = int(status == "revoked")
    exact(log["consent"], [True] * (ticks - revoked) + [False] * revoked)
    exact([log["status"], log["candidate"]], [status, candidate])
    require(
        last <= end
        and end - log["start"] <= 5000
        and end + 600 <= source["end"] * 1000,
        "Late result",
    )
    if status in ("inactive", "abstained"):
        exact([log["state"], log["repeat"]], [None, None])
    else:
        tick = number(log["state"][2])
        terminal = {"enrolled": "active", "ready": "spent", "revoked": "revoked"}.get(
            status, "closed"
        )
        exact(log["state"], [int(enroll), int(not enroll), tick, terminal])
        exact(log["repeat"], None if enroll else terminal)
        if not access:
            exact(tick, prior["state"][2])
        else:
            require(log["start"] <= tick <= end, "Bad tick")
            if status in ("enrolled", "ready", "unchanged"):
                require(last <= tick, "Early commit")
    if race:
        end = base.probe(log["final"], log["change"], (ALL, 2), 297700, end)
    return end


def trial(i, row, case, texts, pages, items, seen, last, pilot):
    fields(
        row,
        "kind start before order baseline initial after actual arms restored lanes closed drop",
    )
    for key in ("baseline", "arms", "lanes"):
        fields(row[key], " ".join(MODES))
    order = MODES[i % 6 :] + MODES[: i % 6]
    kind, old, _, new, _, better = case
    exact([row["kind"], row["order"]], [kind, list(order)])
    budget = 302700 if better else 297700
    before, after = row["before"], row["after"]
    last = base.coupon(before, items, (ALL, old), last, seen=seen)
    require(last <= number(row["start"]), "Enrollment order")
    last = row["start"]
    for k in order:
        last = phase(row, k, True, case, texts, pages, last, pilot)
    last = base.probe(row["initial"], before, (ALL, old), budget, last)
    last = base.coupon(after, items, (ALL, new), last, original=before)
    last = base.probe(row["actual"], after, (ALL, new), budget, last)
    restored = iter(row["restored"])
    controls = 2
    for k in order:
        last = phase(row, k, False, case, texts, pages, last, pilot)
        if "change" in row["arms"][k]:
            controls += 1
            if k != order[-1]:
                last = base.coupon(
                    next(restored), items, (ALL, new), last, original=before
                )
    require(not list(restored), "Extra reset")
    closed = number(row["closed"])
    require(last <= closed < 1000 * before["end"], "Display clock drift")
    then = base.best((ALL, old), budget)
    now = base.best((ALL, new), budget)
    opportunity = (
        now is not None
        and ((then is not None and now < then) if better else then is None)
        and kind not in (*RACES, "withdraw", "during")
    )
    require(opportunity == (kind == "release"), "Mislabelled trial")
    expected = base.candidate(after, now) if opportunity else None
    arms = {}
    active = []
    for k in MODES:
        a = row["arms"][k]
        logs = (row["baseline"][k], a)
        lane = row["lanes"][k]
        result = v.display(
            lane,
            last,
            1000 * before["end"],
            closed,
            a["candidate"],
            a["candidate"] == expected,
        )
        if a["candidate"]:
            active.append(lane)
        reads = [p for part in logs for p in part["reads"]]
        calls = [call for part in logs for call in part["model"]]
        elapsed = a["finish"] - a["start"]
        arms[k] = {
            **result,
            "decision": a["status"],
            "requests": len(reads) + 2 * len(a["carts"]),
            "carts": len(a["carts"]),
            "wire": sum(p["wire"] for p in reads + a["carts"]),
            "model": len(calls),
            "model_ms": sum(item[1] for item in calls),
            "elapsed": elapsed,
            "within": bool(
                expected and expected == a["candidate"] and elapsed + 600 <= 1000
            ),
        }
    for lane in active:
        require(last <= lane["send"], "Reversed dispatch")
        last = lane["send"]
    for frames in zip(*(lane["samples"] for lane in active), strict=True):
        for moment, _ in frames:
            require(last <= moment, "Reversed frames")
            last = moment
    return scale.control(row["drop"], "drop", closed), {
        "kind": kind,
        "expected": expected,
        "arms": arms,
        "controls": controls,
    }


def check(doc, *, pilot=False):
    try:
        pages, items, last = setup(doc, pilot)
        seen = set()
        texts = exp.inputs()
        results = []
        extra = doc["withheld"]
        require(
            type(extra) is dict and len(exp.cases()) == len(doc["rows"]) == 43,
            "Trial count",
        )
        for i, (row, case) in enumerate(zip(doc["rows"], exp.cases(), strict=True)):
            last, out = trial(i, row, case, texts, pages, items, seen, last, pilot)
            results.append(out)
        exact(
            sorted(extra),
            sorted(
                str(i)
                for i, r in enumerate(doc["rows"][:16])
                if r["arms"]["model"]["status"] == "inactive"
            ),
        )
        for val in extra.values():
            response(val)
        controls = sum(r["controls"] for r in results)
        arms = [a for r in results for a in r["arms"].values()]
        require(
            number(doc["guests"]) == controls + sum(a["carts"] for a in arms)
            and number(doc["requests"])
            == 3 + 2 * controls + sum(a["requests"] for a in arms),
            "Traffic accounting",
        )
        return results
    except (
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        StopIteration,
        AttributeError,
        OverflowError,
    ) as exc:
        raise RuntimeError("Malformed limit evidence") from exc


def main():
    doc = load()
    rows = check(doc)
    for k in MODES:
        a = [r["arms"][k] for r in rows]
        print(
            k,
            "first, better, 1s modelled, false/20, stress/7",
            sum(c["success"] for c in a[:16:2]),
            sum(c["success"] for c in a[1:16:2]),
            sum(c["within"] for c in a[:16]),
            sum(c["stale"] for c in a[16:36]),
            sum(c["stale"] for c in a[36:]),
            "release median ms",
            median(c["elapsed"] for c in a[:16] if c["decision"] != "inactive"),
            {
                key: sum(c[key] for c in a)
                for key in (
                    "wire",
                    "model",
                    "model_ms",
                    "requests",
                    "carts",
                    "different",
                )
            },
        )
    print({k: doc[k] for k in ("orders", "guests", "requests")})


if __name__ == "__main__":
    main()
