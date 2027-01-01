"""Retain DropGate's exact experiment host, replacing only the subscription policies."""

import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_dropgate_capture as live

PLAN = live.PLAN.with_name("catch-renew-dropgate-rescue-plan.ko.md")
LIB = live.LIB.with_name("offerwatch_renew_dropgate_recovery.js")
ADDON = live.JS.with_name("catch_renew_dropgate_rescue_client.js")


def sources():
    return live.sources() | {
        str(p.relative_to(live.ROOT)): live.sha256(p.read_bytes()).hexdigest()
        for p in (PLAN, LIB, ADDON, Path(__file__).resolve())
    }


def prepare(dest, shop):
    server = live.JS.read_text()
    template = live.JS.with_name("catch_renew_dropgate_client.js").read_text()

    def replace(s, a, b):
        if s.count(a) != 1:
            raise ValueError("template drift")
        return s.replace(a, b)

    def splice(s, a, b, new):
        return replace(s, s[s.index(a) : s.index(b, s.index(a))], new)

    opts = {
        str(j): [s["lead"] + 25, s["omit"]] for j, s in enumerate(live.design(shop), 1)
    }
    server = replace(
        server,
        "const first = await take();",
        "const first = await take();const writer=" + live.json.dumps(opts) + ";",
    )
    server = replace(
        server,
        'const body = "data: "',
        'if(v.op==="pending")[v.retry,v.blind]=writer[v.version];const body = "data: "',
    )
    server = replace(
        server,
        '"../tools/offerwatch_renew_dropgate.js",',
        '"gate.js","recover.js","addon.js",',
    )
    template = replace(
        template,
        "const modes = api.modes;",
        "const modes=window.OfferRecovery.strategies;",
    )
    template = replace(
        template,
        "api.initial(k, cap, base)",
        '({...api.initial("pause",cap,base),policy:k})',
    )
    template = replace(template, "mode: s.mode,", "mode:s.policy,")
    template = splice(
        template,
        "  function apply(s, v) {",
        "  await new Promise((ok, no)",
        "  const stream=listenForGate({api,states,track,load,now,delays,timers,heads,events,errors,publish,active:()=>active});\n",
    )
    template = splice(template, "  const repair = states", "  window.finishGate", "")
    (dest / "gate.js").write_bytes(live.LIB.read_bytes())
    (dest / "recover.js").write_bytes(LIB.read_bytes())
    (dest / "addon.js").write_bytes(ADDON.read_bytes())
    (dest / "catch_renew_dropgate_client.js").write_text(template)
    script = dest / "rescue.cjs"
    script.write_text(server)
    return script


def capture(shop, cases=None):
    live.HERE.mkdir(exist_ok=True, parents=True)
    with (
        tempfile.TemporaryDirectory(dir=live.HERE) as folder,
        patch.object(live, "JS", prepare(Path(folder), shop)),
    ):
        return live.capture(shop, cases)


def run():
    data = {"sources": sources(), "runs": []}
    for n in (1, 2):
        data["runs"].append(capture(n))
        if sources() != data["sources"]:
            raise ValueError("source drift")
        live.keep(data)


if __name__ == "__main__":
    if sys.argv[1:] != ["--live"]:
        raise SystemExit("explicit --live required")
    run()
