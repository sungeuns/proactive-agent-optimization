"""Compare native product offers, short visible totals and raw/visible agent tools offline."""

import argparse
import csv
import hashlib
import io
import json
import re
import shutil
import tempfile
from pathlib import Path

from optional import hermes_times, skill_openclaw
from optional.placement import private_copy
from optional.return_agent import check, compact
from optional.woo import runtime

ROOT = runtime.ROOT
REPORT = ROOT / "results/unsignalled-agent.json"
SOURCE = ROOT / "results/revisit-woo.json"
HERE = Path(__file__)
SCRIPT = '<script type="application/ld+json">'
END = "</script>"
CAP = 100000


def facts():
    archive = json.loads(SOURCE.read_bytes())
    check(archive["orders"] == 0, "Not a trial")
    for name, d in list(archive["phases"].items()) + [
        ("close", {"copy": archive["close"]})
    ]:
        snap = d["copy"]
        for item in csv.DictReader(io.StringIO(snap["csv"].removeprefix("\ufeff"))):
            key = item["ID"]
            first = snap["items"][key]
            repeat = (
                archive["after_close"][key]
                if name == "close"
                else d["checks"][key]["row"]
            )
            regular = int(item["Regular price"])
            unit = int(item["Sale price"] or regular)
            freight = 0 if unit >= CAP else snap["cost"]
            check(
                first == repeat
                and first["sku"] == item["SKU"]
                and unit == first["unit"]
                and freight == first["shipping"]
                and first["total"] == unit + freight + first["fee"],
                "CSV cart mismatch",
            )
            yield {
                "phase": name,
                "sku": item["SKU"],
                "unit": unit,
                "regular": regular,
                "flat": snap["cost"],
                "freight": freight,
                "fee": first["fee"],
                "total": repeat["total"],
            }


def native(rows):
    lab = private_copy(runtime)
    with tempfile.TemporaryDirectory() as temp:
        lab.HERE = Path(temp)
        for name in ("fixture.php", "patch.php"):
            shutil.copyfile(runtime.HERE / name, lab.HERE / name)
        shutil.copyfile(HERE.with_suffix(".php"), lab.HERE / "native.php")
        template = (runtime.HERE / "bootstrap.php").read_text()
        marker = "require __DIR__.'/fixture.php';\now_reply(ow_fixture"
        check(template.count(marker) == 1, "Unexpected lab")
        (lab.HERE / "bootstrap.php").write_text(
            template.replace(
                marker,
                "if ($role==='unsignalled') require __DIR__.'/native.php';\n" + marker,
            )
        )
        with lab.store(bytecode=True) as ask:
            versions = ask("versions")
            ask(
                "seed",
                items=[{"sku": r["sku"], "price": r["regular"]} for r in rows[:5]],
                cost=4000,
                threshold=CAP,
            )
            blocks = ask(
                "unsignalled",
                items=[
                    {k: r[k] for k in ("sku", "regular", "unit", "flat")} for r in rows
                ],
            )["items"]
            check(ask("orders")["count"] == 0, "Unexpected order")
    return versions, blocks


BASE = ("plain", "native", "row", "both", "rate", "full")
OPAQUE = ("wait", "wait_native", "wait_rate", "wait_row")
CHALLENGE = ("stale", "double", "sibling", "conflict")


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def blocks(body):
    return re.findall(r'<script type="application/ld\+json">(.*?)</script>', body)


