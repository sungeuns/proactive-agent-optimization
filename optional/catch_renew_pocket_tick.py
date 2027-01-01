"""A host-controlled local callback. Only the empty loopback namespace can run this."""

import gzip
import http.client
import json
import socket
import sys
from pathlib import Path

sys.path.insert(0, "/app.pyz")
from tools import offerwatch_renew_pocket_woo as woo

base = Path("/tmp/home/watch")
watch, need = woo.watch, woo.need


def run():
    need([name for _, name in socket.if_nameindex()] == ["lo"])
    need(str(watch.__file__).startswith("/app.pyz/"))
    raw = base / "task"
    if not raw.is_file():
        return
    j, port, secret, pid, key, feed = json.loads(raw.read_bytes())
    out = base / f"result{j}"
    if out.exists():
        return
    path = base / "device.db"
    calls = []

    def call(route, headers, body=None):
        need(route in ("cart", "cart/update-customer", "cart/add-item"))
        client = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
        try:
            request = {
                "Content-Type": "application/json",
                "X-OW-Lab": secret,
                "Accept-Encoding": "gzip",
                **headers,
            }
            client.request(
                "GET" if body is None else "POST",
                "/wp-json/wc/store/v1/" + route,
                None if body is None else watch.p.pack(body),
                request,
            )
            res = client.getresponse()
            calls.append(res.status)
            need(res.getheader("Content-Encoding") == "gzip")
            for name in ("Nonce", "Cart-Token"):
                if res.getheader(name):
                    headers[name] = res.getheader(name)
            return json.loads(gzip.decompress(res.read(2**20))), res.status
        finally:
            client.close()

    start = watch.now()
    a = watch.sync(path, feed)
    amounts = None
    state = a["status"]
    if state == "ask":
        amounts, b = woo.verify(path, a, call, key, pid)
        state = b["status"]
    result = [j, start, watch.now(), a["status"], state, amounts, calls]
    tmp = base / "stage"
    tmp.write_text(watch.p.pack(result))
    tmp.replace(out)


if __name__ == "__main__":
    run()
