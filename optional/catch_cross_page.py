"""Unconnected, reproducible single-file seller and agent exercise."""

import base64
import hashlib
import sys
from datetime import timedelta

from . import catch_cross as c

ROOT = c.ROOT
DEST = ROOT / "docs/catch-cross.ko.html"


def page():
    stocks = c.read()["fuels"]
    samples = {}
    for k, s in stocks["Unleaded"]["examples"].items():
        wake = s["wake"]
        samples[k] = {
            "rows": [[at - wake + c.DAY, v] for at, v in s["rows"]],
            "wake": c.DAY,
            "delay": s["delay"],
            "cap": s["cap"],
            "date": (c.EPOCH + timedelta(minutes=wake + 600)).strftime(
                "%Y-%m-%d %H:%M"
            ),
        }
    c.require(set(samples) == {"new", "stale", "expired", "changed"})
    data = {
        k: {"grid": p["grid"], "n": p["stats"]["included"]} for k, p in stocks.items()
    }
    engine = (ROOT / "tools/catch-cross.js").read_bytes()
    js = (ROOT / "tools/catch-cross-page.js").read_text(encoding="utf-8")
    source = c.encode(
        {"examples": samples, "data": data, "js": base64.b64encode(engine).decode()}
    ).decode()
    body = engine.decode("utf-8") + "\nconst market=" + source + ";\n" + js
    template = (ROOT / "tools/catch-cross.html").read_text(encoding="utf-8")
    c.require(
        "</script" not in body.lower()
        and template.count("@SCRIPT@") == template.count("@HASH@") == 1
    )
    doc = template.replace("@SCRIPT@", body)
    script = doc.split("<script>")[1].split("</script>")[0].encode()
    pin = base64.b64encode(hashlib.sha256(script).digest()).decode()
    return doc.replace("@HASH@", pin).encode()


if __name__ == "__main__":
    c.require(sys.argv[1:] in ([], ["--write"]))
    raw = page()
    if sys.argv[1:]:
        DEST.write_bytes(raw)
    c.require(DEST.read_bytes() == raw)
    print("Price windows, study and client verified")
