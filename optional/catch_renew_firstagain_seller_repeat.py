"""Additional locally measured duplicate commit experiment in a new store."""

import json
import socket
import tempfile
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstagain_seller_live as lab

ACTION = """
if ($op==='joint') {
    $id=get_option('ow_ib_ids')[0];
    $p=wc_get_product($id);
    $p->set_sale_price((string)$input['price']);
    $p->set_price((string)$input['price']);
    ib_ok($p->save()===$id);
    ib_shipping(110000,$input['fee']);
    $commits=[];
    for ($i=0;$i<=$input['repeat'];$i++) {
        $doc=ow_firstagain_publish($id,$input['until']);
        ib_ok($doc && $doc['sku']==='INBOX-0' && $doc['currency']==='KRW');
        $commits[]=end($doc['rows']);
    }
    ow_reply($commits);
}
"""


def observe(ask):
    def call(op, **kwargs):
        return ask("firstinbox", op=op, **kwargs)

    data = {
        "versions": ask("versions"),
        "seed": call("seed", prices=[95000]),
        "trials": [],
    }
    until = data["seed"]["end"]

    def edit(price, fee, n=0):
        return call("joint", price=price, fee=fee, repeat=n, until=until)

    data["first"] = edit(95000, 5000)
    data["baseline"] = call("prime", slot=0)
    for n in range(11):
        for flag in [n % 2, 1 - n % 2]:
            observed = {"duplicates": n, "extraWon": flag}
            observed["inside"] = edit(98000, 2000 + flag)
            observed["truth"] = call("fresh", slot=0)
            observed["back"] = edit(95000, 5000, n)
            observed["resume"] = call("return", slot=0)
            data["trials"].append(observed)
    data["orders"] = call("end")
    return data


def measure():
    if socket.if_nameindex() != [(1, "lo")] or Path.cwd() != Path("/lab"):
        raise RuntimeError("Use the seller lab launcher")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        lab.prepare(path)
        bridge = path / "store.php"
        token = "$op=$input['op'];"
        source = bridge.read_text()
        if source.count(token) != 1:
            raise ValueError("Unknown bootstrap")
        bridge.write_text(source.replace(token, token + ACTION))
        with (
            patch.object(lab.runtime, "HERE", path),
            lab.runtime.store("UTC", bytecode=True) as ask,
        ):
            return observe(ask)


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
