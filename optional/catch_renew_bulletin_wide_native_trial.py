"""Repeated, matched reads from one private, synthetic WooCommerce store."""

import json
import sys
import tempfile
import time
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_bulletin_native_live as lab
from . import catch_renew_bulletin_native_trial as http
from . import catch_renew_bulletin_wide_source as source

STAGES = (300, 301, 600, 1000)
ARMS = ("capped", "catalog", "wide")


def pins():
    base = lab.base
    files = (
        Path(__file__),
        Path(source.__file__),
        Path(http.__file__),
        Path(lab.__file__),
        lab.PHP,
        lab.PLUGIN,
        lab.ROOT / "research/catch-renew-bulletin-wide-native-plan.ko.md",
        lab.HERE / "catch_renew_bulletin_wide_native_run.sh",
        Path(base.__file__),
        base.BOOT,
        base.SERVER,
        Path(base.runtime.__file__),
    )
    return {
        str(p.relative_to(lab.ROOT)): sha256(p.read_bytes()).hexdigest() for p in files
    } | {"widePlugin": sha256(source.plugin()).hexdigest()}


def setup(d):
    # Only a marker file written by the lab operator selects one of two immutable
    # scripts. HTTP clients can neither set this selection nor choose a filename.
    marker = d / "select"
    marker.write_text("capped")
    (d / "capped.php").write_bytes(lab.PLUGIN.read_bytes())
    (d / "wide.php").write_bytes(source.plugin())
    loader = d / "choose.php"
    loader.write_text(
        """<?php
if (!defined('ABSPATH')) exit;
$study_root = '__LAB__';
if (file_get_contents($study_root.'/select') === 'wide') {
    require $study_root.'/wide.php';
} else {
    require $study_root.'/capped.php';
}
""".replace("__LAB__", str(d))
    )
    return loader, marker


def run(store, selection):
    command, port, key, ids = store
    t = int(time.time())
    versions = command("versions")
    initial = command("sessions")
    lab.need(initial["shape"] == [])
    for arm in ARMS:
        selection.write_text(arm)
        http.read(port, key, "catalog" if arm == "catalog" else "bulletin")
    offset = len(command("metrics"))
    prev = 0
    stages = []
    for index, n in enumerate(STAGES):
        command(
            "terms",
            ids=ids[prev:n],
            sale=95000 - index,
            start=t - 600 + index,
            end=t + 7200,
        )
        prev = n
        traces = []
        for client in range(3):
            first = (index + client) % 3
            for arm in ARMS[first:] + ARMS[:first]:
                selection.write_text(arm)
                events = http.read(
                    port, key, "catalog" if arm == "catalog" else "bulletin"
                )
                traces.append({"arm": arm, "client": client, "events": events})
        metrics = command("metrics")[offset:]
        cursor = 0
        for trace in traces:
            for event in trace["events"]:
                event["metrics"] = metrics[cursor]
                cursor += 1
        lab.need(cursor == len(metrics))
        offset += cursor
        stages.append(
            {
                "count": n,
                "emptySessions": command("sessions") == initial,
                "traces": traces,
            }
        )
        print(
            n,
            [
                (
                    trace["arm"],
                    [(e["rows"], e["bytes"], e["more"]) for e in trace["events"]],
                )
                for trace in traces[:3]
            ],
            file=sys.stderr,
            flush=True,
        )
    return {"base": t, "ids": ids, "versions": versions, "stages": stages}


def trial():
    refs = pins()
    with tempfile.TemporaryDirectory() as temp:
        loader, marker = setup(Path(temp))
        with patch.object(lab, "PLUGIN", loader), lab.shop(1000) as store:
            data = run(store, marker)
    lab.need(pins() == refs)
    return data | {"inputs": refs, "packages": lab.base.runtime.PACKAGES}


if __name__ == "__main__":
    print(json.dumps(trial(), separators=(",", ":")))
