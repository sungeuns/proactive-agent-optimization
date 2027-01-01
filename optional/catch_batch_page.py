"""Check the packaged reader against complete, server-rendered Woo product pages."""

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_catch_batch_cli as cli

from . import catch_batch_kit as kit
from . import catch_field_woo as lab

FILE = kit.ROOT / "results/measured/catch-batch-page.json"
CASES = ("known", "reprice", "extend", "shift", "stock", "ended", "same_price", "draft")
need, exact, w = kit.check.need, kit.check.exact, kit.w


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def pins():
    return {
        p.name: sha(p.read_bytes())
        for p in (
            Path(__file__),
            lab.PHP,
            Path(lab.__file__),
            Path(cli.__file__),
            Path(cli.reader.__file__),
            Path(w.__file__),
        )
    }


def measure():
    results = []
    contents = kit.package()
    with (
        patch.object(lab.base, "Shop", lab.Shop),
        lab.base.store() as site,
        tempfile.TemporaryDirectory() as tmp,
    ):
        exe = Path(tmp) / kit.NAME
        exe.write_bytes(contents)
        for key in CASES:
            site.write([lab.CASES[key], None])
            if key == "draft":
                exact(site.call("draft"), {"status": "draft"})
            page = site.call("page")
            raw = page["body"].encode()
            trial = subprocess.run(
                [sys.executable, "-I", "-S", "-B", str(exe), "page", lab.SKU],
                input=raw,
                cwd=tmp,
                timeout=10,
                capture_output=True,
                check=False,
            )
            need(not trial.stderr and trial.returncode in (0, 2))
            result = w.read(trial.stdout)
            print(key, len(raw), trial.returncode, result, flush=True)
            parser = cli.Scripts()
            parser.feed(page["body"])
            parser.close()
            # Do not publish the HTML, checkout actions or arbitrary page contents.
            items = []
            if key != "draft":
                need(len(parser.blocks) == 1)
                obj = w.read("".join(parser.blocks[0]).encode())
                for member in obj["@graph"]:
                    if member["@type"] == "Product":
                        items.append(
                            {
                                k: v
                                for k, v in member.items()
                                if k in ("@context", "@type", "sku", "url", "offers")
                            }
                        )
                        for offer in items[-1]["offers"]:
                            offer.pop("checkoutPageURLTemplate", None)
                    else:
                        items.append({k: member[k] for k in ("@context", "@type")})
            results.append(
                {
                    "case": key,
                    "sha": sha(raw),
                    "size": len(raw),
                    "http": page["status"],
                    "theme": page["theme"],
                    "template": page["template"],
                    "graph": items,
                    "code": trial.returncode,
                    "decision": result,
                }
            )
    return {
        "sources": pins(),
        "versions": site.versions,
        "before": site.before,
        "after": site.after,
        "anchor": site.anchor,
        "results": results,
    }


def verify(doc):
    exact(doc["sources"], pins())
    exact(doc["before"], doc["after"])
    need(doc["before"]["orders"] == 0)
    anchor = w.num(doc["anchor"])
    for key, row in zip(CASES, doc["results"], strict=True):
        need(row["case"] == key and row["http"] == (404 if key == "draft" else 200))
        need(row["theme"] == "ipsum" and row["template"] == "template-canvas.php")
        need(
            10000 < row["size"] <= 2 * 1024 * 1024
            and len(bytes.fromhex(row["sha"])) == 32
        )
        price, begin, end, _, _ = lab.CASES[key]
        verdict = {"status": "hold"}
        if key == "draft":
            exact(row["graph"], [])
        else:
            exact([n["@type"] for n in row["graph"]], ["BreadcrumbList", "Product"])
            graph = {"@context": "https://schema.org/", "@graph": row["graph"]}
            need(all(n["@context"] == graph["@context"] for n in row["graph"]))
            body = (
                '<script type="application/ld+json">' + w.encode(graph) + "</script>"
            ).encode()
            if key == "ended":
                verdict = {"status": "no_discount", "unit": price, "sku": lab.SKU}
            elif key != "stock":
                verdict = {
                    "status": "timed",
                    "sku": lab.SKU,
                    "unit": price,
                    "start_ms": (anchor + begin) * 1000,
                    "end_ms": (anchor + end) * 1000,
                }
            try:
                replay = cli.audit(body, lab.SKU)
            except ValueError:
                need(key == "stock")
                replay = {"status": "hold"}
            exact(replay, verdict)
        exact(row["decision"], verdict)
        exact(row["code"], 2 if key in ("stock", "draft") else 0)
    return [r["decision"]["status"] for r in doc["results"]]


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--measure"], ["--replay"]))
    if sys.argv[1:]:
        evidence = measure()
        verify(evidence)
        if sys.argv[1] == "--measure":
            with FILE.open("x") as f:
                print(w.encode(evidence), file=f)
    print(verify(json.loads(FILE.read_bytes())))
