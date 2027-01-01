"""Replay synthetic publication, selection, guest and native-display evidence."""

import argparse
import json
import re
from collections import Counter
from datetime import datetime
from statistics import median

from tools import lantern_bulletin as b
from tools.lantern_bulletin_agent import fragment

from . import lantern_bulletin_group as groups
from . import lantern_bulletin_woo as woo
from .lantern_bulletin_run import MODES, SKU, TARGET, require, shop
from .lantern_discovery import ROOT, read, sha

PINS = {
    "open-base": "fdbeff54de5c7903c3eef24686d56af04bee45e446304e6284462339cd9a5d8e",
    "open-extra": "9eee0f9fff999a6fa75e173f62da73d323b59739d17fa21136335cdd67fcbea5",
    "last-base": "fd20ea37db1de296b00de59190610dd0a082cd870c73377e7b88fe15b6e9f380",
    "last-extra": "b3bb4ca8949b512d50633318c18ae9e870740bcf9aa7500c5bcbabd3f8a0e247",
    "woo": "11ee093816c15bf60e250eef8bf55f831bc413ef1122b6ede81bdd4534747cfe",
}
FORMS = ("plain", "marker", "json")


def load(key):
    file = ROOT / f"results/measured/lantern-bulletin-{key}.json"
    require(sha(file) == PINS[key], "Unrecognized measurement")
    doc = read(file)
    require(file.read_bytes() == shop.h.lab.canonical(doc), "Noncanonical record")
    return doc


def render(case, code, other, end):
    template = case["html"]
    require(
        bool(other) == ("{other}" in template)
        and b.CODE.fullmatch(code)
        and (other is None or (b.CODE.fullmatch(other) and code != other)),
        "Code pair",
    )
    fields = {"sku": SKU, "code": code, "other": other, "end": end}
    raw = template.format(**fields)
    tag, n = re.subn(
        r"<(td|dd|b|strong|span|em)>\{code\}</\1>",
        r"<\1 data-ow-code>{code}</\1>",
        template,
    )
    require(n == 1, "Code label")
    payload = json.dumps({"sku": SKU, "code": code, "end": end}, separators=(",", ":"))
    return {
        "plain": raw,
        "marker": tag.format(**fields),
        "json": raw + b.JSON + payload + "</script>",
    }


def versions(store):
    require(
        store["versions"]["woocommerce"] == "11.4.1"
        and store["versions"]["wordpress"] == "7.2"
        and store["orders"] == 0,
        "Shop drift",
    )


def woo_sources():
    return {
        p: sha(p)
        for p in (
            woo.PLAN,
            woo.PHP,
            shop.PUBLISHER,
            shop.BASE,
            shop.EXTRA,
            "optional/lantern_bulletin_woo.py",
            "optional/lantern_bulletin_shop.py",
            "optional/woo/fixture.php",
            "optional/woo/bootstrap.php",
            "optional/woo/runtime.py",
            "tools/lantern_bulletin.py",
        )
    }


def roundtrip(doc):
    require(doc["sources"] == woo_sources(), "Woo sources")
    data = doc["measurement"]
    versions(data)
    require(data["filtered"] is True, "No save filter")
    scores = {step: Counter() for step in woo.STEPS}
    for case, row in zip(shop.corpus(), data["rows"], strict=True):
        actual = render(
            case,
            "TEST6532",
            "FAKE3198" if "{other}" in case["html"] else None,
            "2028-02-29 21:30:00 KST",
        )
        require(
            set(row) == set(FORMS)
            and all(
                set(row[x]) == set(woo.STEPS) and row[x]["raw"] == actual[x]
                for x in FORMS
            ),
            "Lost case",
        )
        for step, r in scores.items():
            plain, marker, j = (row[x][step] for x in FORMS)
            require((j == plain) == (step != "raw"), "Unexpected script retention")
            require(
                marker.replace(" data-ow-code>", ">") == plain,
                "Changed visible text",
            )
            r["script"] += int(b.JSON in j)
            r["attribute"] += int("data-ow-code" in marker)
            try:
                d = b.parse(marker, SKU)
            except ValueError:
                r["rejected"] += 1
            else:
                require(d.selected == "TEST6532", "Unexpected selection")
                r["strict"] += 1
            patched = [b.parse(fragment(v), SKU) for v in (plain, marker, j)]
            require(
                len({v.text for v in patched}) == 1
                and patched[1].selected == "TEST6532"
                and patched[0].selected is None
                and patched[2].selected == ("TEST6532" if step == "raw" else None),
                "Unexpected recovery",
            )
            r["adjusted"] += 1
    return scores


