"""Matched sequential q2 messages. The decoder exists only in a private PHP lab."""

import json
from contextlib import ExitStack, contextmanager
from unittest.mock import patch

from . import catch_renew_shortlist_live as lab

b, s, hr, wire, need, now = lab.b, lab.s, lab.hr, lab.wire, lab.need, lab.now


def install(folder):
    lab.install(folder)
    route = folder / "quote_route.php"
    text = route.read_text()
    start = "    native_check(($q[0] === 'q1'"
    need(text.count(start) == 1)
    route.write_text(
        text.replace(
            start,
            """    if ($q[0]==='q2' && is_int($q[1])) {
        native_check($q[1]>0 && $q[1]<=65535);
        $keys=[];
        for ($i=15; $i>=0; --$i) {
            if ($q[1] & (1 << $i)) $keys[]='WX-'.(101+$i);
        }
        $q[1]=$keys;
    }
"""
            + start,
        )
    )


class Compact(b.lab.native.Verifier):
    def call_once(self, query):
        doc = json.loads(query)
        need(doc[0] == "q2" and sorted(set(doc[1]), reverse=True) == doc[1])
        doc[1] = sum(1 << s.KEYS.index(k) for k in doc[1])
        return super().call_once(wire.encode(doc))


def run():
    b.bootstrap()
    original = b.lab.native.store

    @contextmanager
    def store():
        with original() as fixture:
            install(fixture[-1].parent)
            yield fixture

    with ExitStack() as stack:
        with (
            patch.object(b, "setup", hr.setup),
            patch.object(b.lab.native, "store", store),
        ):
            ask, phase, v, log = b.fixture(stack)
        small = Compact(v.ids, v.port, v.key)

        def act(op, mask=0):
            return ask("headroom", op=op, mask=mask)

        end = (now() // 1000 + 240) * 1000
        d = {
            "versions": ask("versions"),
            "seed": act("seed"),
            "end": end,
            "normal": phase("regular", end, 65535),
            "active": phase("deal", end),
            "cases": [],
        }
        for j in range(20):
            z = s.states(j)[-1]
            c = {"hold": act("hold", 65535 ^ z), "source": act("read"), "queries": []}
            lists = [s.commands(c["source"], j, g, end)["offers"] for g in (0, 1)]
            for i in range(8):
                keys = lists[i % 2] if j != 19 else []
                order = (v, small) if (j + i) % 2 == 0 else (small, v)
                pair = (
                    [lab.ask_cart(client, log, keys, True) for client in order]
                    if keys
                    else []
                )
                c["queries"].append(pair)
            c["reset"] = act("reset")
            need(now() < end)
            d["cases"].append(c)
            print(j, now(), flush=True)
        d["after"] = ask("orders")["count"]
        d["count"] = len(log.read_text().splitlines())
        (b.OUT / "trial.json").write_bytes(wire.encode(d))
        print("OK", d["count"], flush=True)


if __name__ == "__main__":
    run()
