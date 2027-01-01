"""Measure the cost of process startup, with a direct Python loop as control."""

import html
import json
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from . import catch_renew_clock as lab
from . import catch_renew_clock_cases as plan

ROOT = lab.capture.ROOT
OUT = lab.OUT.with_name("catch-renew-clock-speed.json")
COMMANDS = {"page.py": "_page", "batch.py": "_batch", "clock.py": ""}
RUNS = (
    ("single", "batch", "loop"),
    ("batch", "loop", "single"),
    ("loop", "single", "batch"),
)


def file_for(suffix):
    return ROOT / f"tools/offerwatch_renew_clock{suffix}.py"


def sources():
    return {
        name: lab.digest(file_for(suffix).read_bytes())
        for name, suffix in COMMANDS.items()
    } | {"trials": lab.PINS}


def document(sku, p, timed):
    price = plan.document(p, "html", timed)
    obj = {
        "@context": "https://schema.org/",
        "@type": "Product",
        "sku": sku,
        "offers": [p["offer"]],
    }
    payload = json.dumps(obj, ensure_ascii=False).replace("<", r"\u003c")
    return (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'"><title>OfferWatch</title></head>'
        f'<body><div class="product"><p class="price">{price}</p><span class="sku">{html.escape(sku)}</span></div>'
        f'<script type="application/ld+json">{payload}</script></body></html>'
    ).encode()


def inputs():
    for trial in ("first", "repeat"):
        for case in lab.load(trial)["cases"]:
            if case["scene"] in plan.MAIN:
                for k, product in case["sale"]["catalog"].items():
                    yield k, document(k, product, int(k[-1], 36) % 2 == 0)


def bench():
    corpus = list(inputs())
    results = []
    with tempfile.TemporaryDirectory() as d:
        base = Path(d)
        for key, suffix in COMMANDS.items():
            shutil.copyfile(file_for(suffix), base / key)
        manifest = []
        for i, (sku, body) in enumerate(corpus):
            file = f"item-{i}.html"
            (base / file).write_bytes(body)
            manifest.append({"sku": sku, "file": file})
        name = "manifest.json"
        (base / name).write_text(json.dumps(manifest))

        def call(*args):
            return subprocess.check_output(
                [sys.executable, "-I", "-S", "-B", *args], cwd=base, timeout=30
            )

        def run(method):
            if method == "single":
                return [
                    "Offer에만"
                    in call("page.py", "--sku", r["sku"], r["file"]).decode()
                    for r in manifest
                ]
            if method == "batch":
                report = json.loads(call("batch.py", name))
                lab.check(
                    report["counts"]["only_offer"] == report["counts"]["aligned"] == 48,
                    "batch outcomes",
                )
                return [r["decision"] == "only_offer" for r in report["rows"]]
            code = """import json,runpy,pathlib
inspect=runpy.run_path('page.py')['inspect_page']
files=json.loads(pathlib.Path('manifest.json').read_text())
answers=[inspect(pathlib.Path(p['file']).read_text(),p['sku']) for p in files]
assert all('Offer에만' in v or '마감 일치' in v for v in answers)
print(json.dumps(['Offer에만' in v for v in answers]))
"""
            return json.loads(call("-c", code))

        for order in RUNS:
            timing = {}
            for method in order:
                start = perf_counter_ns()
                answers = run(method)
                timing[method] = perf_counter_ns() - start
                lab.same(
                    answers,
                    [i % 2 == 1 for i in range(len(corpus))],
                    "misread template",
                )
            results.append(timing)
    return {
        "sources": sources(),
        "python": platform.python_version(),
        "bytes": sum(len(b) for _, b in corpus),
        "rows": len(corpus),
        "ns": results,
    }


def verify(doc):
    lab.same(doc["sources"], sources(), "command drift")
    lab.check(
        doc["rows"] == len(list(inputs())) == 96
        and doc["bytes"] == sum(len(v) for _, v in inputs()),
        "changed input",
    )
    lab.check(len(doc["ns"]) == 3, "rounds")
    for r, order in zip(doc["ns"], RUNS, strict=True):
        lab.check(
            tuple(r) == order and all(type(n) is int and n > 0 for n in r.values()),
            "timing",
        )
    return {m: median(r[m] for r in doc["ns"]) for m in RUNS[0]}


if __name__ == "__main__":
    if sys.argv[1:] == ["--measure"]:
        result = bench()
        verify(result)
        with OUT.open("x") as f:
            json.dump(result, f, indent=2)
    print(verify(json.loads(OUT.read_bytes())), lab.digest(OUT.read_bytes()))