def bill(v, template, start, bound):
    require(
        start <= v["start"] < bound
        and v["start"] <= v["finish"]
        and type(v["wire"]) is int
        and v["wire"] > 0,
        "Guest read",
    )
    require(
        v["total"] == template
        and v["http"] == [200, 201, 400 if template is None else 200],
        "Wrong guest result",
    )


def check_case(row, case, kind, mode):
    s = row["seller"]
    require(row["id"] == case["id"] and row["kind"] == kind, "Changed assignment")
    code = s["code"]
    end = s["end"] * 1000
    kst = datetime.fromtimestamp(s["end"], b.KST).strftime("%Y-%m-%d %H:%M:%S KST")
    require(
        s["body"] == render(case, code, s["other"], kst), "Not the same public notice"
    )
    forms = {name: b.parse(txt, SKU) for name, txt in s["body"].items()}
    require(
        len({v.text for v in forms.values()}) == 1
        and all(v.end == s["end"] and v.source == key for key, v in forms.items()),
        "Copy drift",
    )
    grant = row["grant"]
    begin = row["start"]
    require(
        grant["start"]
        <= s["issued"]
        <= row["truth"]["start"]
        <= row["truth"]["finish"]
        <= begin
        < grant["until"]
        and grant["until"] == grant["start"] + 30000,
        "Publication order",
    )
    require(
        grant["allowed"] is (kind != "revoked")
        and grant["zone"] == ("JP" if kind == "shipping" else "KR"),
        "Wrong scope",
    )
    truth = {"denied": None, "shipping": 109200}.get(kind, TARGET)
    bill(row["truth"], truth, s["issued"], end)
    if kind == "expired":
        require(begin >= end, "Unexpired control")
    elif kind == "sale" and mode == "last":
        require(900 <= end - begin <= 1010, "Short window changed")
    else:
        require(8000 < end - begin <= 12000, "Open window changed")
    active = kind not in ("expired", "revoked")
    answer = row["answer"]
    if active:
        require(
            answer in ("A", "B", "N")
            and type(row["inferMs"]) is int
            and row["inferMs"] > 0,
            "Missing model decision",
        )
    else:
        require(
            answer is None and row["inferMs"] is None and not row["bills"],
            "Inactive watch used",
        )
    uses = {}
    require(set(row["lanes"]) == set(MODES), "Missing lane")
    for k, l in row["lanes"].items():
        source = forms.get(k, forms["plain"])
        value = (
            source.choose("merchant" if k in forms else k, answer) if active else None
        )
        require(
            l["choice"] == value and (begin <= l["at"] if active else l["at"] is None),
            "Reader choice changed",
        )
        i = l["bill"]
        if i is not None:
            require(
                value
                and type(i) is int
                and 0 <= i < len(row["bills"])
                and end - l["at"] >= 600,
                "Invalid guest request",
            )
            v = row["bills"][i]
            require(v and v["code"] == value, "Other guest code")
            uses[i] = min(uses.get(i, l["at"]), l["at"])
        if l["send"] is not None:
            require(
                i is not None
                and l["send"] >= row["bills"][i]["finish"]
                and l["send"] <= end - 600
                and row["bills"][i]["total"] == TARGET
                and value == code
                and kind == "sale",
                "Wrong notification",
            )
        require(
            type(l["ms"]) is int
            and l["ms"] >= 0
            and type(l["different"]) is bool
            and (not l["different"] or l["send"] is not None),
            "Invalid frame metadata",
        )
        if l["first"] is not None:
            require(
                l["send"] is not None
                and l["send"] <= l["first"]
                and l["first"] + l["ms"] < end,
                "Expired display counted",
            )
        else:
            require(l["ms"] == 0, "Unobserved duration")
    for i, v in enumerate(row["bills"]):
        if v is None:
            require(i not in uses, "Skipped quote used")
            continue
        require(i in uses and v["code"] in forms["plain"].codes, "Unbound read")
        bill(v, truth if v["code"] == code else None, uses[i], end)


