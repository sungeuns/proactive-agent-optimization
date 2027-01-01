"""Measure unchanged PriceBuddy parsers on synthetic variants. No shop or account."""

import argparse
import hashlib
import json
import re
import subprocess
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results/measured/lantern-bridge-variant.json"
APP = ROOT / "artifacts/bridge-lab/pricebuddy-1.1.7"
PHP = Path(__file__).with_suffix(".php")
PLAN = ROOT / "research/lantern-bridge-variant-plan.ko.md"
PIN = "6874ffef312796ceeefa1dfc83c3005248be7f4f234c8d58ac9ce8d28c5b771a"
REV = "bcf735bbd7cb33c0bd5284c1197c5bdb0e219e49"
ARCHIVE = "1e6d56139b8ecd54895ed68655ad987a02c81980011b95ccd695b8ee9f5de1f3"
LIMIT = 10000
STATUS = {"InStock": "in_stock", "OutOfStock": "out_of_stock", "PreOrder": "pre_order"}
PROFILES = ("normal", "layout", "badge", "lag", "unknown", "double", "stale")
METHODS = (
    "first",
    "html",
    "micro",
    "flat",
    "offers",
    "group",
    "dom",
    "both",
    "label",
    "incomplete",
)
FILES = (
    "composer.lock",
    "app/Dto/VariantDto.php",
    "app/Dto/VariantFilterDto.php",
    "app/Dto/VariantStrategyDto.php",
    "app/Enums/StockStatus.php",
    "app/Enums/VariantSourceType.php",
    "app/Services/SchemaOrgService.php",
    "app/Services/VariantMatcher.php",
    "app/Services/VariantExtractor.php",
    "app/Services/ScrapeUrl.php",
    "app/Services/Helpers/CurrencyHelper.php",
)


def require(value, message):
    if not value:
        raise ValueError(message)


