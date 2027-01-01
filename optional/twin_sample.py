"""Offline audit of Shopify's template and eight public example CSVs.

No arguments validates only the saved count tables. --crosscheck/--write reads
nine already downloaded, pinned, public fixtures and runs the local JS reader.
"""

import argparse
import csv
import hashlib
import io
import json
import subprocess
from collections import Counter
from decimal import Decimal
from pathlib import Path

from tools.sale_times import require, unique

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "artifacts/shop-export"
OUT = ROOT / "results/twin-sample.json"
CURRENT = "product_template.csv"
PINS = {
    CURRENT: "f41b9562b9d9d951ff8f8184f7fe24e738304339d3e24104fc5c265fa00d28ff",
    "apparel.csv": "90291acf9147ab2eeccb7ead518bb5b3dd8900f7285b8cea918403e732c451b3",
    "home-and-garden.csv": "97ebc4140c67c05b35de78f55f555fc3bd0e5ee70558ae2cd4cc141eaddf8d02",
    "jewelery.csv": "92ed726816ef3f84be43a5b43a8a8faf358dd7584277258d85788e1eed549aa9",
    "archive-apparel.csv": "41c85e84378793b95c816e340002cb9d0c3ff7b312dc23130753a54df0c60ba3",
    "archive-bicycles.csv": "ec16655e2af7a5c6a5e21639367e62ba678a315bcc7284d979c057a6b4337c65",
    "archive-fashion.csv": "17ea57f1a1b526ba438432a7c87dd3fecb6366213679bc175f8a28a814068e52",
    "archive-jewelry.csv": "46cdd595b5d18f6f570689de1ca3ff32039d03873b730199e76f6118f4ae67f1",
    "archive-snowdevil.csv": "6c4ace916ad4d22eb6bd99b12e3af81f5b77fc8a6b9044346ffa694c3960bcf2",
}
KINDS = [
    "sale",
    "drop",
    "badge",
    "hold",
    "unknown",
    "new",
    "missing",
    "identity",
    "bad",
    "up",
    "same",
]
FIELDS = [
    "bytes",
    "records",
    "handles",
    "options",
    "images",
    "continuation",
    "multiline",
    "sku_blank",
    "sku_duplicate",
    "sku_unique",
    "no_status",
    "active_published",
    "untracked",
    "positive_tracked",
    "continue_policy",
    "missing_quantity",
    "zero_price",
    "higher_reference",
    "nonhigher_reference",
]
SHA = "c0b97e4e76a267cb8ccd4a419ce54667b9961b07c988ba3d16bd7a1f44094fe7"


def inspect(text):
    """Independent count using the standard library. Only the two sampled layouts."""
    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    cols = reader.fieldnames
    require(cols and len(cols) == len(set(cols)))
    legacy = "Handle" in cols
    h, p, c, sku, t, q, policy, published, opt, image, position, alt = (
        (
            "Handle",
            "Variant Price",
            "Variant Compare At Price",
            "Variant SKU",
            "Variant Inventory Tracker",
            "Variant Inventory Qty",
            "Variant Inventory Policy",
            "Published",
            "Option1 Value",
            "Image Src",
            "Image Position",
            "Image Alt Text",
        )
        if legacy
        else (
            "URL handle",
            "Price",
            "Compare-at price",
            "SKU",
            "Inventory tracker",
            "Inventory quantity",
            "Continue selling when out of stock",
            "Published on online store",
            "Option1 value",
            "Product image URL",
            "Image position",
            "Image alt text",
        )
    )
    require({h, p, c, sku, t, q, policy, published, opt, image, "Title"} <= set(cols))
    out = Counter(dict.fromkeys(FIELDS, 0))
    out["bytes"] = len(text.encode())
    skus = Counter()
    groups = set()
    active = False
    prior = None
    for row in reader:
        require(None not in row and None not in row.values() and row[h])
        out["records"] += 1
        out["multiline"] += any("\n" in v or "\r" in v for v in row.values())
        if row["Title"]:
            require(row[h] not in groups)
            prior = row[h]
            groups.add(prior)
            active = (
                row[published].lower() == "true"
                and row.get("Status", "").lower() == "active"
            )
        require(row[h] == prior)
        if not row[p]:
            require(
                row[image]
                and {k for k, v in row.items() if v} <= {h, image, position, alt}
            )
            out["images"] += 1
            continue
        require(row[opt])
        out["options"] += 1
        skus[row[sku]] += 1
        out["continuation"] += not row["Title"]
        out["no_status"] += "Status" not in cols
        out["active_published"] += active
        out["untracked"] += not row[t]
        out["positive_tracked"] += row[t] == "shopify" and int(row[q] or "0") > 0
        out["continue_policy"] += row[policy].lower() == "continue"
        out["missing_quantity"] += not row[q]
        price = Decimal(row[p])
        out["zero_price"] += price == 0
        if row[c]:
            out[
                "higher_reference" if Decimal(row[c]) > price else "nonhigher_reference"
            ] += 1
    out["handles"] = len(groups)
    out["sku_blank"] = skus.pop("", 0)
    out["sku_duplicate"] = sum(v for v in skus.values() if v > 1)
    out["sku_unique"] = sum(v == 1 for v in skus.values())
    return {"columns": len(cols), **out}


