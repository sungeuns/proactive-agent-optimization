"""Additional isolated trial. Detach only the synthetic code after its quoted result."""

from unittest.mock import patch

from . import lantern_cart_session as first

PLAN = "research/lantern-cart-detach-plan.ko.md"
require = first.require
lab = first.lab
h = first.h
base_router = first.scratch_router


def router(dest, source):
    path = base_router(dest, source)
    marker = "$prior=$body['requests'][0]['body']['key']??'';"
    src = path.read_text()
    require(src.count(marker) == 1, "Batch validation changed")
    src = src.replace(
        marker,
        marker
        + """
    $count=count($paths);
    if (end($paths)==='/wc/store/v1/cart/remove-coupon') {
        if (empty($_SERVER['HTTP_CART_TOKEN']) ||
          ($body['requests'][$count-1]['body']??null)!==['code'=>'save10']) {
            http_response_code(400);
            exit;
        }
        array_pop($paths);
    }""",
    )
    path.write_text(
        src.replace("!==count($paths)", "!==$count").replace(
            "array_fill(0,count($paths)", "array_fill(0,$count"
        )
    )
    return path


class Detach(first.Scratch):
    def inspect(self):
        send = self.client.send
        detached = []

        def with_release(method, path, headers, body=None):
            if path != lab.PREFIX + "batch":
                return send(method, path, headers, body)
            jobs = body["requests"]
            require(
                jobs[-1]["path"] == lab.PREFIX + "cart/apply-coupon",
                "Missing coupon request",
            )
            tail = {
                "method": "POST",
                "headers": jobs[-1]["headers"],
                "body": {"code": "save10"},
                "path": lab.PREFIX + "cart/remove-coupon",
            }
            data, tokens, cost = send(
                method, path, headers, body | {"requests": [*jobs, tail]}
            )
            last = data["responses"].pop()
            detached.append(last["status"])
            if last["status"] == 200:
                require(last["body"]["coupons"] == [], "Coupon retained")
            return data, tokens, cost

        with patch.object(self.client, "send", with_release):
            result, status, bills, empty = super().inspect()
        require(len(detached) == 1, "Missing detach")
        return (result if detached == [200] else None), status + detached, bills, empty


def run():
    with patch.multiple(first, scratch_router=router, Scratch=Detach):
        return first.run()
