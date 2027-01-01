"""Build the offline Korean comparison from published cart measurements."""

import argparse
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "docs/tray.ko.html"
RESULTS = HERE.parent / "results"
PINS = {
    "measured/tray-wire.json": "f5c3de143cc087aa60f6cc7f05362658ea2459531b7618b8464806e28b2e6d95",
    "tray-history.json": "c63ab71dde6b040d305e028356d39cf56a325cc8b440d0fc3ad66f88c4b11342",
    "measured/tray-loss.json": "df01fdb789802615f29e0bde4314ff72b85e71762cd9b3f6d2718c07249a6c26",
}


def load(name):
    body = (RESULTS / name).read_bytes()
    if hashlib.sha256(body).hexdigest() != PINS[name]:
        raise ValueError(f"Unexpected measurement file: {name}")
    return json.loads(body)


def project():
    stores = load("measured/tray-wire.json")["stores"]
    history = load("tray-history.json")
    loss = load("measured/tray-loss.json")
    wire = {}
    for a, b in zip(stores[0]["cases"], reversed(stores[1]["cases"]), strict=True):
        if any(a[key] != b[key] for key in a if key != "timing"):
            raise ValueError("Non-timing fields differ between stores")
        timing = {
            key: [x["timing"][key] for x in (a, b)]
            for key in ("firstMs", "lastMs", "elapsedMs")
        }
        wire.setdefault(a["kind"], {})[a["batchSize"]] = {
            **timing,
            "total": a["total"],
            "private": a["privateBytes"],
            "requests": len(a["checks"]),
            "carts": a["cartCount"],
            "reports": len(a["reports"]),
        }
    model = {}
    for size, row in history["total"]["registered"].items():
        data = row["cases"]["always"]["item10"]
        model[size] = {
            "items": row["items"],
            "devices": row["devices"],
            "success": sum(data["successDays"]),
            "calls": history["summary"]["registered"][size]["always"]["item10"][
                "calls"
            ],
        }
    faults = [
        [x["batchSize"], x["loss"], x["retry"], x["cartCount"], *x["byStep"]]
        for x in loss["cases"]
    ]
    return {"wire": wire, "model": model, "caps": history["caps"], "faults": faults}


def build():
    data = json.dumps(project(), sort_keys=True, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    page = (HERE / "tray.html").read_text(encoding="utf-8")
    for name, body in (
        ("CSS", (HERE / "tray.css").read_text(encoding="utf-8")),
        ("APP", (HERE / "tray_ui.js").read_text(encoding="utf-8")),
        ("DATA", data),
    ):
        if page.count("{{" + name + "}}") != 1:
            raise ValueError(name)
        page = page.replace("{{" + name + "}}", body)
    return page.encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = build()
    if args.check:
        if OUT.read_bytes() != output:
            raise SystemExit("Run python3 -B -m tools.tray_page")
    else:
        OUT.write_bytes(output)
    print("OfferWatch tray", len(output), "bytes")


if __name__ == "__main__":
    main()
