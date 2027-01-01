"""Replay frozen FirstBadge extraction records. No installed agents or network needed."""

import json
import re
from collections import Counter
from pathlib import Path

from . import catch_renew_firstbadge_extract_auto as plugin
from . import catch_renew_firstbadge_extract_live as lab

FROZEN = lab.ROOT / "results/measured/catch-renew-firstbadge-extract.json"
REPORT = lab.ROOT / "results/catch-renew-firstbadge-extract.json"
PIN = "1a462c336d7e8fa29a79269bb30dd75b65a8bb85984a561e992c7032392b87c0"
AUTO = FROZEN.with_name("catch-renew-firstbadge-extract-auto.json")
AUTO_PIN = "999df0137d5c9e4d026fef545300eca3eef2312dcad91a4f894b1f4f0b3fd9c9"
STORES = {"again": "fb-0CIDPYM2KCpRiYvB", "same": "fb-Qopz0bTdJFi7DxtZ"}
ROLLED = (106000, 103000, 109000, 119000, 105000)
MARK = re.compile(r"상품 OW-D(?![A-Za-z0-9_-])")
AMOUNT = r"([1-9][0-9]{0,2}(?:,[0-9]{3}){0,4})원"


def visible(lines, window=(1, 3)):
    """The frozen SKU, currency and window are part of the query. Amounts are unknown."""
    found = [(line, m.start()) for line in lines for m in MARK.finditer(line)]
    if len(found) != 1:
        return None
    line, start = found[0]
    # The native short description is joined directly to the preceding sentence.
    if start and line[start - 1] != ".":
        return None
    first, last = window
    pattern = rf"상품 OW-D · 공개 가격 {first}~{last}회 \(과거순\) "
    match = re.fullmatch(
        pattern + " → ".join([AMOUNT] * (last - first + 1)), line[start:]
    )
    if match:
        return tuple(int(x.replace(",", "")) for x in match.groups())
    return None


def distinct(pairs):
    if len(pairs) != len(dict(pairs)):
        raise ValueError("duplicate field")
    return dict(pairs)


def attribute(nodes, store="demo", window=(1, 3)):
    """Return the target history and its actual label, or withhold on ambiguity."""
    target = None
    for raw, label in nodes:
        try:
            obj = json.loads(raw, object_pairs_hook=distinct)
        except ValueError:
            return None
        if type(obj) is not dict or type(obj.get("sku")) is not str:
            return None
        if obj["sku"] != "OW-D":
            continue
        if target or set(obj) != {
            "store",
            "sku",
            "currency",
            "first",
            "last",
            "prices",
        }:
            return None
        if obj["store"] != store or obj["currency"] != "KRW":
            return None
        if type(obj["first"]) is not int or type(obj["last"]) is not int:
            return None
        prices = obj["prices"]
        if (obj["first"], obj["last"]) != window or type(prices) is not list:
            return None
        if len(prices) != window[1] - window[0] + 1 or not all(
            type(x) is int and x > 0 for x in prices
        ):
            return None
        target = (tuple(prices), label)
    return target


def check_excerpt(item):
    lab.need(re.fullmatch("[0-9a-f]{64}", item["sha"]))
    lab.need(type(item["containsCurrent"]) is bool)
    lab.need(0 < item["length"] and sum(map(len, item["lines"])) <= item["length"])


def verify_page(page):
    dom = page["dom"]
    lab.need(page["bytes"] > 0 and re.fullmatch("[0-9a-f]{64}", page["source"]))
    check_excerpt(dom)
    lab.need(dom["sha"] == page["protected"])
    expected = [(m, cap) for m in lab.MODES for cap in lab.CAPS]
    lab.need([(f["mode"], f["limit"]) for f in page["fetch"]] == expected)
    for obs in page["fetch"]:
        lab.need(obs["gets"] == 1 and obs["extractor"] == "readability")
        first, saved = obs["text"], obs["saved"]
        check_excerpt(first)
        lab.need(first["length"] < obs["length"] <= (obs["limit"] or 50000))
        lab.need(obs["truncated"] is (saved is not None))
        if obs["limit"] is None:
            lab.need(not saved)
            full = first
        if saved:
            lab.need(saved == full and saved["length"] > first["length"])
            lab.need(len(obs["reads"]) == 1 and obs["reads"][0] >= saved["length"])
        else:
            lab.need(first == full and not obs["reads"])


