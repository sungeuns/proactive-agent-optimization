"""Same sale, independent interests and real private PHP guest routes. Lab only."""

import json
import secrets
import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_shortlist as s

from . import catch_renew_extend_live as ex

hr, b, need = ex.hr, ex.b, ex.need
now = b.now
wire = b.wire


def install(folder):
    ex.router(folder)
    target = folder / "quote_route.php"
    text = target.read_text()
    pairs = [
        (
            "native_check($q[0] === 'q1' && is_string($q[1]) && preg_match('/^WX-10[1-8]$/D', $q[1]));",
            "native_check(($q[0] === 'q1' && is_string($q[1]) && preg_match('/^WX-10[1-8]$/D', $q[1])) || ($q[0] === 'q2' && is_array($q[1])));",
        ),
        (
            "$status = 400;",
            """$status = 400;
if (str_starts_with(file_get_contents('php://input',false,null,0,6),'["q2",')) require __DIR__.'/choose.php';""",
        ),
    ]
    for k, v in pairs:
        need(text.count(k) == 1)
        text = text.replace(k, v)
    target.write_text(text)
    (folder / "choose.php").write_bytes(
        Path(__file__).with_name("catch_renew_shortlist.php").read_bytes()
    )


def ask_cart(v, log, keys, multi):
    need(keys and (multi or len(keys) == 1))
    t = now()
    nonce = secrets.token_hex(12)
    doc = [
        "q2" if multi else "q1",
        keys if multi else keys[0],
        "KR",
        "63122",
        1,
        nonce,
        t + 6000,
    ]
    raw = wire.encode(doc)
    need(len(raw) <= 256)
    v.trace = []
    status, reply = v.call_once(raw)
    u = now()
    metric = json.loads(log.read_text().splitlines()[-1])
    answer = json.loads(reply)
    if multi:
        need(
            status == 200
            and answer[0] == "q2"
            and answer[-1] == nonce
            and t <= answer[-2] <= u < doc[-1]
        )
        if answer[1] is None:
            need(answer[:-2] == ["q2", None, 0])
        else:
            need(
                answer[1] in keys
                and answer[2] == "KRW"
                and answer[6] is True
                and len(answer) == 9
            )
            need(answer[3] + answer[4] == answer[5] and answer[4] == 4000)
    elif status == 200:
        wire.validate(reply, raw, t, u)
    else:
        need(status == 502 and reply == wire.HOLD and metric[-2] == [200, 200, 400])
    return [
        keys,
        doc[0],
        t,
        u,
        status,
        answer[:-1] if status == 200 else answer,
        metric,
        v.trace[-1],
    ]


def choice(requests):
    if not requests:
        return []
    row = requests[-1]
    return [row[5][1]] if row[4] == 200 and row[5][1] else []


def run(probe):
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

        def act(op, mask=0):
            return ask("headroom", op=op, mask=mask)

        result = {"versions": ask("versions"), "seed": act("seed"), "cases": []}

        def read():
            return ex.request(v, log, "extra_brief")

        print(
            "warm",
            ask_cart(v, log, list(reversed(s.KEYS)), True)[4:6],
            len(ex.decode(read())),
            flush=True,
        )
        lanes = [str(g) + "-" + a for g in range(2) for a in s.ARMS]
        screens = {k: stack.enter_context(b.lab.nd.desktop()) for k in lanes}
        blank = {k: v.snapshot() for k, v in screens.items()}
        need(len(set(blank.values())) == 1)
        result["blank"] = blank[lanes[0]]
        for k, screen in screens.items():
            notice = b.show(screen, s.KEYS[0], 99000)
            digest = b.lab.stable(screen, blank[k])
            screen.close(notice)
            need(b.lab.stable(screen, digest) == blank[k])
        for j in [0, 9, 17] if probe else range(20):
            print("begin", j, flush=True)
            a, t, u = s.states(j)
            start = now()
            end = (start + 12500) // 1000 * 1000
            c = {
                "j": j,
                "start": start,
                "end": end,
                "normal": phase("regular", end, 65535),
                "active": phase("deal", end),
                "a": act("hold", 65535 ^ a),
                "source": act("read"),
            }
            ranks = [s.commands(c["source"], j, g, end) for g in range(2)]
            c["b"] = act("hold", 65535 ^ t) if a != t else None
            c["first"] = read()
            c["q"] = {}
            order = lanes[j % 18 :] + lanes[: j % 18]
            for key in order:
                g, arm = key.split("-")
                live = s.fresh(ex.decode(c["first"]), *s.watch(j, int(g)))
                initial = s.initial(arm, ranks[int(g)], live)
                rows = []
                if initial:
                    rows.append(ask_cart(v, log, initial, arm in ("bundle", "four")))
                if arm == "repair" and not choice(rows) and live:
                    rows.append(ask_cart(v, log, live[:1], False))
                c["q"][key] = [rows, []]
            c["revoked"] = now() if j == 19 else None
            c["c"] = act("hold", 65535 ^ u) if t != u else None
            c["second"] = read() if j != 19 else None
            ready = {}
            for key in order:
                g, arm = key.split("-")
                before, after = c["q"][key]
                live = (
                    s.fresh(ex.decode(c["second"]), *s.watch(j, int(g)))
                    if j != 19
                    else []
                )
                last, keep = s.final(arm, choice(before), live, ranks[int(g)], j != 19)
                if last:
                    after.append(ask_cart(v, log, last, arm == "last"))
                final = before if keep else after
                if choice(final):
                    ans = final[-1][5]
                    ready[key] = [ans[1], *ans[3:6]]
            c["oracle"] = [hr.guest(v, k, log) for k in s.KEYS] if j != 19 else []
            c["shown"] = now()
            need(c["shown"] < end - 1500)
            c["frames"] = b.display(screens, blank, ready, end, j) if ready else {}
            b.wait(end + 1080)
            c["post"] = phase("read", end)
            c["reset"] = act("reset")
            result["cases"].append(c)
            (b.OUT / f"{j}.json").write_bytes(wire.encode(c))
            print(
                "done",
                j,
                end - c["shown"],
                len(ready),
                [r[0] for r in ready.values()],
                flush=True,
            )
        result["references"] = b.refs(screens[lanes[0]], result["blank"])
        result["after"] = ask("orders")["count"]
        result["count"] = len(log.read_text().splitlines())
        (b.OUT / "trial.json").write_bytes(wire.encode(result))
        print("OK", result["count"])


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--probe"]))
    run(bool(sys.argv[1:]))
