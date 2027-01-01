"""Reuse the lightweight sender. Swap only the third renderer inside each document."""

import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from . import catch_card as audit
from . import catch_card_fast_run as fast
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

run = fast.run
PLAN = ROOT / "research/catch-mount-plan.ko.md"
PLAN_SHA = "7c37718c93d797e6a5d8bdf503d2abc34e3499023adef8decc4a84e904d36b8c"
FILE = ROOT / "results/measured/catch-mount.json"
MOUNT = ROOT / "docs/catch-mount.js"

# Preserve the calibrated text, style and parent sections. In the third column
# return a detached paragraph and let the display owner install it with its key.
RENDER = """
        if (i % 3 === 2) {
          if (!renew) {
            // A new experiment is a separate watch. Never rebind an old slot.
            const fresh = document.createElement("section");
            c.replaceWith(fresh);
            cells[i] = c = fresh;
            if (OfferMount.bind(c, watch) !== "bound") throw Error("bind");
          }
          function build(card) {
            if (fail) throw Error("interrupted");
            return detached(card);
          }
          return OfferMount.create({ slot:c, clock, build });
        }
"""


def script():
    raw = fast.script().decode()
    head = 'const source = readFileSync(join(root, "docs/catch-surface.js"), "utf8");'
    need(raw.count(head) == 1)
    raw = raw.replace(
        head,
        head[:-1]
        + ' + "\\n" + readFileSync(join(root, "docs/catch-mount.js"), "utf8");',
    )
    painter = "    window.photo = (i, card) => {"
    insert = "      cells[i].append(line);"
    need(raw.count(painter) == raw.count(insert) == 1)
    raw = raw.replace(painter, "    const detached = (card) => {")
    raw = raw.replace(
        insert,
        """      return line;
    };
    window.photo = (i, card) => {
      const line = detached(card);
      cells[i].append(line);""",
    )
    start = raw.index("        if (i % 3 === 2) {")
    stop = raw.index("        return {\n          present(packet)", start)
    need("OfferSurface.create" in raw[start:stop])
    return (raw[:start] + RENDER + raw[stop:]).encode()


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    return {
        "plan": PLAN_SHA,
        "fixture": digest(canonical(fast.sources())),
        "runner": digest(Path(__file__).read_bytes()),
        "browser": digest(script()),
        "mount": digest(MOUNT.read_bytes()),
    }


def measure():
    audit.grade(audit.read())
    sig = sources()
    with tempfile.TemporaryDirectory() as tmp:
        bridge = Path(tmp) / "mounted.cjs"
        bridge.write_bytes(script())
        with patch.object(run, "SCRIPT", bridge):
            observed = run.measure()
    need(
        sig == sources()
        and observed["sources"] == run.sources() | {"browser": sig["browser"]}
    )
    return observed | {"sources": sig}


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    buf = canonical(measure())
    with FILE.open("xb") as stream:
        stream.write(buf)
    print(len(buf), digest(buf))