def page(r, original, style):
    sku = r["sku"]
    observed = r["unit"] + r["freight"]
    text = [
        f"독서등 {sku}",
        f"상품 코드 {sku} · 재고 있음",
        f"판매가 {r['unit']:,}원",
        "한국 비회원 한 개, 쿠폰 없음",
        "배송비는 주문 단계에서 확인하세요."
        if style.startswith("wait")
        else f"배송비 {r['flat']:,}원, 상품가 100,000원 이상이면 무료입니다.",
    ]
    if style in (
        "row",
        "both",
        "wait_row",
        "full",
        "stale",
        "double",
        "sibling",
        "conflict",
    ):
        fee = r["fee"] if style == "full" else 0
        total = observed + fee + (1 if style == "conflict" else 0)
        suffix = f" (추가 비용 {fee:,}원 포함)" if style == "full" else ""
        text.append(f"{sku} 한 개 배송 포함 예상액 {total:,}원" + suffix)
    script = ""
    if style in ("native", "both", "wait_native"):
        script = original
    elif style in ("rate", "wait_rate", "stale", "double", "sibling"):
        doc = json.loads(blocks(original)[0])
        offer = doc["offers"][0]
        rate = {
            "@type": "MonetaryAmount",
            "currency": "KRW",
            "value": str(r["freight"]),
        }
        offer["shippingDetails"][0]["shippingRate"] = rate

        def emit():
            return SCRIPT + json.dumps(doc, separators=(",", ":")) + END

        if style == "double":
            script = emit()
        if style in ("stale", "double"):
            rate["value"] = "4000"
        if style == "sibling":
            doc["sku"] = sku + "0"
        script += emit()
    body = "<h1>" + text[0] + "</h1>" + "".join("<p>" + s + "</p>" for s in text[1:])
    return (
        '<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>시험 매장</title></head><body><main><article>'
        + body
        + "</article></main>"
        + script
        + "</body></html>"
    )


def layouts(rows):
    for n, r in enumerate(rows):
        styles = BASE
        if r["sku"] == "LEAD-B":
            styles += OPAQUE
            if r["phase"] == "shipping":
                styles += CHALLENGE
        for method in styles:
            yield n, method


def fetch(html):
    lab = private_copy(skill_openclaw)
    with tempfile.TemporaryDirectory() as tmp:
        lab.SKILL = Path(tmp).resolve()
        lab.WORKER = HERE.with_suffix(".cjs")
        lab.FILES = ("inputs.json",)
        (lab.SKILL / "inputs.json").write_text(compact(html))
        return lab.measure()


def measure():
    rows = list(facts())
    versions, scripts = native(rows)
    names = {n: sha(s) for n, s in enumerate(scripts)}
    unique = {sha(s): s for s in scripts}
    all_pages = [page(rows[n], scripts[n], style) for n, style in layouts(rows)]
    pages = list(dict.fromkeys(all_pages))
    oc = fetch(pages)
    browser = hermes_times._capture(pages)
    evidence = []
    for html, x, y in zip(pages, oc["rows"], browser["rows"], strict=True):
        check(
            y["ld"] == blocks(html) and y["source_sha256"] == x["source"] == sha(html),
            "Not the same HTML",
        )
        check(
            not y["time"] and y["length"] == len(y["text"]),
            "Truncated browser extraction",
        )
        x["dom"] = {
            "chars": y["length"],
            "text": y["text"],
            "scripts": [sha(b) for b in y["ld"]],
        }
        for mode in ("default", "text", "dom"):
            value = x[mode]
            raw = value.pop("text")
            value.update(sha=sha(raw), length=len(raw))
        evidence.append(x)
    return {
        "versions": versions
        | {
            "hermes": hermes_times.COMMIT,
            "harness": hermes_times.HARNESS,
            "browser": browser["browser"],
            "openclaw": skill_openclaw.VERSION,
            "node": oc["node"],
        },
        "native": unique,
        "lookup": list(names.values()),
        "rows": evidence,
    }


def single(pattern, text):
    matches = re.findall(pattern, text)
    check(len(matches) <= 1, "Ambiguous text")
    return matches[0] if matches else None


def won(s):
    return int(s.replace(",", ""))


