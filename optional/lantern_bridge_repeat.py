"""Real time repeat with a 2.2s wait between registration and first campaign."""

import json
import tempfile
import time
from unittest.mock import patch

from . import lantern_bridge_run as trial


def sources():
    return trial.sources() | {
        p: trial.hashlib.sha256((trial.runtime.ROOT / p).read_bytes()).hexdigest()
        for p in (
            "optional/lantern_bridge_repeat.py",
            "research/lantern-bridge-repeat-plan.ko.md",
        )
    }


def run():
    raw = trial.exchange
    signature = sources()

    def complete(proc, data):
        response = raw(proc, data)
        if data == ["json_edges", 0, 0]:
            time.sleep(2.2)
        return response

    with patch.object(trial, "exchange", complete):
        obs = trial.run()
    trial.need(sources() == signature)
    return dict(obs, writer="bridge-repeat", sources=signature)


if __name__ == "__main__":
    doc = run()
    with tempfile.NamedTemporaryFile(
        prefix="ow-bridge-", suffix=".json", delete=False
    ) as f:
        f.write(
            (
                json.dumps(
                    doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                )
                + "\n"
            ).encode()
        )
        print(f.name)
