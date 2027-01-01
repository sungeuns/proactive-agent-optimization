"""Matched public product options via the installed web_fetch in a loopback lab."""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path

from pao.core import require

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/variant-reader.json"
SIZES = (4, 32, 128, 384)
STYLES = ("table", "control", "sentences", "compact")
FAULTS = ("ld_high", "ld_sold", "html_high", "ld_extra", "html_extra")
CAPS = (4096, 20000)
KEYS = tuple(f"{cap}-{kind}" for cap in CAPS for kind in ("text", "markdown"))
PREFIX = '<script type="application/ld+json">'
PATTERN = re.compile(
    r"(BED-[0-9]{3})[ \t|/]+(C[0-9]{3})[ \t|/]+(XS|XL|S|M|L)[ \t|/]+KRW[ \t|/]+([1-9][0-9]{4,5})[ \t|/]+(READY|SOLDOUT)(?=\s|\.|$)"
)


def stock(size):
    """The exact same family and display order across templates."""
    require(size in SIZES)
    row = []
    for n in range(1, size + 1):
        amount = 82000 + n * 17 if n % 3 else 108000 + n * 17
        ready = n % 7 != 0
        if n in (1, 2, 3, size):
            amount = {1: 76000, 2: 71000, 3: 98000, size: 99000}[n]
            ready = n != 2
        row.append(
            (
                f"BED-{n:03}",
                f"C{(n - 1) // 4 + 1:03}",
                ("S", "M", "L", "XL")[(n - 1) % 4],
                amount,
                ready,
            )
        )
    return row


def damaged(rows, kind):
    last = rows[-1]
    extra = (*last[:3], 112000, True)
    if kind == "high":
        return rows[:-1] + [extra]
    if kind == "sold":
        return rows[:-1] + [(*last[:4], False)]
    if kind == "extra":
        return rows + [extra]
    require(not kind)
    return rows


def schema(rows):
    variants = []
    for sku, color, size, price, ready in rows:
        variants.append(
            {
                "@type": "Product",
                "sku": sku,
                "name": "Linen " + color + " " + size,
                "color": color,
                "size": size,
                "offers": {
                    "@type": "Offer",
                    "sku": sku,
                    "price": str(price),
                    "priceCurrency": "KRW",
                    "availability": "https://schema.org/"
                    + ("InStock" if ready else "OutOfStock"),
                },
            }
        )
    result = {
        "@context": "https://schema.org",
        "@type": "ProductGroup",
        "name": "Linen",
        "productGroupID": "BED",
        "variesBy": ["https://schema.org/color", "https://schema.org/size"],
        "hasVariant": variants,
    }
    return PREFIX + json.dumps(result, separators=(",", ":")) + "</script>"


def raw_group(page):
    """Strict shape-specific raw JSON control. Any duplicate SKU blocks the family."""
    if PREFIX not in page:
        return []
    require(page.count(PREFIX) == 1)
    block = page.split(PREFIX)[1].split("</script>")[0]
    data = json.loads(block)
    parsed = []
    keys = set()
    for product in data["hasVariant"]:
        key = product["sku"]
        offer = product["offers"]
        if key in keys:
            return None
        keys.add(key)
        parsed.append(
            (
                key,
                product["color"],
                product["size"],
                int(offer["price"]),
                offer["availability"] == "https://schema.org/InStock",
            )
        )
    require(schema(parsed) == PREFIX + block + "</script>")
    return parsed


def display(rows, style):
    words = [
        [k, c, s, "KRW", str(v), "READY" if a else "SOLDOUT"] for k, c, s, v, a in rows
    ]
    if style == "table":
        body = "".join(
            "<tr>" + "".join("<td>" + s + "</td>" for s in pair) + "</tr>"
            for pair in words
        )
        return (
            "<table><thead><tr><th>SKU</th><th>Colour</th><th>Size</th><th>Currency</th><th>Price</th><th>Stock</th></tr></thead><tbody>"
            + body
            + "</tbody></table>"
        )
    if style == "control":
        return (
            "<select>"
            + "".join("<option>" + " / ".join(pair) + "</option>" for pair in words)
            + "</select>"
        )
    if style == "sentences":
        return "".join(
            "<p>Product option " + " / ".join(pair) + ".</p>" for pair in words
        )
    require(style == "compact")
    return "<pre>" + "\n".join(" ".join(pair) for pair in words) + "</pre>"