def visible(text, sku):
    check(
        single(r"상품 코드 (\S+) · 재고 있음", text) == sku, "Missing visual identity"
    )
    unit = won(single(r"판매가 ([\d,]+)원", text))
    terms = single(r"배송비 ([\d,]+)원, 상품가 ([\d,]+)원 이상이면 무료입니다\.", text)
    postage = (0 if unit >= won(terms[1]) else won(terms[0])) if terms else None
    row = single(r"(\S+) 한 개 배송 포함 예상액 ([\d,]+)원", text)
    charge = single(r"\(추가 비용 ([\d,]+)원 포함\)", text)
    fee = won(charge) if charge else 0
    line = won(row[1]) if row and row[0] == sku else None
    rule = None if postage is None else unit + postage
    totals = {
        v for v in (line, rule + fee if rule is not None else None) if v is not None
    }
    return {
        "unit": unit,
        "rule": rule,
        "line": line,
        "visible": next(iter(totals)) if len(totals) == 1 else None,
    }


def machine(scripts, sku):
    """One exact Product and one in-stock KRW Offer. Never guess absent shipping."""
    if not scripts:
        return None, None
    check(len(scripts) == 1, "Multiple scripts")
    doc = json.loads(scripts[0])
    check(
        doc["@type"] == "Product" and doc["sku"] == sku and len(doc["offers"]) == 1,
        "Wrong identity",
    )
    offer = doc["offers"][0]
    check(
        offer["@type"] == "Offer"
        and offer["priceCurrency"] == "KRW"
        and offer["availability"] == "https://schema.org/InStock",
        "Unsupported terms",
    )
    unit = int(offer["price"])
    details = offer["shippingDetails"]
    check(
        len(details) == 1
        and details[0]["shippingDestination"]
        == [{"@type": "DefinedRegion", "addressCountry": "KR"}],
        "Ambiguous region",
    )
    rate = details[0].get("shippingRate")
    if rate is None:
        return unit, None
    check(
        rate["@type"] == "MonetaryAmount" and rate["currency"] == "KRW",
        "Unknown currency",
    )
    return unit, unit + int(rate["value"])


def decode(text, scripts, sku):
    result = visible(text, sku)
    row = result["visible"]
    try:
        unit, total = machine(scripts, sku)
    except ValueError:
        result.update(ld_unit=None, ld_total=None, cross=None)
        return result
    result.update(ld_unit=unit, ld_total=total)
    bad = unit is not None and unit != result["unit"]
    if total is not None and row is not None:
        bad |= total != row
    if result["line"] is not None and row is None:
        bad = True
    result["cross"] = None if bad else row if row is not None else total
    return result


def score(series):
    values = [(q, c) for q, c in series if q is not None]
    low = [(q, c) for q, c in values if q <= CAP]
    target = sum(c <= CAP for q, c in series)
    hit = sum(q == c for q, c in low)
    wrong = sum(q != c and c <= CAP for q, c in low)
    return {
        "n": len(series),
        "target": target,
        "known": len(values),
        "exact": sum(q == c for q, c in values),
        "low": len(low),
        "hit": hit,
        "wrong_amount": wrong,
        "above": len(low) - hit - wrong,
        "miss": target - hit - wrong,
    }


def changes(rows, keys):
    """When does an unchanged publication hide a different cart for the same SKU?"""
    previous = {}
    pairs = changed = hidden = entered = missed = extra = 0
    for item, key in zip(rows, keys, strict=True):
        sku = item["sku"]
        total = item["total"]
        if sku in previous:
            prior, old = previous[sku]
            pairs += 1
            changed += prior != total
            hidden += prior != total and old == key
            entered += prior > CAP >= total
            missed += prior > CAP >= total and old == key
            extra += prior == total and old != key
        previous[sku] = total, key
    return {
        "pairs": pairs,
        "changed": changed,
        "hidden": hidden,
        "entered": entered,
        "missed": missed,
        "extra": extra,
    }


