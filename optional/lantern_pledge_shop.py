"""Disposable shop adapter. Cart credentials remain only in the lab process."""

import shutil
from unittest.mock import patch

from tools.lantern_duet_cart import inspect_cart

from .lantern_wave_run import d, millis, require, s, shop

PHP = "optional/lantern_pledge.php"
api = s.lab.lab.h.lab


def router(dest, source):
    path = s.router(dest, source)
    shutil.copyfile(
        s.lab.lab.ROOT / PHP,
        dest / "wordpress/wp-content/mu-plugins/lantern_pledge.php",
    )
    # One extra local control: add one unit, using the already authorized cart route.
    needle = "elseif (!in_array($path,['cart','batch'],true))"
    body = path.read_text()
    require(body.count(needle) == 1, "Unknown lab guard")
    path.write_text(
        body.replace(
            needle, "elseif (!in_array($path,['cart','batch','cart/add-item'],true))"
        )
    )
    return path


def permit(ask, client, code, allow):
    ask("versions", pledge={"code": code, "allow": allow})
    return shop.store.read(client.metrics.with_name("pledge.json"))


class Basket:
    def __init__(self, client, owner, lines, source):
        self.client = client
        w = next(w for w in owner.plan.watches if w.item == lines[0][0])
        self.policy = w.watch(source["code"], source["end"])
        self.watches = owner.plan.watches
        self.lines = lines
        self.source = source
        self.headers = None

    def initial(self, seen, ref):
        require(self.headers is None, "Already used")
        send = self.client.send

        def requested(verb, path, headers, body=None):
            if path == api.PREFIX + "batch":
                require(verb == "POST" and self.headers == headers, "Cart identity")
                if ref is not None:
                    body["requests"][-1]["body"]["ow_pledge"] = ref
            data, new, cost = send(verb, path, headers, body)
            if path == api.PREFIX + "cart":
                require(verb == "GET" and self.headers is None, "Second empty cart")
                self.headers = dict(new)
            return data, new, cost

        with patch.object(self.client, "send", requested):
            result, log = d.guest(
                self.client, seen, self.lines, self.watches, self.source
            )
        receipt = result[3]["extensions"].get("ow_pledge")
        return result, log, receipt

    def check(self, *, add=False):
        require(self.headers is not None, "No original cart")
        lines = self.lines
        start = millis()
        if add:
            pid, sku, q = lines[0]
            data, _, bill = self.client.send(
                "POST",
                api.PREFIX + "cart/add-item",
                self.headers,
                {"id": pid, "quantity": 1},
            )
            self.lines = lines = ((pid, sku, q + 1), lines[1])
        else:
            data, _, bill = self.client.send("GET", api.PREFIX + "cart", self.headers)
        require(
            bill["http"] == (201 if add else 200) and bill["sessions"] == 0,
            "Not the original cart",
        )
        output = inspect_cart(self.policy, lines, data, applied=True)
        return {
            "start": start,
            "finish": millis(),
            "wire": bill["wire"],
            "op": "add" if add else "read",
            "result": output,
        }
