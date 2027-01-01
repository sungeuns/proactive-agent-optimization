"""Agent process. Inputs are the public enrollment, its private quote channel and clock."""

import http.client
import json
import queue
import sys
import threading

from tools import offerwatch_renew_firstwake as pulse

need, now = pulse.need, pulse.millis
PERIOD = {"fast": 1000, "middle": 3000, "slow": 6000}
PAGES = {"html": "html", "json": "json", "mixed": "json", "guard": "json"}
WIRES = ("stream", "mixed", "guard")
MODES = (*PERIOD, "html", "json", *WIRES)


def get(port, path, body=None):
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        client.request("GET" if body is None else "POST", "/" + path, body)
        r = client.getresponse()
        data = r.read(131073)
        need(
            r.status == 200
            and len(data) <= 131072
            and int(r.getheader("Content-Length")) == len(data)
        )
        return data
    finally:
        client.close()


def listen(port, mode, notices, log):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=160)
    try:
        c.request("GET", "/watch/" + mode)
        r = c.getresponse()
        need(r.status == 200 and r.getheader("Content-Type") == "text/event-stream")
        log["connected"] = now()
        while line := r.readline(1024):
            need(
                line.startswith(b"data: ")
                and line.endswith(b"\n")
                and r.readline(2) == b"\n"
            )
            msg = json.loads(line[6:])
            log["frames"].append([now(), msg, len(line) + 1])
            notices.put(msg)
        log["eof"] = now()
    finally:
        c.close()


def run(port, mode, start, stop, phase, prior):
    need(mode in MODES and prior == 105000)
    watch = {
        "store": "trial",
        "sku": "INBOX-0",
        "enabled": True,
        "limit": 100000,
        "prior": prior,
    }
    log = {"mode": mode, "events": [], "started": now(), "frames": []}
    notices = thread = None
    if mode in WIRES:
        notices = queue.Queue()
        thread = threading.Thread(
            target=listen, args=(port, mode, notices, log), daemon=True
        )
        thread.start()
    if mode in PAGES:
        kind = PAGES[mode]
        page = get(port, "calendar/" + kind)
        log["page"] = page.decode()
        doc = pulse.plan.read(log["page"], kind)
        need((doc["asof"], doc["until"]) == (start // 1000, stop // 1000))
        timers = pulse.alarms(doc, "trial", backup=mode == "guard")
    elif mode in PERIOD:
        timers = list(range(start + phase, stop, PERIOD[mode]))
    else:
        timers = []
    log["ready"] = now()
    need(log["ready"] < start)
    log["timers"] = timers
    last = None
    for e in pulse.clock(timers, stop, "trial", notices):
        log["events"].append(e)
        if pulse.merge(e, last):
            e["skip"] = True
            continue
        last = now()
        e["sent"] = last
        raw = get(port, "cart/" + mode)
        e["reply"] = reply = json.loads(raw)
        e["received"] = now()
        e["before"] = watch["prior"]
        e["action"] = action = pulse.transition(watch, reply, e["received"])
        if action == "candidate":
            card = {
                "mode": mode,
                "key": "0",
                "sku": watch["sku"],
                "total": reply["total"],
                "until": reply["expires"],
            }
            e["screen"] = json.loads(get(port, "paint", json.dumps(card).encode()))
            if "shown" not in e["screen"]:
                continue
        if action != "hold":
            watch["prior"] = reply["total"]
    if thread:
        thread.join(timeout=6)
        need("eof" in log and log["connected"] < start)
    log["finished"] = now()
    return log


if __name__ == "__main__":
    print(json.dumps(run(**json.loads(sys.stdin.readline())), ensure_ascii=False))