def report(c):
    rows = list(facts())
    originals = [c["native"][key] for key in c["lookup"]]
    check(
        len(rows) == len(originals) == 40 and set(c["lookup"]) == set(c["native"]),
        "Missing cart or script",
    )
    for r, script, key in zip(rows, originals, c["lookup"], strict=True):
        check(
            sha(script) == key
            and machine(blocks(script), r["sku"]) == (r["unit"], None),
            "Native offer mismatch",
        )
        offer = json.loads(blocks(script)[0])["offers"][0]
        check(
            re.fullmatch(r"\d{4}-\d\d-\d\d", offer["priceValidUntil"])
            and "validThrough" not in offer,
            "Native date field changed",
        )
    items = list(layouts(rows))
    pages = [page(rows[n], originals[n], style) for n, style in items]
    evidence = {}
    for body, x in zip(dict.fromkeys(pages), c["rows"], strict=True):
        check(
            x["source"] == sha(body)
            and x["fileLength"] == len(body)
            and x["bytes"] == len(body.encode()),
            "Changed source",
        )
        lines = re.findall("<(?:p|h1)>([^<]+)</", body)
        text = "\n".join(lines)
        views = {"default": "## " + text, "text": text, "dom": "\n\n".join(lines)}
        for mode, reading in views.items():
            record = x[mode]
            check(
                record["sha"] == sha(reading) and record["length"] == len(reading),
                "Changed extraction",
            )
            if mode == "dom":
                check(
                    record["chars"] == len(reading)
                    and record["scripts"] == [sha(b) for b in blocks(body)],
                    "Missing script",
                )
            else:
                check(
                    record["extractor"] == "readability"
                    and record["chars"] == len(reading) + 313
                    and not blocks(reading),
                    "Not visible-only",
                )
        evidence[body] = views
    scores = {}
    sizes = {}
    variants = {}
    for (n, style), body in zip(items, pages, strict=True):
        f = rows[n]
        views = evidence[body]
        variants[n, style] = views
        visible_only = decode(views["default"], [], f["sku"])
        raw = decode(views["dom"], blocks(body), f["sku"])
        check(
            visible_only
            == decode(views["text"], [], f["sku"])
            == decode(views["dom"], [], f["sku"]),
            "Reader disagreement",
        )
        check(
            all(visible_only[k] == raw[k] for k in ("unit", "line", "rule", "visible")),
            "Visible drift",
        )
        for k, value in raw.items():
            scores.setdefault(style, {}).setdefault(k, []).append((value, f["total"]))
        sizes[style] = sizes.get(style, 0) + len(body.encode())
    for n, style in items:
        other = {
            "native": "plain",
            "both": "row",
            "rate": "plain",
            "wait_native": "wait",
            "wait_rate": "wait",
        }.get(style)
        if other:
            check(
                variants[n, style] == variants[n, other],
                "Script changed visible extraction",
            )
    return {
        "capture": c,
        "scores": {
            style: {k: score(v) for k, v in readers.items()}
            for style, readers in scores.items()
        },
        "bytes": sizes,
        "changes": {
            "native_script": changes(rows, originals),
            "shipping_script": changes(
                rows,
                [
                    blocks(page(f, s, "rate"))[0]
                    for f, s in zip(rows, originals, strict=True)
                ],
            ),
            **{
                style: changes(
                    rows, [variants[i, style]["default"] for i in range(len(rows))]
                )
                for style in ("plain", "both", "full")
            },
        },
        "summary": {
            "cases": len(items),
            "unique": len(evidence),
            "scripts": sum(bool(blocks(body)) for body in evidence),
            "native_distinct": len(c["native"]),
            "get": 2 * len(evidence),
        },
        "sources": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (
                SOURCE,
                HERE.with_suffix(".cjs"),
                HERE.with_suffix(".php"),
                Path(hermes_times.__file__),
            )
        },
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        saved = report(measure())
        REPORT.write_text(compact(saved) + "\n")
    else:
        saved = json.loads(REPORT.read_bytes())
        check(report(saved["capture"]) == saved, "Drift")
    print(saved["summary"])


if __name__ == "__main__":
    main()