def render(size, style, kind):
    base = stock(size)
    where, _, damage = kind.partition("_")
    body = display(damaged(base, damage if where == "html" else ""), style)
    structured = (
        schema(damaged(base, damage if where == "ld" else ""))
        if kind != "plain"
        else ""
    )
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Linen set</title>'
        + structured
        + "</head><body><article><h1>Linen set</h1>"
        "<p>Choose the exact colour and size. Check stock on the same row before ordering. "
        "Prices are per set in South Korean won. Delivery charges and personal discounts "
        "are confirmed separately at checkout.</p>" + body + "</article></body></html>"
    )


def panels():
    for size in SIZES:
        for style in STYLES:
            for kind in ("plain", "tagged", *(FAULTS if size == 4 else ())):
                yield size, style, kind


def parse(text):
    result = []
    seen = set()
    for sku, tone, size, amount, ready in PATTERN.findall(text):
        if sku in seen:
            return None
        seen.add(sku)
        result.append((sku, tone, size, int(amount), ready == "READY"))
    return result


def run(follow=False):
    exe = shutil.which("openclaw")
    require(exe and shutil.which("node") and shutil.which("bwrap"))
    body = pages(follow)
    raw = subprocess.run(
        ["node", str(Path(__file__).with_suffix(".cjs")), exe],
        input=json.dumps(body).encode(),
        stdout=subprocess.PIPE,
        check=True,
        timeout=200,
    )
    return json.loads(raw.stdout)


FOLLOW = ROOT / "results/variant-reader-follow.json"
FOLLOW_STYLES = ("select", "selected", "table", "closed", "open", "compact")


def follow_panels():
    for size in SIZES:
        for style in FOLLOW_STYLES:
            yield size, style


def follow_page(size, style):
    require(style in FOLLOW_STYLES)
    rows = stock(size)
    body = render(size, "control", "tagged")
    body = body.replace("<option>", "<option selected>", 1).replace(
        "<option>", "<option disabled>", 1
    )
    if style == "select":
        return body
    if style == "selected":
        addition = "<p>Current choice " + display(rows[:1], "compact")[5:-6] + "</p>"
    elif style in ("table", "compact"):
        addition = display(rows, style)
    else:
        addition = (
            ("<details open>" if style == "open" else "<details>")
            + "<summary>Options</summary>"
            + display(rows, "table")
            + "</details>"
        )
    return body.replace("</select>", "</select>" + addition)


def pages(follow):
    if follow:
        return [follow_page(*case) for case in follow_panels()]
    return [render(*case) for case in panels()]


def rerun_follow():
    raw = subprocess.run(
        ["node", str(Path(__file__).with_name("variant_reader_browser.cjs"))],
        input=json.dumps(pages(True)).encode(),
        stdout=subprocess.PIPE,
        check=True,
        timeout=100,
    )
    return {"browser": json.loads(raw.stdout), "web": run(True)}


def eligible(rows):
    return {
        sku for sku, _, _, amount, ready in rows or [] if ready and amount <= 100_000
    }


def pick(rows, allowed):
    valid = eligible(rows)
    return next((sku for sku in allowed if sku in valid), None)


def score(size, rows):
    base = stock(size)
    require(rows is not None and rows == base[: len(rows)])
    wanted = base[-1][0]
    good = eligible(base)
    return {
        "complete": len(rows),
        "eligible": len(good),
        "recovered": len(eligible(rows) & good),
        "last": pick(rows, [wanted]),
        "two": pick(rows, [wanted, "BED-003"]),
        "sold": pick(rows, ["BED-002"]),
        "sold_then_last": pick(rows, ["BED-002", wanted]),
    }


