"""Offline-only PHP persistence and isolated guest readbacks around split edits."""

import json
import socket
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_interleave as audit
from .woo import runtime


def trial(s, smoke):
    with runtime.store(bytecode=True) as ask:
        doc = {
            "index": s,
            "versions": ask("versions"),
            "seed": ask("interleave", op="setup"),
        }
        runs = []
        for direction, name in (
            [("price", "editing"), ("fee", "held_first"), ("price", "open")]
            if smoke
            else audit.specs(s)
        ):
            writes, quotes, history = [], [], []
            for step in audit.steps(s, direction, name):
                seq, field, p, f, batch, done, reserve, _release = step
                if seq == 2 and name in ("editing_wait", "long"):
                    time.sleep(1.2)
                w = ask("interleave", op="change", step=step)
                writes.append(w)
                if seq:
                    audit.need(
                        [e[1:] for e in w["events"]]
                        == [[field, p if field == "price" else f]]
                    )
                history.append([seq, batch, done, [p, f, int(reserve)]])
                q = ask("interleave", op="guest")
                audit.check_quote(q, history)
                quotes.append(q)
            terminal = ask("interleave", op="guest")
            audit.check_quote(terminal, history)
            quotes.append(terminal)
            runs.append(
                {
                    "direction": direction,
                    "name": name,
                    "writes": writes,
                    "quotes": quotes,
                }
            )
            print(
                s,
                direction,
                name,
                quotes[1]["cart"],
                quotes[3]["cart"],
                file=sys.stderr,
                flush=True,
            )
        doc.update(runs=runs, end=ask("interleave", op="close"))
        return doc


if __name__ == "__main__":
    if (
        Path.cwd() != Path("/lab")
        or [k for _, k in socket.if_nameindex()] != ["lo"]
        or sys.argv[1:] not in (["--smoke"], ["--run"])
    ):
        raise SystemExit(1)
    smoke = sys.argv[1:] == ["--smoke"]
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        src = (runtime.HERE / "bootstrap.php").read_text()
        tag = "if ($role==='discovery') {"
        if src.count(tag) != 1:
            raise ValueError("Unexpected bootstrap")
        (folder / "bootstrap.php").write_text(
            src.replace(
                tag,
                "if ($role==='interleave') require __DIR__.'/interleave.php';\n" + tag,
            )
        )
        for name, fp in [
            ("patch.php", runtime.HERE / "patch.php"),
            ("interleave.php", Path(__file__).with_name("catch_renew_interleave.php")),
        ]:
            (folder / name).write_text(fp.read_text())
        with patch.object(runtime, "HERE", folder):
            print(
                json.dumps(
                    [trial(s, smoke) for s in range(1 if smoke else 2)],
                    separators=(",", ":"),
                )
            )
