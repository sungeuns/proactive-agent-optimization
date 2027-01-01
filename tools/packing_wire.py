"""Opt in only while updating an empty guest cart and confirming its final quote."""

import http.client
import re
import secrets
import socket

from tools import sprint
from tools import store_clock as c
from tools.lead_reader import require

PACKING = "X-OfferWatch-Packing"
CHECK = "X-OfferWatch-Check"
RATES = "X-OfferWatch-Rates"
UPDATE = sprint.CART + "/update-customer"
# Match whole directives. A comma inside a quoted extension is not a separator.
TOKEN = r"[!#$%&'*+.^_`|~0-9A-Za-z-]+"
QUOTED = r'"(?:[^"\\\r\n]|\\[^\r\n])*"'
DIRECTIVE = re.compile(
    rf"[ \t]*({TOKEN})(?:[ \t]*=[ \t]*({TOKEN}|{QUOTED}))?[ \t]*(?:,|$)"
)
JSON_TYPE = re.compile(
    rf"application/json(?:[ \t]*;[ \t]*{TOKEN}=(?:{TOKEN}|{QUOTED}))*[ \t]*",
    re.IGNORECASE | re.ASCII,
)


def private(headers):
    flags = set()
    for line in headers.get_all("Cache-Control", []):
        position = 0
        while position < len(line):
            match = DIRECTIVE.match(line, position)
            require(match)
            name, value = match.groups()
            name = name.lower()
            require(name != "public")
            if value is None:
                flags.add(name)
            position = match.end()
    require({"private", "no-store"} <= flags)
    vary = {
        name.strip().lower()
        for line in headers.get_all("Vary", [])
        for name in line.split(",")
    }
    require(PACKING.lower() in vary and "*" not in vary)
    require(headers.get_all("Age", []) in ([], ["0"]))


def validate(response, nonce, confirm):
    headers = response.headers
    require(response.status == 200)
    types = headers.get_all("Content-Type", [])
    require(len(types) == 1 and JSON_TYPE.fullmatch(types[0]))
    require(headers.get_all(PACKING) == [nonce])
    if confirm:
        require(headers.get_all(RATES) == [nonce])
    private(headers)
    tokens = headers.get_all("Cart-Token", [])
    require(len(tokens) == 1)
    return sprint.token(tokens[0])


class HTTPS(c.HTTPS):
    def __call__(self, path, token=None, payload=None, *, html=False):
        if path != UPDATE:
            return super().__call__(path, token, payload, html=html)
        require(not html and type(payload) is dict and payload)
        return self._request(token, payload)

    def again(self, key):
        return self._request(key, None)

    def _request(self, key, payload):
        nonce = secrets.token_hex(16)
        confirm = payload is None
        headers = {
            "Accept": "application/json",
            "Cache-Control": "no-cache, no-store",
            "Cart-Token": sprint.token(key),
            PACKING: nonce,
        }
        if confirm:
            headers[CHECK] = nonce
        else:
            headers["Content-Type"] = "application/json"
        conn = http.client.HTTPSConnection(self.host, context=self.ssl, timeout=5)
        try:
            if self.lab:
                sock = socket.create_connection(("127.0.0.1", self.lab[0]), timeout=5)
                try:
                    conn.sock = self.ssl.wrap_socket(sock, server_hostname=self.host)
                except (OSError, ValueError):
                    sock.close()
                    raise
            start = c.millis()
            if confirm:
                conn.request("GET", sprint.CART, headers=headers)
            else:
                conn.request("POST", UPDATE, body=c.compact(payload), headers=headers)
            with conn.getresponse() as response:
                updated = validate(response, nonce, confirm)
                raw = response.read(c.LIMIT + 1)
                require(type(raw) is bytes and 0 < len(raw) <= c.LIMIT)
                lengths = response.headers.get_all("Content-Length", [])
                require(not lengths or lengths == [str(len(raw))])
                self.traffic.append([start, c.millis(), response.status, len(raw)])
                return raw, updated
        finally:
            conn.close()


class Lab:
    """Keep separate loopback origins for list and guest-cart fixtures."""

    def __init__(self, origin, link):
        self.public = c.HTTPS(origin, (int(link[0]), link[1]))
        self.cart = HTTPS(origin, (int(link[2]), link[3]))
        self.host, self.ssl, self.lab = self.cart.host, self.cart.ssl, self.cart.lab
        self.traffic = self.public.traffic = self.cart.traffic

    def __call__(self, path, *args, **kwargs):
        dest = self.public if path.startswith(c.API + "products?") else self.cart
        return dest(path, *args, **kwargs)

    def again(self, key):
        return self.cart.again(key)
