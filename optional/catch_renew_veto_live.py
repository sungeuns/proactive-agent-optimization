"""Measure withdrawal lag with one real hold callback in a disposable loopback lab."""

import json
import socket
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from unittest.mock import patch

from . import catch_renew_rebound_live as lab

h, b, w, need, now = lab.h, lab.b, lab.w, lab.need, lab.now
ARMS = ("any", "only", "rescue", "verify", "tick")
MODES = ("direct", "slow", "lost", "old", "other", "late")
PATH = "/tmp/ow-veto.sock"
EMIT = """
    $loc=getenv('OW_LAB').'/counter';
    $seq=1+(is_file($loc)?(int)file_get_contents($loc):0);
    file_put_contents($loc,(string)$seq);
    for($i=0;$i<16;$i++) if($mask===(1<<$i)){
        $p=hr_item($i);
        hr_need(wc_get_held_stock_quantity($p)===1 && $p->get_stock_quantity()===1);
        $data=json_encode([$p->get_sku(),$seq,hr_time()]);
        $conn=stream_socket_client('unix:///tmp/ow-veto.sock',$error,$reason,2);
        hr_need($conn && fwrite($conn,$data)===strlen($data));
        fclose($conn);
    }
"""


def setup(folder):
    h.setup(folder)
    p = folder / "headroom.php"
    marker = "->reserve_stock_for_order($o,10);"
    text = p.read_text()
    need(text.count(marker) == 1)
    p.write_text(text.replace(marker, marker + EMIT))


def receive(listener):
    with listener.accept()[0] as conn:
        conn.settimeout(2)
        with conn.makefile("rb") as stream:
            data = stream.read(128)
        got = now()
    value = json.loads(data)
    need(b.wire.encode(value) == data)
    return [value, got, len(data)]


def run(probe):
    b.bootstrap()
    with ExitStack() as stack:
        server = stack.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
        server.settimeout(5)
        server.bind(PATH)
        server.listen(2)
        with patch.object(b, "setup", setup):
            ask, phase, v, log = b.fixture(stack)

        def act(mask):
            return ask("headroom", op="hold", mask=mask)

        end = (now() // 1000 + 240) * 1000
        d = {
            "versions": ask("versions"),
            "seed": ask("headroom", op="seed", mask=0),
            "end": end,
            "normal": phase("regular", end, 65535),
            "active": phase("deal", end),
            "cases": [],
        }
        screens = {arm: stack.enter_context(b.lab.nd.desktop()) for arm in ARMS}
        blank = d["blank"] = screens["any"].snapshot()
        pool = stack.enter_context(ThreadPoolExecutor(1))
        for screen in screens.values():
            ref = lab.show(screen, w.KEYS[0], 99000)
            digest = b.lab.stable(screen, blank)
            screen.close(ref)
            need(b.lab.stable(screen, digest) == blank)
        with patch.object(lab, "ARMS", ARMS):
            for j in range(2 if probe else 36):
                mode = MODES[j % 6]
                i = (j * 5 + 3) % 16
                sku = w.KEYS[i]
                c = {
                    "j": j,
                    "start": now(),
                    "seed": act(1 << i),
                    "old": receive(server),
                    "released": act(0),
                    "quote": h.guest(v, sku, log),
                }
                need(c["quote"][3] == 200)
                total = c["quote"][4][-1]
                ids = {}
                commands = c["actions"] = []
                shift = j % len(ARMS)
                lanes = ARMS[shift:] + ARMS[:shift]
                with lab.monitor(screens, blank, c):
                    b.wait(now() + 65)
                    c["show"] = now()
                    for a in lanes:
                        lab.toggle(screens, ids, a, commands, True, sku, total)
                    b.wait(c["show"] + 220)
                    need(all(s.snapshot() != blank for s in screens.values()))
                    if mode == "old":
                        message = c["old"]
                        task = None
                    else:
                        item = (i + 1) % 16 if mode == "other" else i
                        task = pool.submit(act, 1 << item)
                        message = receive(server)
                    c["signal"] = message
                    delay = {"slow": 180, "late": 500}.get(mode, 0)
                    b.wait(message[1] + delay)
                    c["seen"] = now()
                    if mode != "lost":
                        key, seq, _stamp = message[0]
                        for a in lanes:
                            if a == "any" or (
                                a in ("only", "rescue")
                                and key == sku
                                and seq > c["old"][0][1]
                            ):
                                lab.toggle(screens, ids, a, commands, False, sku, None)
                        q = c["check"] = h.guest(v, sku, log)
                        if q[3] != 200:
                            lab.toggle(
                                screens, ids, "verify", commands, False, sku, None
                            )
                    c["hold"] = task.result() if task else None
                    need(now() < c["show"] + 1390)
                    b.wait(c["show"] + 1400)
                    q = c["tick"] = h.guest(v, sku, log)
                    if q[3] != 200:
                        for a in lanes:
                            if a in ("tick", "rescue", "verify"):
                                lab.toggle(screens, ids, a, commands, False, sku, None)
                    b.wait(now() + 220)
                    c["stop"] = now()
                    c["clear"] = []
                    for a in lanes:
                        lab.toggle(screens, ids, a, c["clear"], False, sku, None)
                    b.wait(now() + 120)
                    need(all(s.snapshot() == blank for s in screens.values()))
                c["reset"] = act(0)
                need(now() < end)
                d["cases"].append(c)
                (b.OUT / f"{j}.json").write_bytes(b.wire.encode(c))
                print(
                    j,
                    mode,
                    c["seen"] - message[0][2],
                    c["tick"][2] - c["show"],
                    flush=True,
                )
        d["references"] = b.refs(screens["any"], blank)
        d["after"] = ask("orders")["count"]
        d["count"] = len(log.read_text().splitlines())
        (b.OUT / "trial.json").write_bytes(b.wire.encode(d))
        print("OK", d["count"], flush=True)


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--probe"]))
    run(bool(sys.argv[1:]))
