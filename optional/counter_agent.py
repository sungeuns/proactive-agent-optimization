"""Recover and time-check short public cart hints in full temporary WooCommerce pages."""

import argparse
import hashlib
import json
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from optional import counter_woo, hermes_times, lead_agent, placement, skill_openclaw
from optional.return_agent import check, compact

REPORT = skill_openclaw.ROOT / "results/counter-agent.json"
POSITIONS = ("title", "cart", "front", "tail", "bottom", "repeat")
EXTRA = ("attribute", "no_time", "split", "other", "conflict", "missing")
LIMITS = (None, 4096, 1536)
MODES = (None, "text")
SKU = "LEAD-B"
ZIP = "04524"
TTL = 120


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


def card(value, where):
    code = "LEAD-B0" if where == "other" else SKU
    fee = value["fee"]
    total = value["total"]
    line = f"<p>한국 비회원 1개 · {code} · 배송 포함 {total:,}원</p>"
    scope = f"{code} · 배송지 {ZIP} · 포장비 {fee:,}원"
    stamps = ""
    for label, at in [("확인", value["at"]), ("만료", value["at"] + TTL)]:
        if where == "attribute":
            iso = datetime.fromtimestamp(at, timezone.utc).isoformat()
            stamps += f' · <time datetime="{iso}">{label}</time>'
        elif where != "no_time":
            stamps += f" · {label} {at}"
    return line, f"<p>{scope}{stamps}</p>"


def positions(page):
    title = re.search(r"<h1\b[^>]*>.*?LEAD-B.*?</h1>", page, re.DOTALL)
    cart = re.search(r'<form\b[^>]*class="[^"]*\bcart\b[^"]*"', page)
    check(title and cart and title.end() < cart.start(), "Unknown title or cart")
    anchor = page.index("</form>", cart.start()) + len("</form>")
    check(anchor < page.index("</main>"), "Unknown body")
    return title.end(), cart.start(), anchor, page.index("</body>")


def variants(page, v):
    title, cart, anchor, foot = positions(page)
    for n in (0, 3, 80):
        for where in POSITIONS + (EXTRA if n == 80 else ()):
            line, context = card(v, where)
            box = line + context
            inserts = {title: "", cart: "", anchor: "", foot: ""}
            if where in ("title", "repeat"):
                inserts[title] = box
            if where in ("cart", "conflict"):
                inserts[cart] = box
            if where == "bottom":
                inserts[foot] = box
            if where == "split":
                inserts[cart] = line
            if n:
                copy = placement.COPY["ko"]
                text = "".join(
                    f"<p>{i + 1}. {copy[i % len(copy)]}</p>" for i in range(n)
                )
                first = (
                    box
                    if where in ("front", "repeat", "other", "attribute", "no_time")
                    else ""
                )
                last = box if where == "tail" else context if where == "split" else ""
                if where == "conflict":
                    last = box.replace(f"{v['total']:,}원", f"{v['total'] + 1:,}원")
                inserts[anchor] = (
                    f"<article><h2>상품 설명</h2>{first}{text}{last}</article>"
                )
            elif where in ("front", "tail"):
                continue
            body = page
            for pos, extra in sorted(inserts.items(), reverse=True):
                body = body[:pos] + extra + body[pos:]
            # Block scripts and external media in the standalone document.
            body = re.sub(
                r"(<head[^>]*>)",
                r"""\1<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-eval'; style-src 'unsafe-inline'">""",
                body,
                count=1,
            )
            yield f"{n}/{where}", body


def fixture():
    pages = {}
    specs = {}
    with counter_woo.fixture() as store:
        for name in counter_woo.STEPS:
            snap = store(name)
            if name not in ("shipping", "fee"):
                continue
            result = store("render:11")
            body = result.pop("html")
            row = snap["items"]["11"]
            check(
                row == store("cart:11")
                and row["sku"] == SKU
                and row["unit"] == 97500
                and row["shipping"] == 2500
                and row["total"] == 100000 + row["fee"],
                "Wrong fixture",
            )
            check(
                body.count("woocommerce-Price-amount") > 2 and "97,500" in body,
                "Missing prices",
            )
            specs[name] = result | row | {"at": snap["at"], "hash": sha(body)}
            for label, html in variants(body, specs[name]):
                pages[name + "/" + label] = html
    return specs, pages


def openclaw(pages):
    lab = placement.private_copy(skill_openclaw)
    with tempfile.TemporaryDirectory() as tmp:
        lab.SKILL = Path(tmp).resolve()
        lab.WORKER = lead_agent.WORKER
        lab.FILES = ("inputs.json",)
        payload = {
            "pages": [
                {"path": "/product", "media": "text/html", "body": p} for p in pages
            ],
            "modes": MODES,
            "limits": LIMITS,
        }
        (lab.SKILL / "inputs.json").write_text(compact(payload))
        return lab.measure()


