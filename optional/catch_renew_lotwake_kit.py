"""Build the tested local app without hidden dependencies."""

import sys

from . import catch_renew_lotkeep_kit as previous
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

SCOPE = previous.SCOPE
CONFIG = previous.CONFIG
KIT = ROOT / "artifacts/OfferWatch-LotWake.zip"


def app():
    files = {
        "tools/__init__.py": b"",
        "__main__.py": b"from tools.offerwatch_renew_lotwake_mcp import main\nraise SystemExit(main())\n",
    }
    for part in (
        *previous.prior.PARTS,
        "renew_lotsync_group",
        "renew_lotkeep",
        "renew_lotkeep_mcp",
        "renew_lotwake",
        "renew_lotwake_mcp",
    ):
        name = f"tools/offerwatch_{part}.py"
        files[name] = source(name)
    return _zip(files)


def examples():
    from . import catch_renew_lotwake as audit

    doc = audit.load("first")
    samples = {}
    episodes = []
    for j in range(0, len(doc["rows"]), 4):
        rows = doc["rows"][j : j + 4]
        name, delay, _ = rows[0]["step"]
        if delay:
            continue
        inputs = []
        for row in rows:
            item = audit.lab.input_row(row["store"])
            item["observed"] -= rows[0]["store"]["after"] // 1000
            if item["probes"]:
                item["probes"]["observed"] = item["observed"]
            inputs.append(item)
        samples[name] = inputs
        checks = [r["store"]["carts"][0]["cart"] or "blocked" for r in rows[:3]]
        public = []
        for i in (0, 2):
            ok, amount = audit.lab.lab.prior.prior.options(
                rows[i]["store"], "html", (2, 1)
            )
            public.append(amount if ok else "blocked")
        episodes.append({"observations": inputs[:3], "html": public, "checks": checks})
    need(len(samples) == 12 and len(episodes) == 12)
    return samples, episodes


def bundle():
    from .catch_renew_lotwake import keep

    samples, episodes = examples()
    return _zip(
        {
            "LotWake.pyz": app(),
            "start.py": source("tools/offerwatch_renew_lotwake_demo.py"),
            "shadow.py": source("tools/offerwatch_renew_lotwake_shadow.py"),
            "profiles.json": keep.encode(CONFIG),
            "sample.json": keep.encode(samples),
            "episodes.jsonl": b"".join(keep.encode(r) + b"\n" for r in episodes),
            "open.json": keep.encode(samples["priceGap"][0]),
            "high.json": keep.encode(samples["priceGap"][1]),
            "실습.html": source("docs/renew-lotwake.ko.html"),
            "사용법.ko.md": source("pilot/renew-lotwake.ko.md").replace(
                b"../docs/renew-lotwake.ko.html", "실습.html".encode()
            ),
        }
    )


if __name__ == "__main__":
    raw = bundle()
    if sys.argv[1:] == ["--write"]:
        with KIT.open("xb") as f:
            f.write(raw)
    for p in (KIT, ROOT / KIT.name):
        if p.exists():
            need(p.read_bytes() == raw)
    print(KIT.name, len(raw), sha(raw))