def score(page, truth, current, store="demo", window=(1, 3)):
    verify_page(page)
    result = Counter()
    for obs in page["fetch"]:
        result["fetch"] += 1
        result["cut"] += obs["truncated"]
        result["token105"] += obs["text"]["containsCurrent"]
        for key, view in [
            ("first", obs["text"]),
            ("recovered", obs["saved"] or obs["text"]),
        ]:
            seen = visible(view["lines"], window)
            result[key] += seen is not None and seen == truth
            result[key + "Wrong"] += seen is not None and seen != truth
            result[key + "Multiple"] += (
                sum(len(MARK.findall(line)) for line in view["lines"]) > 1
            )
    dom = page["dom"]
    text = visible(dom["lines"], window)
    node = attribute(dom["nodes"], store, window)
    agrees = bool(node and node[0] == text == visible([node[1]], window))
    result["browser"] += 1
    result["domToken105"] += dom["containsCurrent"]
    result["visible"] += text is not None and text == truth
    result["visibleWrong"] += text is not None and text != truth
    result["attribute"] += bool(node and node[0] == truth)
    result["agrees"] += agrees
    result["agreesAndCurrent"] += agrees and text[-1] == current
    return result


def summarize(data):
    lab.need(data["sources"] == lab.sources())
    lab.need(data["openclaw"] == lab.skill_openclaw.VERSION)
    lab.need(
        data["hermes"] == lab.hermes_times.COMMIT
        and data["harness"] == lab.hermes_times.HARNESS
    )
    pages = data["pages"]
    names = [f"native/{n}" for n in lab.NATIVE]
    for state in lab.STATES:
        names.extend(
            f"{state}/{layout}/{form}" for form in lab.FORMS for layout in lab.LAYOUTS
        )
        names.extend(f"{state}/extra/{case}" for case in lab.EXTRA)
    lab.need([p["name"] for p in pages] == names)
    totals = Counter()
    groups = {}
    for page in pages:
        state, name = page["name"].split("/", 1)
        if state == "native":
            state = "again" if name == "again" else "same"
            name = page["name"]
        truth = (
            None
            if name in {"native/plain", "extra/other"} or name.endswith("/plain")
            else (105000, lab.PRICE[state], 105000)
        )
        scores = score(page, truth, 135000 if name == "native/stale" else 105000)
        totals.update(scores)
        groups.setdefault(name, Counter()).update(scores)
    return {
        "captureSHA256": PIN,
        "replaySHA256": lab.sha(Path(__file__).read_bytes()),
        "versions": {
            k: data[k] for k in ("hermes", "harness", "browser", "openclaw", "node")
        },
        "distinctHTML": len({p["source"] for p in pages}),
        "totals": totals,
        "groups": groups,
    }


def add_plugin(summary, data):
    lab.need(data["sources"] == plugin.sources())
    lab.need(all(data[k] == v for k, v in summary["versions"].items()))
    pages = data["pages"]
    names = [
        f"{state}/{case}"
        for state in lab.STATES
        for case in plugin.CASES + plugin.EDITS
    ]
    lab.need([p["name"] for p in pages] == names)
    groups = {}
    for page in pages:
        state, case = page["name"].split("/")
        price = lab.PRICE[state]
        truth = (105000, price, 105000)
        window = (1, 3)
        if case == "rolled":
            window, truth = (4, 8), ROLLED
        if case in {"before", "override", "disabled"}:
            truth = None
            lab.need(not page["dom"]["lines"] and not page["dom"]["nodes"])
            lab.need(not any((f["saved"] or f["text"])["lines"] for f in page["fetch"]))
        stats = score(
            page, truth, 135000 if case == "override" else 105000, STORES[state], window
        )
        groups.setdefault(case, Counter()).update(stats)
        summary["totals"].update(stats)
    summary["plugin"] = groups
    summary["pluginCaptureSHA256"] = AUTO_PIN


def frozen(path, pin):
    raw = path.read_bytes()
    lab.need(lab.sha(raw) == pin)
    return json.loads(raw, object_pairs_hook=distinct)


def replay():
    manual = frozen(FROZEN, PIN)
    auto = frozen(AUTO, AUTO_PIN)
    combined = summarize(manual)
    add_plugin(combined, auto)
    combined["distinctHTML"] = len(
        {p["source"] for p in manual["pages"] + auto["pages"]}
    )
    return combined


def verify():
    expected = replay()
    lab.need(json.loads(REPORT.read_bytes(), object_pairs_hook=distinct) == expected)
    return expected


if __name__ == "__main__":
    stats = verify()["totals"]
    print(
        f"Verified {stats['fetch']} fetches, {stats['cut']} saved reads and {stats['browser']} browser checks."
    )