def hermes(pages):
    lab = placement.private_copy(hermes_times)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "isolated.py"
        source = Path(lab.__file__).read_text()
        marker = "    rows.append(row)"
        check(source.count(marker) == 1, "Unexpected harness")
        source = source.replace(
            marker,
            """    row["ld"]=[]
    row["text"] = chr(10).join(s for s in row["text"].splitlines() if "LEAD-B" in s or "포장비" in s)
    row["time"]=[v for v in row["time"] if "포장비" in v[0]]
    rows.append(row)""",
        )
        source = source.replace(
            '    cdp("Page.setDocumentContent",frameId=frame,html=html)',
            """    js("window.bufferHTML = ''; true")
    for i in range(0,len(html),11500):
        js("window.bufferHTML += " + json.dumps(html[i:i+11500],ensure_ascii=False) + "; true")
    js("document.open();document.write(window.bufferHTML);document.close();true")""",
        )
        path.write_text(source)
        lab.__file__ = str(path)
        return lab._capture(pages)


def extract(text):
    return [
        line.strip()
        for line in text.splitlines()
        if "한국 비회원" in line or "포장비" in line
    ]


def measure():
    specs, pages = fixture()
    listing = list(pages.values())
    oc = openclaw(listing)
    for event in oc["out"]:
        for key in ("text", "saved"):
            raw = event.pop(key)
            event[key] = extract(raw) if raw else []
            event[key + "_hash"] = sha(raw) if raw else None
    hr = hermes(listing)
    for item, html in zip(hr["rows"], listing, strict=True):
        check(item["source_sha256"] == sha(html), "Wrong page")
        item["text"] = "\n".join(extract(item["text"]))
    return {"specs": specs, "labels": list(pages), "openclaw": oc, "hermes": hr}


def read(lines, now, attrs=()):
    text = "\n".join(lines)
    values = set(re.findall(r"한국 비회원 1개 · LEAD-B · 배송 포함 ([0-9,]+)원", text))
    if len(values) != 1:
        return None
    total = int(next(iter(values)).replace(",", ""))
    context = set(
        re.findall(
            r"LEAD-B · 배송지 (\d+) · 포장비 ([\d,]+)원 · 확인 (\d{10}) · 만료 (\d{10})",
            text,
        )
    )
    if not context and len(attrs) == 2:
        a, b = attrs
        if a[0] == b[0] and a[0] in lines:
            for code, cost in re.findall(
                r"LEAD-B · 배송지 (\d+) · 포장비 ([\d,]+)원 · 확인 · 만료", a[0]
            ):
                context.add(
                    (
                        code,
                        cost,
                        int(datetime.fromisoformat(a[1]).timestamp()),
                        int(datetime.fromisoformat(b[1]).timestamp()),
                    )
                )
    if len(context) != 1:
        return None
    code, cost, at, end = context.pop()
    if code != ZIP or not int(at) <= now < int(end) <= int(at) + TTL:
        return None
    return [total, int(cost.replace(",", ""))]


def report(c):
    from collections import Counter
    from itertools import product

    scores = {}
    full = {}
    events = c["openclaw"]["out"]
    for x, (i, m, k) in zip(
        events, product(range(len(c["labels"])), MODES, LIMITS), strict=True
    ):
        check(
            (x["i"], x["mode"], x["limit"], x["actual"], x["extractor"], x["gets"])
            == (i, m, k, m or "markdown", "readability", 1),
            "Capture mismatch",
        )
        state, label = c["labels"][i].split("/", 1)
        v = c["specs"][state]
        now = v["at"]
        expected = [v["total"], v["fee"]]
        if not k:
            full[i, m] = x["text"]
        key = label + "/" + (m or "markdown") + "/" + str(k or "default")
        row = scores.setdefault(key, Counter())
        hit = read(x["text"], now + 1)
        row["ok" if hit == expected else "wrong" if hit else "none"] += 1
        check(
            read(x["text"], now - 1) is None and read(x["text"], now + TTL) is None,
            "Stale price",
        )
        if x["truncated"]:
            check(x["saved"] == full[i, m] and len(x["reads"]) == 1, "Failed spill")
            row["truncated"] += 1
            if hit is None and read(x["saved"], now + 1) == expected:
                row["recovered"] += 1
    hr = {}
    for label, event in zip(c["labels"], c["hermes"]["rows"], strict=True):
        state, name = label.split("/", 1)
        v = c["specs"][state]
        row = hr.setdefault(name, Counter())
        for channel, attrs in (("text", ()), ("with_time", event["time"])):
            lines = event["text"].splitlines()
            result = read(lines, v["at"] + 1, attrs)
            check(read(lines, v["at"] + TTL, attrs) is None, "Expired")
            check(
                result is None or result == [v["total"], v["fee"]],
                "Incorrect total or fee",
            )
            row[channel] += int(bool(result))
    return {"capture": c, "openclaw": scores, "hermes": hr}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    old = None if args.measure else json.loads(REPORT.read_bytes())
    data = report(measure() if args.measure else old["capture"])
    if args.measure:
        REPORT.write_text(compact(data) + "\n")
    else:
        check(old == data, "Report changed")
    print(
        len(data["capture"]["openclaw"]["out"]), len(data["capture"]["hermes"]["rows"])
    )


if __name__ == "__main__":
    main()