JS = """
const {compare}=require('./tools/twin.js'), fs=require('node:fs');
const [before, after, amountsBefore, amountsAfter]=JSON.parse(fs.readFileSync(0,'utf8'));
const {summary,rows}=compare(before,after??before,'USD');
const counts={};
const left=new Map(amountsBefore), right=new Map(amountsAfter??amountsBefore);
function consume(map, line, amount) {
    if (line===null && amount===null) return;
    if (!map.has(line) || map.get(line)!==amount) throw Error('row or price mismatch');
    map.delete(line);
}
for (const row of rows) {
    if (Object.keys(row).some(k=>!['before','after','kind','from','to'].includes(k))) throw Error('unexpected field');
    consume(left,row.before,row.from);
    consume(right,row.after,row.to);
    if (row.before && row.after && row.before!==row.after) throw Error('unexpected reordering');
    counts[row.kind]=(counts[row.kind]??0)+1;
}
if (left.size || right.size || Object.keys(counts).some(k=>summary.counts[k]!==counts[k]) ||
    Object.entries(summary.counts).some(([k,n])=>(counts[k]??0)!==n)) throw Error('row mismatch');
process.stdout.write(JSON.stringify(summary));
"""


def amounts(text):
    """Check that every priced row retains its line number. No row data is saved."""
    result = []
    for line, row in enumerate(
        csv.DictReader(io.StringIO(text, newline=""), strict=True), 1
    ):
        amount = row.get("Price", row.get("Variant Price"))
        if amount:
            price = Decimal(amount)
            result.append([line, f"{price:.2f}" if price > 0 else None])
    return result


def compare(before, after=None):
    child = subprocess.run(
        ["node", "-e", JS],
        cwd=ROOT,
        input=json.dumps(
            [before, after, amounts(before), amounts(after) if after else None]
        ).encode(),
        capture_output=True,
        check=True,
        timeout=25,
    )
    return json.loads(child.stdout, object_pairs_hook=unique)


def pairs(text):
    """Use only the template's tracked variants for controlled price edits."""
    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    rows = list(reader)

    def variant(kind):
        buffer = io.StringIO(newline="")
        writer = csv.DictWriter(buffer, fieldnames=reader.fieldnames)
        writer.writeheader()
        for original in rows:
            row = original.copy()
            if (
                row["Inventory tracker"] == "shopify"
                and int(row["Inventory quantity"]) > 0
            ):
                price = Decimal(row["Price"])
                row["Compare-at price"] = ""
                if kind in ("sale", "drop", "blocked"):
                    row["Price"] = str(price - Decimal("0.01"))
                if kind in ("sale", "blocked"):
                    row["Compare-at price"] = str(price)
                elif kind == "badge":
                    row["Compare-at price"] = str(price + Decimal("0.01"))
                if kind == "blocked":
                    row["Inventory quantity"] = "0"
            writer.writerow(row)
        return buffer.getvalue()

    before = variant("base")
    for kind in ("sale", "drop", "badge", "blocked"):
        yield kind, before, variant(kind)