def check(key, doc):
    if key == "woo":
        return roundtrip(doc)
    require(doc["sources"] == groups.sources() and doc["group"] == key, "Source drift")
    store = doc["measurement"]
    versions(store)
    require(store["mode"] == key.split("-")[0], "Changed delay")
    total = 2
    seen = set()
    for row, (case, kind) in zip(store["rows"], groups.pairs(key), strict=True):
        check_case(row, case, kind, store["mode"])
        code = row["seller"]["code"]
        require(code not in seen, "Repeated code")
        seen.add(code)
        total += 2 + 2 * sum(v is not None for v in row["bills"])
    require(total == store["requests"], "Lost guest")
    return scores(store["rows"])


def scores(rows):
    valid = [r for r in rows if r["kind"] == "sale"]
    stats = {}
    for k in MODES:
        hits = []
        selected = wrong = bills = uncertain = 0
        for r in valid:
            l = r["lanes"][k]
            selected += l["choice"] == r["seller"]["code"]
            wrong += bool(l["choice"] and l["choice"] != r["seller"]["code"])
            bills += l["bill"] is not None
            if l["ms"] >= 500:
                hits.append(l["first"] - r["start"])
                uncertain += int(l["different"])
        stats[k] = {
            "selected": selected,
            "wrong": wrong,
            "checked": bills,
            "hit": len(hits),
            "strict": len(hits) - uncertain,
            "first_ms": median(hits) if hits else None,
        }
    stats["infer_ms"] = median(r["inferMs"] for r in valid)
    stats["bytes"] = [
        sum(len(r["seller"]["body"][x].encode()) for r in valid) for x in FORMS
    ]
    return stats


def matched(rows, control, treatment="marker"):
    """Within-notice latency ratios, including only two verified displays."""
    pairs = []
    for row in rows:
        a, d = (row["lanes"][m] for m in (control, treatment))
        if row["kind"] == "sale" and min(a["ms"], d["ms"]) >= 500:
            pairs.append((a["first"] - row["start"], d["first"] - row["start"]))
    if not pairs:
        return None
    require(all(min(pair) > 0 for pair in pairs), "Missing initial frame")
    return {
        "pairs": len(pairs),
        "before_ms": median(x for x, y in pairs),
        "after_ms": median(y for x, y in pairs),
        "median_ratio": round(median(x / y for x, y in pairs), 3),
        "at_least_ten": sum(x >= 10 * y for x, y in pairs),
    }


def combined(docs):
    result = {}
    for key in ("open", "last"):
        rows = []
        for part in ("base", "extra"):
            group = f"{key}-{part}"
            d = docs[group]
            check(group, d)
            rows += d["measurement"]["rows"]
        result[key] = {
            "scores": scores(rows),
            "matched": {k: matched(rows, k) for k in MODES if k != "marker"},
        }
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rerun", choices=PINS)
    args = p.parse_args()
    for k in PINS:
        if args.rerun:
            if args.rerun != k:
                continue
            doc = (
                groups.measure(k)
                if k != "woo"
                else {"sources": woo_sources(), "measurement": woo.run()}
            )
        else:
            doc = load(k)
        print(k, json.dumps(check(k, doc), ensure_ascii=False))
    if not args.rerun:
        print(
            "combined", json.dumps(combined({key: load(key) for key in groups.GROUPS}))
        )


if __name__ == "__main__":
    main()
