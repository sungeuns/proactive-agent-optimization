"""Local, metered HTTPS pair. No external origin, auth, cookies or ordering."""

import re
from contextlib import ExitStack
from unittest.mock import patch

from tools import offerwatch_catch_detour as reader

from . import catch_signal_client as device
from . import catch_signal_lab as lab

wake, need = lab.wake, lab.need
MEDIA = {
    "api": "application/json",
    "feed": "application/json",
    "html": "text/html; charset=utf-8",
}
PATHS = {
    "api": "/wp-json/wc/store/v1/products/",
    "feed": "/offerwatch/price",
    "html": "/product/sku0000/",
}


class Handler(lab._HTTP):
    def do_GET(self):
        s = self.service
        if (
            not self.allowed()
            or "Content-Length" in self.headers
            or self.path != s.path
        ):
            return self.reject()
        body = s.read_product()
        s.count("revision")
        if not body:
            s.count("busy")
            return self.reply(503, "text/plain", b"")
        self.reply(200, MEDIA[s.mode], body)

    def do_POST(self):
        if self.path != "/check":
            return self.reject()
        super().do_POST()


class Route(device.Link):
    def __init__(self, path, service):
        service.trust(path)
        super().__init__(path)
        self.target = service.path
        self.mode = service.mode

    def get(self):
        try:
            conn = self.open()
            conn.request("GET", self.target, headers={"Cache-Control": "no-store"})
            with conn.getresponse() as r:
                h = r.headers
                need(r.status == 200 and h.get_all("Cache-Control") == ["no-store"])
                need(h.get_all("Content-Type") == [MEDIA[self.mode]])
                need("Content-Encoding" not in h and "Transfer-Encoding" not in h)
                size = h.get_all("Content-Length", [])
                need(len(size) == 1 and re.fullmatch(r"[1-9][0-9]{0,4}", size[0]))
                need(int(size[0]) == r.length <= reader.LIMIT)
                raw = r.read(int(size[0]))
                need(len(raw) == int(size[0]))
            return raw
        except device.FAIL:
            self.close()
            raise


def connect(stack: ExitStack, root, label, product_id, seller, view):
    # The HTTP class is bound only when the temporary server is constructed.
    with patch.object(lab, "_HTTP", Handler):
        s = stack.enter_context(
            lab.host(device.SERIES, root / "unused", seller.checkout)
        )
    s.mode = view.split("-")[0]
    s.path = PATHS[s.mode] + (str(product_id) if s.mode == "api" else "")
    s.read_product = lambda: seller.body(view)
    link = Route(root / label, s)
    stack.callback(link.close)
    return s, link
