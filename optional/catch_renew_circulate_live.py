"""Private, concurrent guest processes and independent desktop displays."""

import base64
import hashlib
import json
import multiprocessing as mp
import sys
from contextlib import ExitStack, contextmanager
from unittest.mock import patch

from tools import offerwatch_renew_circulate as f

from . import catch_renew_shortlist_live as lab

b, s, ex, hr, wire, need, now = (
    lab.b,
    lab.s,
    lab.ex,
    lab.hr,
    lab.wire,
    lab.need,
    lab.now,
)
GROUPS = tuple((a, n) for n in (2, 4, 6, 8) for a in ("batch", "bits")) + (
    ("gzip", 6),
    ("html", 6),
    ("offers", 6),
)
SCREENS = ("html", "offers", "batch", "bits")
SPAN = 13500


def install(folder):
    lab.install(folder)
    router = folder / "lab-router.php"
    text = router.read_text()
    marker = 'file_put_contents("$dir/metrics"'
    need(text.count(marker) == 1)
    router.write_text(
        text.replace(
            marker,
            """if (($_SERVER['REQUEST_METHOD']??'')==='POST') {
    file_put_contents($dir.'/id-'.hash('sha256',file_get_contents('php://input')),json_encode($row));
}
"""
            + marker,
        )
    )


class Meter(b.lab.native.Verifier):
    def call_once(self, query):
        self.name = "id-" + hashlib.sha256(query).hexdigest()
        return super().call_once(query)

    def read_text(self):
        return (self.directory / self.name).read_text()


def listen(pipe, i, port, key, directory):
    wire.ITEMS = s.KEYS
    v = Meter(dict.fromkeys(s.KEYS), port, key)
    v.directory = directory
    pipe.send_bytes(b"ready")
    while True:
        msg = pipe.recv_bytes()
        if msg == b"stop":
            return
        if msg.startswith(b"@"):
            j, end, html, offers = json.loads(msg[1:])
            rows = s.w.rows(html, "html", end)
            other = s.w.rows(offers, "offers", end)
            tag = f.binding(j, end, rows)
            ranks = {
                "html": s.order(rows, *s.watch(j, i % 2)),
                "offers": s.order(other, *s.watch(j, i % 2)),
            }
            need(ranks["html"] == ranks["offers"])
            last = 0
            pipe.send_bytes(tag)
            continue
        arm = msg.decode()
        multi = arm == "batch"
        keys = ranks.get(arm, ranks["offers"])
        size = 0
        if j == 19:
            keys = []
        elif arm in ("bits", "gzip"):
            data = pipe.recv_bytes()
            size = 4 + len(data)
            last, keys = f.choose(data, tag, last, now(), end, keys)
        elif not multi:
            keys = keys[:1]
        start = now()
        query = lab.ask_cart(v, v, keys, multi) if keys else None
        pipe.send_bytes(wire.encode([i, size, start, query, now()]))


@contextmanager
def workers(v, log):
    ctx = mp.get_context("spawn")
    channels = []
    jobs = []
    try:
        for i in range(8):
            parent, child = ctx.Pipe()
            p = ctx.Process(target=listen, args=(child, i, v.port, v.key, log.parent))
            p.start()
            child.close()
            jobs.append(p)
            channels.append(parent)
        for link in channels:
            need(link.poll(15) and link.recv_bytes() == b"ready")
        yield channels
        for link in channels:
            link.send_bytes(b"stop")
        for p in jobs:
            p.join(4)
            need(p.exitcode == 0)
    finally:
        for link in channels:
            link.close()
        for p in jobs:
            if p.is_alive():
                p.terminate()
                p.join(2)


def group(arm, n, j, channels, v, log, tag, ready):
    begin = now()
    entry = None
    if j != 19 and arm in ("bits", "gzip"):
        entry = ex.request(v, log, "one")
        data = f.message(tag, entry[1], base64.b64decode(entry[5], validate=True), arm)
    for link in channels[:n]:
        link.send_bytes(arm.encode())
        if entry:
            link.send_bytes(data)
    results = []
    for i, link in enumerate(channels[:n]):
        need(link.poll(10))
        r = json.loads(link.recv_bytes())
        need(r[0] == i)
        results.append(r)
        if n == 6 and arm in SCREENS and r[3] and lab.choice([r[3]]):
            ans = r[3][5]
            ready[str(i) + "-" + arm] = [ans[1], *ans[3:6]]
    return [arm, n, begin, entry, results, now()]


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

        d = {"versions": ask("versions"), "seed": act("seed"), "cases": []}
        lab.ask_cart(v, log, list(reversed(s.KEYS)), True)
        ex.request(v, log, "one")
        channels = stack.enter_context(workers(v, log))
        lanes = [str(i) + "-" + arm for i in range(6) for arm in SCREENS]
        screens = {k: stack.enter_context(b.lab.nd.desktop()) for k in lanes}
        blank = {k: v.snapshot() for k, v in screens.items()}
        need(len(set(blank.values())) == 1)
        d["blank"] = blank[lanes[0]]
        for k, screen in screens.items():
            notice = b.show(screen, s.KEYS[0], 99000)
            digest = b.lab.stable(screen, blank[k])
            screen.close(notice)
            need(b.lab.stable(screen, digest) == blank[k])
        for j in [0, 1, 17, 19] if probe else range(20):
            print("begin", j, flush=True)
            x, y, z = s.states(j)
            start = now()
            end = (start + SPAN) // 1000 * 1000
            c = {
                "j": j,
                "start": start,
                "end": end,
                "normal": phase("regular", end, 65535),
                "active": phase("deal", end),
                "a": act("hold", 65535 ^ x),
                "source": act("read"),
            }
            html, offers = [
                s.w.publish(c["source"], name) for name in ("html", "offers")
            ]
            init = b"@" + wire.encode([j, end, html, offers])
            tag = f.binding(j, end, s.w.rows(html, "html", end))
            for link in channels:
                link.send_bytes(init)
            for link in channels:
                need(link.poll(4) and link.recv_bytes() == tag)
            c["b"] = act("hold", 65535 ^ y) if x != y else None
            c["revoked"] = now() if j == 19 else None
            c["c"] = act("hold", 65535 ^ z) if y != z else None
            ready = {}
            offset = j % len(GROUPS)
            c["groups"] = [
                group(arm, n, j, channels, v, log, tag, ready)
                for arm, n in GROUPS[offset:] + GROUPS[:offset]
            ]
            c["oracle"] = [hr.guest(v, k, log) for k in s.KEYS] if j != 19 else []
            c["shown"] = now()
            print("display", j, end - c["shown"], len(ready), flush=True)
            need(end - c["shown"] > 1800)
            c["frames"] = b.display(screens, blank, ready, end, j) if ready else {}
            b.wait(end + 1080)
            c["post"] = phase("read", end)
            c["reset"] = act("reset")
            d["cases"].append(c)
            (b.OUT / f"{j}.json").write_bytes(wire.encode(c))
        d["references"] = b.refs(screens[lanes[0]], d["blank"])
        d["after"] = ask("orders")["count"]
        d["count"] = len(log.read_text().splitlines())
        (b.OUT / "trial.json").write_bytes(wire.encode(d))
        print("OK", d["count"], flush=True)


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--probe"]))
    run(bool(sys.argv[1:]))
