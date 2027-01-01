"""Second, separately metered comparison. All choices are at the final state."""

from contextlib import ExitStack, contextmanager
from unittest.mock import patch

from . import catch_renew_shortlist_live as lab

b, s, ex, hr = lab.b, lab.s, lab.ex, lab.hr
wire, need, now, ask_cart, install, choice = (
    lab.wire,
    lab.need,
    lab.now,
    lab.ask_cart,
    lab.install,
    lab.choice,
)
ARMS = ("plain", "public", "lean", "batch", "chunk")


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
        lanes = [str(g) + "-" + a for g in range(2) for a in ARMS]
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
            end = (start + 8500) // 1000 * 1000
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

            c["revoked"] = now() if j == 19 else None
            c["c"] = act("hold", 65535 ^ u) if t != u else None
            c["full"] = read() if j != 19 else None
            c["lean"] = ex.request(v, log, "one") if j != 19 else None
            c["q"] = {}
            ready = {}
            rows = ex.decode(c["lean"]) if j != 19 else []
            yes = {
                r["sku"]
                for r in rows
                if r["extensions"]["ow_lab"]["can_add_one"] is True
            }
            for k in lanes[j % 10 :] + lanes[: j % 10]:
                g, arm = k.split("-")
                calls = []
                keys = ranks[int(g)]["html"] if j != 19 else []
                if keys:
                    if arm == "plain":
                        batches = [keys[:1]]
                    elif arm == "public":
                        batches = [
                            s.fresh(ex.decode(c["full"]), *s.watch(j, int(g)))[:1]
                        ]
                    elif arm == "lean":
                        batches = [[x for x in keys if x in yes][:1]]
                    elif arm == "batch":
                        batches = [keys]
                    else:
                        batches = [keys[i : i + 4] for i in range(0, len(keys), 4)]
                    for group in batches:
                        if group:
                            calls.append(
                                ask_cart(v, log, group, arm in ("batch", "chunk"))
                            )
                        if choice(calls):
                            ans = calls[-1][5]
                            ready[k] = [ans[1], *ans[3:6]]
                            break
                c["q"][k] = calls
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
    run(False)
