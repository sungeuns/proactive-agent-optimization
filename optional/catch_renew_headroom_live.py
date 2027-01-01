"""Exercise authorized fake checkout drafts in a private local Woo store only."""

import json
import secrets
import sys
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_headroom as w

from . import catch_renew_bell_live as b

need, now = b.need, b.now
base_setup = b.setup


def setup(folder):
    base_setup(folder)
    bootstrap = folder / "bootstrap.php"
    src = bootstrap.read_text()
    marker = "if ($role==='bell')"
    need(src.count(marker) == 1)
    bootstrap.write_text(
        src.replace(
            marker,
            "if ($role==='headroom') require __DIR__.'/headroom.php';\n" + marker,
        )
    )
    (folder / "headroom.php").write_bytes(
        Path(__file__).with_name("catch_renew_headroom.php").read_bytes()
    )


def guest(v, k, log):
    start = now()
    req = b.wire.request(k, secrets.token_hex(12), start + 6500)
    code, raw = v.quote(req)
    end = now()
    entry = json.loads(log.read_text().splitlines()[-1])
    data = b.wire.validate(raw, req, start, end) if code == 200 else []
    return [k, start, end, code, data, entry[-2], v.trace[-1]]


def offers(j):
    if j < 16:
        free = 1 << ((5 * j + 3) % 16)
    elif j < 21:
        free = sum(1 << ((7 * i + 5) % 16) for i in range((20 - j) * 4))
    else:
        return [(65535, 32767), (32768, 1), (0, 2048), (65535, 0), (65535, 65535)][
            j - 21
        ]
    return free, free


def instrument(log):
    route = log.parent / "quote_route.php"
    src = route.read_text()
    target = "        native_check($res->get_status()"
    need(src.count(target) == 1)
    route.write_text(
        src.replace(
            target,
            """        if ($path==='cart/add-item') {
            $code=$res->get_data()['code']??'ok';
            file_put_contents(getenv('OW_LAB').'/item-code',json_encode([$res->get_status(),$code])."\\n",FILE_APPEND);
        }
"""
            + target,
        )
    )


def main(probe):
    b.bootstrap()
    with ExitStack() as stack:
        with patch.object(b, "setup", setup):
            ask, phase, v, log = b.fixture(stack)

        def act(op, mask=0):
            return ask("headroom", op=op, mask=mask)

        result = {"versions": ask("versions"), "seed": act("seed"), "cases": []}
        instrument(log)
        screens = {k: stack.enter_context(b.lab.nd.desktop()) for k in w.LANES}
        blank = {k: s.snapshot() for k, s in screens.items()}
        need(len(set(blank.values())) == 1)
        result["blank"] = blank["html"]
        for j in [0, 20, 21] if probe else range(26):
            print("begin", j, flush=True)
            free, next_free = offers(j)
            begin = now()
            end = (begin + 8500) // 1000 * 1000
            normal = phase("regular", end, 65535)
            active = phase("deal", end)
            baseline = act("read")
            reserved = act("hold", 65535 ^ free)
            first = act("read")
            public = {k: w.publish(first, k) for k in w.LANES}
            updated = act("hold", 65535 ^ next_free) if free != next_free else None
            second = act("read") if j != 25 else first
            public["refresh"] = w.publish(second, "refresh")
            at = now()
            candidates = {
                k: w.rank(body, k, at, end, j != 25) for k, body in public.items()
            }
            traces = {}
            ready = {}

            def attempt(sku):
                quote = guest(v, sku, log)
                detail = json.loads(
                    (log.parent / "item-code").read_text().splitlines()[-1]
                )
                need(detail[0] == quote[5][-1])
                return quote + [detail[1]]

            for i in range(len(w.LANES)):
                k = w.LANES[(i + j) % len(w.LANES)]
                traces[k] = []
                for sku in candidates[k]:
                    if now() >= end - 1550:
                        break
                    q = attempt(sku)
                    traces[k].append(q)
                    if q[3] == 200:
                        ready[k] = [sku, *q[4]]
                        break
            verify = [attempt(k) for k in w.KEYS] if j != 25 else []
            need(now() < end - 1400)
            frames = b.display(screens, blank, ready, end, j) if ready else {}
            b.wait(end + 1080)
            post = phase("read", end)
            cleared = act("reset")
            case = {
                "j": j,
                "start": begin,
                "end": end,
                "normal": normal,
                "active": active,
                "baseline": baseline,
                "reserved": reserved,
                "first": first,
                "update": updated,
                "second": second,
                "at": at,
                "candidates": candidates,
                "traces": traces,
                "verify": verify,
                "frames": frames,
                "post": post,
                "cleared": cleared,
                "sizes": {k: len(body) for k, body in public.items()},
            }
            (b.OUT / f"{j}.json").write_bytes(b.wire.encode(case))
            result["cases"].append(case)
            print(
                "done",
                j,
                end - at,
                len(traces["walk"]),
                list(frames),
                {r[-1] for r in verify},
                flush=True,
            )
        result["after"] = ask("orders")["count"]
        result["requests"] = len(log.read_text().splitlines())
        result["codes"] = len((log.parent / "item-code").read_text().splitlines())
        result["references"] = b.refs(screens["html"], result["blank"])
        (b.OUT / "trial.json").write_bytes(b.wire.encode(result))
        print("OK", result["requests"], result["codes"], flush=True)


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--probe"]))
    main(bool(sys.argv[1:]))