def measure():
    files = {}
    for name, pin in PINS.items():
        raw = (SAMPLES / name).read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        require(digest == pin)
        text = raw.decode()
        files[name] = {
            "sha256": digest,
            "observed": inspect(text),
            "self": compare(text),
        }
        if name == CURRENT:
            edited = {kind: compare(a, b) for kind, a, b in pairs(text)}
    return {"files": files, "edited": edited}


def summary(data, observed):
    require(
        set(data) == {"before", "after", "ignored", "currency", "candidates", "counts"}
    )
    require(data["currency"] == "USD")
    counts = data["counts"]
    require(set(counts) == set(KINDS))
    require(
        all(
            type(n) is int and n >= 0
            for n in (
                *counts.values(),
                data["before"],
                data["after"],
                data["ignored"],
                data["candidates"],
            )
        )
    )
    require(data["before"] == data["after"] == observed["options"])
    require(data["ignored"] == observed["images"] * 2)
    require(data["candidates"] == counts["sale"] + counts["drop"])
    return counts


def validate(report):
    """Verify conservation of CSV records, SKU evidence, and comparison counts."""
    require(set(report) == {"files", "edited"})
    files = report["files"]
    require(set(files) == set(PINS))
    total = Counter()
    for name, pin in PINS.items():
        entry = files[name]
        require(set(entry) == {"sha256", "observed", "self"} and entry["sha256"] == pin)
        obs = entry["observed"]
        require(set(obs) == set(FIELDS) | {"columns"})
        require(all(type(v) is int and v >= 0 for v in obs.values()))
        n = obs["options"]
        require(0 < n <= obs["records"] < obs["bytes"])
        require(obs["records"] == n + obs["images"])
        require(n == obs["handles"] + obs["continuation"])
        require(n == obs["sku_unique"] + obs["sku_blank"] + obs["sku_duplicate"])
        require(obs["higher_reference"] + obs["nonhigher_reference"] <= n)
        require(obs["untracked"] + obs["positive_tracked"] <= n)
        require(obs["active_published"] + obs["no_status"] <= n)
        require(obs["no_status"] == (0 if name == CURRENT else n))
        counts = summary(entry["self"], obs)
        require(
            not any(
                counts[k] for k in ("sale", "drop", "badge", "new", "missing", "up")
            )
        )
        ambiguous = obs["sku_blank"] + obs["sku_duplicate"]
        require(counts["identity"] == 2 * ambiguous)
        require(counts["same"] == (obs["positive_tracked"] if name == CURRENT else 0))
        require(counts["bad"] <= obs["zero_price"])
        require(counts["same"] + counts["hold"] + counts["bad"] == obs["sku_unique"])
        require(sum(counts.values()) == n + ambiguous)
        total.update({key: obs[key] for key in FIELDS})
    edits = report["edited"]
    require(set(edits) == {"sale", "drop", "badge", "blocked"})
    obs = files[CURRENT]["observed"]
    for kind, test in edits.items():
        result = summary(test, obs)
        require(sum(result.values()) == obs["options"])
        require(
            test["candidates"]
            == (obs["positive_tracked"] if kind in ("sale", "drop") else 0)
        )
        if kind == "blocked":
            require(result["hold"] == obs["options"])
        else:
            require(result[kind] == obs["positive_tracked"])
            require(result["hold"] == obs["options"] - obs["positive_tracked"])
    return dict(total)


def check():
    raw = OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == SHA)
    data = json.loads(raw, object_pairs_hook=unique)
    validate(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--write", action="store_true")
    actions.add_argument("--crosscheck", action="store_true")
    args = parser.parse_args()
    if args.write:
        data = measure()
        validate(data)
        raw = (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()
        OUT.write_bytes(raw)
        print(hashlib.sha256(raw).hexdigest())
    else:
        data = check()
        if args.crosscheck:
            require(data == measure())
    print(json.dumps(validate(data), sort_keys=True))


if __name__ == "__main__":
    main()
