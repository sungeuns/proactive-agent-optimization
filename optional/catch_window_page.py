"""Deterministic local bundle with a schedule sandbox and exact evidence."""

import base64
import io
import itertools
import json
import sys
import zipfile

from tools import offerwatch_catch_gap_cli as discover
from tools import offerwatch_catch_window_cli as cli

from . import catch_batch_kit as closing
from . import catch_gap_live as hidden
from . import catch_window as trial
from . import catch_window_jitter as jitter
from . import catch_window_live as live

w, need, ROOT = trial.w, trial.need, trial.ROOT
ARCHIVE = "OfferWatch-CheckPlan.zip"
OUT = ROOT / "artifacts" / ARCHIVE
PAGE = ROOT / "docs/catch-window.ko.html"
GUIDE = ROOT / "pilot/catch-window.ko.md"


def package():
    example = cli.samples(1893456000000)
    shop = hidden.lab
    observed = json.loads(shop.FILE.read_bytes())
    shop.exact(shop.verify(observed), observed["summary"])
    sample = observed["rows"][2]
    stock = {r["sku"]: r["is_in_stock"] for r in w.read(sample["raw"].encode())}
    bills = {
        b["sku"]: {k: b[k] for k in ("sku", "qty", "unit", "total", "fee", "on_sale")}
        | {"stock": stock[b["sku"]]}
        for b in sample["carts"]
        if b["on_sale"]
    }
    files = {
        "__main__.py": b"from tools.offerwatch_catch_window_cli import main\nraise SystemExit(main())\n",
        "tools/__init__.py": b"",
        "START.ko.md": GUIDE.read_bytes(),
        "DISCOVER.ko.md": (ROOT / "pilot/catch-gap.ko.md").read_bytes(),
        "STORE.ko.md": (ROOT / "pilot/catch-gap-shop.ko.md").read_bytes(),
        "END.ko.md": closing.GUIDE.read_bytes(),
        "NOTICE.ko.md": closing.NOTICE_GUIDE.read_bytes(),
        "POOL.ko.md": closing.POOL_GUIDE.read_bytes(),
        "FARE.ko.md": closing.FARE_GUIDE.read_bytes(),
        closing.FARE_HELPER.name: closing.FARE_HELPER.read_bytes(),
        "ECHO.ko.md": closing.ECHO_GUIDE.read_bytes(),
        "SEEN.ko.md": closing.SEEN_GUIDE.read_bytes(),
        "RENEW.ko.md": closing.RENEW_GUIDE.read_bytes(),
        closing.RENEW_HELPER.name: closing.RENEW_HELPER.read_bytes(),
        closing.ECHO_HELPER.name: closing.ECHO_HELPER.read_bytes(),
        closing.notice.HELPER.name: closing.notice.HELPER.read_bytes(),
        closing.NAME: closing.package(),
        "discover.json": (w.encode(discover.example(1893456000000)) + "\n").encode(),
        "products.json": sample["raw"].encode(),
        "bills.json": (w.encode(bills) + "\n").encode(),
        "WOO.ko.md": (ROOT / "pilot/catch-window-woo.ko.md").read_bytes(),
        live.lab.HELPER.name: live.lab.HELPER.read_bytes(),
        "windows.json": (w.encode(example["rows"]) + "\n").encode(),
        "windows.html": w.visible(example["rows"]).encode(),
        "review.json": (w.encode(example) + "\n").encode(),
        "forecast.json": (
            w.encode(example | {"offsets_ms": [-8000, 0, 8000]}) + "\n"
        ).encode(),
    }
    for suffix in ("", "_device", "_jitter", "_cli"):
        name = f"tools/offerwatch_catch_window{suffix}.py"
        files[name] = (ROOT / name).read_bytes()
    for suffix in ("", "_device", "_priority", "_catalog", "_cli"):
        name = f"tools/offerwatch_catch_gap{suffix}.py"
        files[name] = (ROOT / name).read_bytes()
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        for name, raw in files.items():
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, raw)
    return stream.getvalue()


