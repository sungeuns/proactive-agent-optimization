"""Isolated real guest carts, exactly two synthetic destinations, no submitted order."""

import json
import secrets
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_headroom_live as h

b, need, now = h.b, h.need, h.now
wire = b.wire
POSTAL = ("63122", "04524")
KEY = "WX-101"


def setup(folder):
    h.setup(folder)
    base = folder / "headroom.php"
    anchor = "$begin=hr_time();"
    src = base.read_text()
    need(src.count(anchor) == 1)
    base.write_text(
        src.replace(
            anchor,
            "if($input['op']==='landed') require __DIR__.'/landed.php';\n" + anchor,
        )
    )
    (folder / "landed.php").write_bytes(
        Path(__file__).with_name("catch_renew_landed.php").read_bytes()
    )


def fixture(stack):
    with patch.object(b, "setup", setup):
        ask, phase, v, log = b.fixture(stack)
    route = log.parent / "quote_route.php"
    text = route.read_text()
    for old, new in (
        (
            "array_slice($q, 2, 3) === ['KR','63122',1]",
            "$q[2]==='KR' && in_array($q[3],['63122','04524'],true) && $q[4]===1",
        ),
        (
            "function native_amounts(string $sku)",
            "function native_amounts(string $sku,string $postal)",
        ),
        ("'postcode'=>'63122'", "'postcode'=>$postal"),
        ("['postcode'] === '63122'", "['postcode'] === $postal"),
        ("native_amounts($q[1])", "native_amounts($q[1],$q[3])"),
    ):
        need(text.count(old) == 1)
        text = text.replace(old, new)
    route.write_text(text)
    return ask, phase, v, log


def guest(v, log, g):
    need(type(g) is int and g in (0, 1))
    t = now()
    nonce = secrets.token_hex(12)
    request = ["q1", KEY, "KR", POSTAL[g], 1, nonce, t + 6500]
    v.trace = []
    code, raw = v.call_once(wire.encode(request))
    u = now()
    doc = json.loads(raw)
    metric = json.loads(log.read_text().splitlines()[-1])
    need(u < t + 6500)
    if code == 200:
        need(len(doc) == 9 and doc[:3] == ["q1", KEY, "KRW"] and doc[6] is True)
        need(all(type(x) is int and x >= 0 for x in doc[3:6]) and doc[3] > 0)
        need(doc[3] + doc[4] == doc[5] and t <= doc[7] <= u and doc[8] == nonce)
        need(metric[-2] == [200, 200, 201])
    else:
        need(code == 502 and raw == wire.HOLD and metric[-2] == [200, 200, 400])
    return [g, t, u, code, doc[3:6], metric[-2], v.trace[-1]]
