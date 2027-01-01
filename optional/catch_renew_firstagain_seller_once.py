"""Replay the same WooCommerce edits with a pre-commit sequence on retries."""

import json
import socket
import tempfile
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstagain_seller_repeat as repeat

lab = repeat.lab

CONTROL = """
if ($op==='controls') {
    $id=get_option('ow_ib_ids')[0];
    $rows=ow_firstagain_history($id);
    $n=end($rows)[0];
    $t=end($rows)[4];
    $r=[];
    foreach ([[$t,$n-2],[$t+1,$n-1],[$t,$n+1],[time(),$n],[$t,true]] as [$until,$before]) {
        $r[]=ow_firstagain_once($id,$until,$before);
    }
    $r[]=ow_firstagain_once($id,$t,$n-1);
    $r[]=ow_firstagain_once($id,$t,$n);
    $r[]=ow_firstagain_once($id,$t,$n-1);
    ow_reply($r);
}
"""


def measure():
    if socket.if_nameindex() != [(1, "lo")] or Path.cwd() != Path("/lab"):
        raise RuntimeError("Use the seller lab launcher")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        lab.prepare(path)
        bridge = path / "store.php"
        token = "$op=$input['op'];"
        source = bridge.read_text()
        action = repeat.ACTION
        changes = [
            (
                "$commits=[];",
                "$prior=ow_firstagain_history($id); $before=$prior ? end($prior)[0] : 0; $commits=[];",
            ),
            (
                "ow_firstagain_publish($id,$input['until'])",
                "ow_firstagain_once($id,$input['until'],$before)",
            ),
        ]
        for old, new in changes:
            if action.count(old) != 1:
                raise ValueError("Unknown publication")
            action = action.replace(old, new)
        if source.count(token) != 1:
            raise ValueError("Unknown bootstrap")
        (path / "once.php").write_bytes(
            (lab.HERE / "catch_renew_firstagain_seller_once.php").read_bytes()
        )
        bridge.write_text(
            source.replace(
                token, token + "require __DIR__.'/once.php';" + action + CONTROL
            )
        )
        with (
            patch.object(lab.runtime, "HERE", path),
            lab.runtime.store("UTC", bytecode=True) as ask,
        ):
            data = repeat.observe(ask)
            data["controls"] = ask("firstinbox", op="controls")
            data["final"] = ask("firstinbox", op="return", slot=0)
            data["orders"] = ask("firstinbox", op="end")
            return data


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