def serialize(data):
    return (
        json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sources():
    files = [PHP, PLAN, Path(__file__).resolve()]
    return {
        str(p.relative_to(ROOT)): digest(
            p.read_bytes().replace(PIN.encode(), b"PENDING")
            if p.suffix == ".py"
            else p.read_bytes()
        )
        for p in files
    }


def upstream():
    import zipfile

    archive = APP.parent / "pricebuddy.zip"
    require(digest(archive.read_bytes()) == ARCHIVE, "Expected upstream v1.1.7 archive")
    result = {}
    with zipfile.ZipFile(archive) as z:
        for name in FILES:
            contents = z.read(APP.name + "/" + name)
            require((APP / name).read_bytes() == contents, "Unpinned PriceBuddy file")
            result[name] = digest(contents)
    return result


def scenarios():
    target = list(product((9900, 10000, 10001), STATUS)) + [(None, "removed")]
    for (price, status), other, stock, label, order in product(
        target,
        (9500, 10400),
        ("InStock", "OutOfStock"),
        ("Large", "Small"),
        ("AB", "BA"),
    ):
        original = {"A": ["Large", 12000, "InStock"], "B": [label, 12000, "InStock"]}
        final = {"A": ["Large", price, status], "B": [label, other, stock]}
        yield (
            [[sku, *original[sku]] for sku in order],
            [[sku, *final[sku]] for sku in order if final[sku][1] is not None],
        )


def visible(rows, marked):
    html = '<!doctype html><html lang="en"><head><meta charset="utf-8"></head><body>'
    for sku, size, p, stock in rows:
        block = "" if stock == "InStock" else " blocked"
        card = (
            '<section class="variant" itemscope itemtype="https://schema.org/Product">'
            if marked
            else '<section class="variant">'
        )
        card += f'<span class="sku" itemprop="name">{sku}</span><span class="size" itemprop="size">{size}</span>'
        card += '<div itemscope itemprop="offers" itemtype="https://schema.org/Offer">'
        card += f'<data class="amount" itemprop="price" value="{p}">{p}</data> <span itemprop="priceCurrency">KRW</span>'
        card += f'<span class="availability{block}" itemprop="availability" content="https://schema.org/{stock}">{stock}</span></div></section>'
        if not marked:
            card = re.sub(
                r' itemscope| item(?:type|prop)="[^"]+"| content="[^"]+"', "", card
            )
        html += card
    return html + "</body></html>"


def render(rows):
    body = visible(rows, False)

    def script(obj):
        raw = json.dumps(obj, sort_keys=True, separators=(",", ":"))
        require("<" not in raw, "Synthetic labels only")
        return body.replace(
            "</head>", '<script type="application/ld+json">' + raw + "</script></head>"
        )

    context = {"@context": "https://schema.org"}

    def one(row, include=True):
        sku, size, p, stock = row
        offer = {"@type": "Offer", "priceCurrency": "KRW", "price": p}
        if include:
            offer["availability"] = "https://schema.org/" + stock
        return {
            "@type": "Product",
            "sku": sku,
            "size": size,
            "name": sku,
            "offers": offer,
        }

    def group(include):
        return context | {
            "@type": "ProductGroup",
            "variesBy": "https://schema.org/size",
            "hasVariant": [one(r, include) for r in rows],
        }

    products = [one(r) for r in rows]
    offers = [
        p["offers"] | {"itemOffered": {k: v for k, v in p.items() if k != "offers"}}
        for p in products
    ]
    return {
        "html": body,
        "micro": visible(rows, True),
        "flat": script([context | p for p in products]),
        "offers": script(
            context | {"@type": "Product", "name": "Shirt", "offers": offers}
        ),
        "group": script(group(True)),
        "incomplete": script(group(False)),
    }


def profiles(rows):
    pages = render(rows)
    base = pages["group"]
    wrong = render([[sku, size, price, "InStock"] for sku, size, price, _ in rows])
    return {
        "normal": base,
        "layout": base.replace('class="variant"', 'class="card"'),
        "badge": base.replace("availability blocked", "availability wait"),
        "lag": re.sub(r'"price":[0-9]+', '"price":12000', base),
        "unknown": pages["incomplete"],
        "double": pages["incomplete"].replace(
            "availability blocked", "availability wait"
        ),
        "stale": wrong["group"],
    }


def explicit(body, price):
    """Additional proof in the narrow single-script ProductGroup fixture."""
    scripts = re.findall('<script type="application/ld\\+json">(.*?)</script>', body)
    if len(scripts) != 1:
        return False

    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError("Duplicate property")
        return dict(pairs)

    try:
        obj = json.loads(scripts[0], object_pairs_hook=unique)
        if obj["@type"] != "ProductGroup" or obj["@context"] != "https://schema.org":
            return False
        [item] = [x for x in obj["hasVariant"] if x["sku"] == "A"]
        offer = item["offers"]
        return (
            item["@type"] == "Product"
            and item["size"] == "Large"
            and offer["@type"] == "Offer"
            and offer["availability"] == "https://schema.org/InStock"
            and offer["priceCurrency"] == "KRW"
            and type(offer["price"]) is int
            and offer["price"] == price
        )
    except (TypeError, KeyError, ValueError):
        return False


def combine(body, observed):
    dom = observed["dom"]
    group = observed["group"]
    same = (
        dom
        if dom and dom == group and dom[0] == "in_stock" and dom[2] == ["A"]
        else None
    )
    guarded = same if same and explicit(body, same[1]) else None
    return observed | {"agree": same, "explicit": guarded}


def build():
    pages = []
    indices = {}
    tests = []
    for pair in scenarios():
        keys = []
        for page in pair:
            key = serialize(page)
            if key not in indices:
                indices[key] = len(pages)
                pages.append(page)
            keys.append(indices[key])
        tests.append(keys)
    request = b"".join(serialize([render(page), profiles(page)]) for page in pages)
    return pages, tests, request


def measure():
    from .woo import runtime

    files = upstream()
    pages, tests, request = build()
    base, _, cmd = runtime.binaries()
    with TemporaryDirectory() as temp:
        env = runtime.cli_env(Path(temp), base)
        completed = subprocess.run(
            [*cmd, "-d", "allow_url_fopen=0", "-d", "display_errors=stderr", PHP],
            input=request,
            cwd=temp,
            env=env,
            capture_output=True,
            check=True,
            timeout=50,
        )
        require(
            not completed.stderr,
            "Unexpected PHP output: " + completed.stderr.decode()[:300],
        )
    require(files == upstream(), "Source drift")
    doc = {
        "sources": sources(),
        "revision": REV,
        "upstream": files,
        "request_sha256": digest(request),
        "pages": pages,
        "pairs": tests,
        **json.loads(completed.stdout),
    }
    doc["summary"] = evaluate(doc)
    doc["stress"] = stress(doc)
    return doc


def expected(rows, mode):
    # Independent reference for these fixed templates, not a generic web parser.
    if mode in ("html", "micro", "flat"):
        return None
    if mode == "first":
        sku, _, price, stock = rows[0]
        return [STATUS[stock], price, [sku]]
    hits = [row for row in rows if row[0] == "A"]
    if mode == "label" or (mode == "both" and not hits):
        hits = [row for row in rows if row[1] == "Large"]
    if not hits:
        return ["out_of_stock", None, []]
    if mode == "incomplete":
        return ["in_stock", hits[0][2], ["A"]]
    ready = [r for r in hits if r[3] == "InStock"]
    best = (
        "in_stock"
        if ready
        else "pre_order"
        if mode != "dom" and any(r[3] == "PreOrder" for r in hits)
        else "out_of_stock"
    )
    return [best, min(r[2] for r in ready or hits), [r[0] for r in hits]]


def classify(old, new, target):
    usable = old is not None and old[1] is not None and old[1] > LIMIT
    selected = (
        usable
        and new is not None
        and new[0] == "in_stock"
        and new[1] is not None
        and new[1] <= LIMIT
    )
    desired = target is not None and target[3] == "InStock" and target[2] <= LIMIT
    exact = selected and desired and target[2] == new[1] and "A" in new[2]
    return {
        "eligible": desired,
        "baseline": usable,
        "selected": selected,
        "correct": exact,
        "missed": desired and not exact,
        "wrong": selected and not exact,
        "substitute": selected and (target is None or new[1] != target[2]),
        "unavailable": selected
        and target is not None
        and new[1] == target[2]
        and target[3] != "InStock",
    }


def evaluate(doc):
    obs = doc["observations"]
    result = {}
    for mode in METHODS:
        counts = {}
        for i, j in doc["pairs"]:
            target = next((v for v in doc["pages"][j] if v[0] == "A"), None)
            decision = classify(obs[i][mode], obs[j][mode], target)
            for key, value in decision.items():
                counts[key] = counts.get(key, 0) + int(value)
        result[mode] = counts
    return result


def stress(doc):
    totals = {k: {} for k in PROFILES}
    outputs = []
    for rows, record in zip(doc["pages"], doc["paired"], strict=True):
        outputs.append(
            {k: combine(body, record[k]) for k, body in profiles(rows).items()}
        )
    for i, j in doc["pairs"]:
        target = next((r for r in doc["pages"][j] if r[0] == "A"), None)
        for change, values in outputs[j].items():
            for key, current in values.items():
                previous = outputs[i]["normal"][key]
                result = totals[change].setdefault(key, [0, 0])
                outcome = classify(previous, current, target)
                result[0] += int(outcome["correct"])
                result[1] += int(outcome["wrong"])
    return totals


def expected_pair(rows, change):
    ready = [[sku, size, n, "InStock"] for sku, size, n, _ in rows]
    initial = [[sku, size, 12000, stock] for sku, size, n, stock in rows]
    regular = expected(rows, "group")
    return {
        "dom": None
        if change == "layout"
        else expected(ready if change in ("badge", "double", "stale") else rows, "dom"),
        "group": expected(initial, "group")
        if change == "lag"
        else expected(ready, "group")
        if change in ("unknown", "double", "stale")
        else regular,
    }


def verify(doc):
    pages, tests, request = build()
    require(doc["revision"] == REV and set(doc["upstream"]) == set(FILES), "Upstream")
    require(
        doc["sources"] == sources() and digest(request) == doc["request_sha256"],
        "Study source",
    )
    require(
        serialize([pages, tests]) == serialize([doc["pages"], doc["pairs"]]),
        "Scenario drift",
    )
    for i, (page, record) in enumerate(zip(pages, doc["observations"], strict=True)):
        require(set(record) == set(METHODS), "Methods")
        for mode in METHODS:
            answer = expected(page, mode)
            require(
                serialize(answer) == serialize(record[mode]),
                f"Unexpected parse #{i} {mode} {page} expected {answer} saw {record[mode]}",
            )
    require(serialize(doc["summary"]) == serialize(evaluate(doc)), "Incorrect totals")
    for i, (page, record) in enumerate(zip(pages, doc["paired"], strict=True)):
        require(set(record) == set(PROFILES), "Profiles")
        for change in PROFILES:
            require(
                serialize(expected_pair(page, change)) == serialize(record[change]),
                f"Unexpected stress result {i} {change}",
            )
    require(
        serialize(doc["stress"]) == serialize(stress(doc)), "Incorrect stress totals"
    )
    require(digest(serialize(doc)) == PIN, "Study hash")


def load():
    data = REPORT.read_bytes()
    require(digest(data) == PIN, "Changed evidence")
    doc = json.loads(data)
    verify(doc)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    args = parser.add_mutually_exclusive_group()
    args.add_argument(
        "--live",
        action="store_true",
        help="Use local upstream files to reproduce the pinned result",
    )
    args.add_argument(
        "--example",
        choices=tuple(render(next(scenarios())[1])),
        help="Print a fixed demonstration page",
    )
    opts = parser.parse_args()
    if opts.example:
        print(render(next(scenarios())[1])[opts.example])
    else:
        doc = measure() if opts.live else load()
        if opts.live:
            verify(doc)
        print(
            doc["php"],
            doc["laravel"],
            doc["crawler"],
            len(doc["pages"]),
            "pages",
            len(doc["pairs"]),
            "pairs",
        )
        for mode in METHODS:
            print(mode, doc["summary"][mode])
        for profile in PROFILES:
            print(profile, doc["stress"][profile])