def disclosure_sweep():
    """Change only what was disclosed. Assess on the same six windows after selection."""
    bounds = hidden.study.WINDOWS
    slots = hidden.study.SLOTS
    truth = trial.masks(bounds, slots)
    table = {}
    for n in range(len(bounds) + 1):
        for known in itertools.combinations(bounds, n):
            public = trial.masks(known, slots)
            reference = hidden.study.compare(public)["fill"]
            base = trial.covered(truth, reference)
            for rule, choose in (
                ("spread", hidden.gap.choose),
                ("opening", discover.agent.priority.by_first),
            ):
                for cap in (2, 3, 8):
                    plan = choose(public, 2, cap)
                    hits = trial.covered(truth, plan)
                    row = table.setdefault(
                        f"{n}-{rule}-{cap}",
                        {
                            "size": 0,
                            "better": 0,
                            "worse": 0,
                            "all_six": 0,
                            "hits": 0,
                            "base": 0,
                        },
                    )
                    row["size"] += 1
                    row["all_six"] += hits == 6
                    row["hits"] += hits
                    row["base"] += base
                    row["better"] += hits > base
                    row["worse"] += hits < base
    return table


def payload():
    def read(p):
        return json.loads(p.read_bytes())

    base = trial.verify(read(trial.FILE))
    measured = read(live.FILE)
    stats = live.verify(measured)
    scores = jitter.verify(read(jitter.FILE))
    demo = cli.samples(1893456000000)
    partial = read(hidden.FILE)
    reference = []
    for selection in range(1 << len(hidden.study.WINDOWS)):
        public = [b for i, b in enumerate(hidden.study.WINDOWS) if selection & (1 << i)]
        reference.append(
            hidden.study.compare(trial.masks(public, hidden.study.SLOTS))["fill"]
        )
    return {
        "closing": closing.panel(),
        "partial": {
            "reference": reference,
            "sweep": disclosure_sweep(),
            "live": hidden.verify(partial),
            "methods": partial["methods"],
            "demo": discover.example(1893456000000),
            "bounds": hidden.study.WINDOWS,
        },
        "demo": demo,
        "ranges": trial.GROUPS,
        "live": stats,
        "methods": measured["methods"],
        "mini": base["mini"]["totals"],
        "jitter": {
            s: {k: v["hits"] for k, v in jitter.totals(scores, s).items()}
            for s in jitter.SCENES
        },
    }


def render(kit):
    html = (ROOT / "tools/catch-window.html").read_text()
    code = (ROOT / "tools/catch-window-page.js").read_text()
    code += "\n" + (ROOT / "tools/catch-echo-page.js").read_text()
    code += "\n" + (ROOT / "tools/catch-seen-page.js").read_text()
    code += "\n" + (ROOT / "tools/catch-renew-page.js").read_text()
    code += "\n" + (ROOT / "tools/catch-renew-import.js").read_text()
    data = w.encode(payload())
    need("<" not in data and "</script" not in code)
    for mark, raw in (
        ("__KIT__", base64.b64encode(kit).decode()),
        ("__GUIDE__", base64.b64encode(GUIDE.read_bytes()).decode()),
        ("__LAB__", data),
        ("__CLIENT__", code),
    ):
        need(html.count(mark) == 1)
        html = html.replace(mark, raw)
    return html.encode()


def main():
    need(sys.argv[1:] in ([], ["--write"]))
    kit = package()
    html = render(kit)
    if sys.argv[1:]:
        OUT.parent.mkdir(exist_ok=True)
        OUT.write_bytes(kit)
        PAGE.write_bytes(html)
    need(PAGE.read_bytes() == html)
    for p in (OUT, ROOT / ARCHIVE):
        if p.is_file():
            need(p.read_bytes() == kit)
    print("Verified planner, HTML, CLI and approved Woo export", len(kit))


if __name__ == "__main__":
    main()
