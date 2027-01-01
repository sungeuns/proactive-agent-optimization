"""Use a common HTML reader and compact notification in a 2×2 seller trial."""

from unittest.mock import patch

from . import catch_renew_shelf_live as lab

KINDS = ("plain", "linked", "past", "both")
OPTIONS = {name: ("detect", "brief", 5) for name in KINDS}
READER = """
async read(job,i){
 const res=await fetch(ORIGIN+"/read",{method:"POST",body:JSON.stringify(i),cache:"no-store",credentials:"omit",redirect:"error",referrerPolicy:"no-referrer",signal:AbortSignal.timeout(8500)});
 if(!res.ok || res.headers.get("content-type")!=="text/html; charset=utf-8")throw Error("offer page");
 return readPage(await res.text());
},
"""


class Published(lab.Trial):
    def action(self, mode, op, payload):
        if op != "read":
            return super().action(mode, op, payload)
        start = lab.now()
        current, observed, stamp = self.data[payload]
        lab.need(self.times[payload] <= start < current[0][-1])
        html = lab.lab.trial.page(current, observed, stamp, KINDS.index(mode))
        self.reads[mode].append(["read", start, payload, html])
        return 200, html.encode()


class CardHandler(lab.BaseHTTPRequestHandler):
    def send_header(self, keyword, value):
        if keyword == "Content-Type" and self.path.endswith("/read"):
            value = "text/html; charset=utf-8"
        return super().send_header(keyword, value)


def run():
    parser = (lab.ROOT / "optional/catch_renew_card.js").read_text()
    old = 'read(job,i){return this.rpc("read",i)},'
    lab.need(lab.MARKET.count(old) == 1)
    seller = parser + "\n" + lab.MARKET.replace(old, READER)
    with (
        patch.object(lab, "MODES", OPTIONS),
        patch.object(lab, "Trial", Published),
        patch.object(lab, "BaseHTTPRequestHandler", CardHandler),
        patch.object(lab, "MARKET", seller),
    ):
        for width in (380, 560):
            lab.run(width, lab.OUTPUT / ("card" + str(width)))


if __name__ == "__main__":
    run()
