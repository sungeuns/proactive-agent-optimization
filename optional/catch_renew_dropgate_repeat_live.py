"""Re-send a notice or version on the same SSE connection on every write."""

import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_dropgate_rescue_live as follow
from .catch_renew_dropgate_rescue_live import live

ADDON = follow.ADDON.with_name("catch_renew_dropgate_repeat_client.js")
PLAN = follow.PLAN.with_name("catch-renew-dropgate-repeat-plan.ko.md")
MODES = (
    "clean",
    "silent",
    "poll",
    "copy",
    "stamp",
    "outage",
    "late",
    "long",
    "fallback",
)


def sources():
    return follow.sources() | {
        str(p.relative_to(live.ROOT)): live.sha256(p.read_bytes()).hexdigest()
        for p in (PLAN, ADDON, Path(__file__).resolve())
    }


REPEAT = r"""
        function deliver(op,delay) {
          const pending=v.op==="pending";
          const extra={op,version:v.version,pending,lost:writer[v.version][1]};
          if(!pending && op==="repeat"){extra.html=v.html;extra.stock=v.stock;}
          const small={op,version:v.version,pending};
          const pack=x=>"data: "+JSON.stringify(x)+"\n\n";
          setTimeout(()=>{
            const message=pack(extra);
            copies.push({...small,at:Date.now(),bytes:Buffer.byteLength(message),compact:Buffer.byteLength(pack(small))});
            client.write(message);
          },delay);
        }
        if(v.op==="pending")deliver("repeat",5);
        if(v.op==="save"){deliver("repeat",25);deliver("ping",100);}
"""


def prepare(dest, shop):
    script = follow.prepare(dest, shop)
    (dest / "addon.js").write_bytes(ADDON.read_bytes())
    client = dest / "catch_renew_dropgate_client.js"

    def modify(path, replacements):
        s = path.read_text()
        for a, b in replacements:
            if s.count(a) != 1:
                raise ValueError("template drift")
            s = s.replace(a, b)
        path.write_text(s)

    modify(
        script,
        [
            ("const errors = [],", "const errors = [], copies=[],"),
            ("              requests,", "              copies,requests,"),
            ("client.write(body);", "client.write(body);" + REPEAT),
        ],
    )
    modify(
        client,
        [
            ("window.OfferRecovery.strategies", live.json.dumps(MODES)),
            (
                "return { modes, cap, stop,",
                "return { echoes:window.gateEchoes,modes, cap, stop,",
            ),
        ],
    )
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