def checked(samples, follow):
    cases = list(follow_panels() if follow else panels())
    require(samples["max_chars"] == list(CAPS) and samples["openclaw"] == "2026.12.12")
    for case, body, record in zip(
        cases, pages(follow), samples["samples"], strict=True
    ):
        require(
            hashlib.sha256(body.encode()).hexdigest() == record["sha256"]
            and record["media"] == "text/html"
        )
        require(set(record["results"]) == set(KEYS))
        for key, v in record["results"].items():
            cap = int(key.split("-")[0])
            require(v["requests"] == 1 and v["extractor"] == "readability")
            require(
                0 < len(v["text"]) <= v["length"] <= cap
                and isinstance(v["truncated"], bool)
            )
            yield case, key, body, v


def browser_checks(browser):
    require(browser["requests"] == 0)
    for (size, style), page, sample in zip(
        follow_panels(), pages(True), browser["samples"], strict=True
    ):
        require(sample["sha256"] == hashlib.sha256(page.encode()).hexdigest())
        require(len(sample["options"]) == size and sample["before"] == [0, True])
        require(parse("\n".join(sample["options"])) == stock(size))
        require(sample["after"] == sample["options"][-1])
        require(sample["visible"] is (style in ("table", "open")))
        require(sample["expanded"] is (style in ("table", "open", "closed")))


def analyze(data, follow):
    plain = {}
    faults = Counter()
    summary = {}
    for (size, style, kind), key, body, sample in checked(data, False):
        raw = raw_group(body)
        rows = parse(sample["text"])
        if kind == "plain":
            require(raw == [])
            plain[size, style, key] = sample
            continue
        if kind == "tagged":
            require(raw == stock(size))
            require(plain.pop((size, style, key)) == sample)
            summary[f"{size}-{style}-{key}"] = score(size, rows)
            continue
        require(kind in FAULTS and size == 4)
        wanted = ["BED-004"]
        require(rows != raw)  # Missing, inconsistent or duplicated source.
        faults["raw_only_candidate"] += bool(pick(raw, wanted))
        faults["body_only_candidate"] += bool(pick(rows, wanted))
        faults["raw_duplicate"] += raw is None
        faults["body_duplicate"] += rows is None
        faults["missing_body"] += rows == []
        faults["held_for_review"] += rows != raw or not rows
    require(not plain)
    browser_checks(follow["browser"])
    require(follow["web"]["node"] == data["node"])
    follow_rows = {}
    for (size, style), key, body, sample in checked(follow["web"], True):
        require(raw_group(body) == stock(size))
        rows = parse(sample["text"])
        follow_rows[f"{size}-{style}-{key}"] = score(size, rows)
    naive = {}
    for size in SIZES:
        base = stock(size)
        cheapest = min((r for r in base if r[-1]), key=lambda r: r[3])
        copied = [(*r[:3], *cheapest[3:]) for r in base]
        naive[size] = {
            "ineligible_passed": len(eligible(copied) - eligible(base)),
            "wrong_price_or_stock": sum(
                r != copy for r, copy in zip(base, copied, strict=True)
            ),
        }
    return {
        "identical_pairs": len(summary),
        "faults": dict(faults),
        "same_price_for_all": naive,
        "chromium": follow["browser"]["chromium"],
        "browser_pages": len(follow["browser"]["samples"]),
        "requests": 4 * (len(data["samples"]) + len(follow["web"]["samples"])),
        "paired": summary,
        "follow": follow_rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repeat",
        action="store_true",
        help="Repeat local measurements and require exact equality with both captures.",
    )
    args = parser.parse_args()
    data = json.loads(OUT.read_bytes())
    follow = json.loads(FOLLOW.read_bytes())
    if args.repeat:
        require(run() == data and rerun_follow() == follow)
    print(json.dumps(analyze(data, follow), indent=2))


if __name__ == "__main__":
    main()
