"""Opt-in experiment. Compare early and guarded consumption on eight private screens."""

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_catch_inbox as inbox
from tools import offerwatch_catch_preview as preview

from . import catch_shop_run as trial
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

base, old, shop, rec = trial.base, trial.old, trial.shop, trial.rec
SKU, CAP, SERIES = trial.SKU, trial.CAP, trial.SERIES
FILE = ROOT / "results/measured/catch-preview.json"
PLAN = ROOT / "research/catch-preview-plan.ko.md"
PLAN_SHA = "2e3a7228297ccd409d8738a97e051d620184cfd02f27531ac9dca27aa3b005e9"
ARMS = tuple(
    f"{k}_{p}" for k in ("early", "late") for p in ("html", "json", "table", "run")
)
NORMAL = (120000, 120000, 99000)
HIDDEN = (99000, 120000, 99000)
CASES = (
    ("direct", NORMAL),
    ("hidden", HIDDEN),
    ("read_crash", NORMAL),
    ("hidden_crash", HIDDEN),
    ("quote_crash", NORMAL),
    ("final_crash", NORMAL),
    ("no_ack", NORMAL),
    ("hidden_no_ack", HIDDEN),
    ("equal", (99000, 100000, 99000)),
    ("shipping", NORMAL),
    ("withdrawn", NORMAL),
    ("late", NORMAL),
)
fixture = trial.sources


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    return {
        "plan": PLAN_SHA,
        "fixture": digest(canonical(fixture())),
        "runner": digest(Path(__file__).read_bytes()),
        "inbox": digest(Path(inbox.__file__).read_bytes()),
        "preview": digest(Path(preview.__file__).read_bytes()),
        "client": digest(Path(inbox.client.__file__).read_bytes()),
        "gate": digest(Path(preview.gate.__file__).read_bytes()),
    }


WORKER = """
import os,sys,time
sys.path.insert(0,sys.argv[1])
from tools import offerwatch_catch_preview as p
fault, order, at, quote, params, series = p.client.decode(sys.stdin.buffer.read())
def clock():
    return time.time_ns() // 1000000
for key in order:
    path = key + '.db'
    early = key.startswith('early_')
    now = clock() // 1000
    r = p.inbox.handle(path,'take',now,at) if early else p.peek(path,now,at)
    hidden = fault == 'hidden_crash' and key.endswith(('_html','_json'))
    p.need(r['status'] == ('empty' if hidden else 'review'))
    if quote is not None:
        p.need(p.gate.check(r,quote,now=clock(),**params)=='ready')
        if fault=='final_crash' and not early:
            p.need(p.claim(path,r,quote,series=series,clock=clock,**params)=='ready')
os._exit(71)
"""


def kill(folder, *args):
    child = subprocess.run(
        [sys.executable, "-I", "-B", "-S", "-c", WORKER, str(ROOT)],
        cwd=folder,
        input=inbox.client.encode(args),
        capture_output=True,
        timeout=6,
        check=False,
    )
    if child.returncode != 71:
        raise RuntimeError(child.stderr.decode("utf8", "replace")[-1000:])
    need(not child.stderr and not child.stdout)
    return child.returncode


def publish(tables):
    return trial.trial.publish(tables) | {
        "table": preview.publish_table(SERIES, tables).decode()
    }


def receive(path, form, at, body, user):
    raw = body.encode()
    if form == "table":
        raw = preview.read_table(SERIES, raw, at)
    return inbox.handle(path, "init" if user else "sync", at, at, raw, user)


def read(path, arm, at):
    now = old.now() // 1000
    result = (
        inbox.handle(path, "take", now, at)
        if arm.startswith("early_")
        else preview.peek(path, now, at)
    )
    need(result["status"] in ("review", "empty"))
    return {"ticket": result if result["status"] == "review" else None}


def status(path, at):
    return preview.peek(path, old.now() // 1000, at)["status"]


def retry(path, arm, ticket, quote, params):
    if arm.startswith("early_"):
        return inbox.handle(path, "take", old.now() // 1000, params["observed"])[
            "status"
        ]
    return preview.claim(path, ticket, quote, series=SERIES, clock=old.now, **params)


class Trial:
    def visit(self, folder, name, order, tables, users, _cursors):
        self.paths = {k: folder / (k + ".db") for k in order}
        tick = len(tables) - 1
        at = tables[-1][0]
        public = rec(publish, tables)
        writes = {}
        if tick != 1:
            for arm in order:
                form = arm.split("_")[-1]
                if not tick:
                    users[arm]["mode"] = "run" if form == "table" else form
                writes[arm] = rec(
                    receive,
                    self.paths[arm],
                    form,
                    at,
                    public[1][form],
                    None if tick else users[arm],
                )
        return {"public": public, "writes": writes, "readers": {}}

    def decide(self, view, edit, fault, site, workers, devices, fee):
        at = edit["at"] // 1000
        view["firm"] = min(edit["at"] + 5000, edit["until"])
        view["consent"] = fault != "withdrawn"
        params = {
            "sku": SKU,
            "cap": CAP,
            "observed": at,
            "sale": edit["until"],
            "firm": view["firm"],
            "consent": view["consent"],
        }
        order = list(devices)
        if fault in ("read_crash", "hidden_crash", "quote_crash", "final_crash"):
            quote = None
            if fault in ("quote_crash", "final_crash"):
                view["prior_carts"] = base.quotes(site, workers)
                quote = view["prior_carts"][SKU][1]
            view["killed"] = rec(
                kill,
                self.paths[order[0]].parent,
                fault,
                order,
                at,
                quote,
                params,
                SERIES,
            )
        readers = view["readers"]
        if fault:
            for arm in order:
                readers[arm] = rec(read, self.paths[arm], arm, at)
        if fault == "shipping":
            with patch.object(base, "PHP", fee):
                view["change"] = rec(
                    base.call, site, "edit", "new", *shop.LOW, *base.NORMAL
                )
                view["carts"] = base.quotes(site, workers)
        else:
            if fault == "late":
                old.until(edit["at"] + 1500)
            view["carts"] = base.quotes(site, workers)
        quote = view["carts"][SKU][1]
        if fault == "withdrawn":
            for path in self.paths.values():
                need(inbox.handle(path, "withdraw")["status"] == "withdrawn")
        decisions = view["decisions"] = {}
        for arm, (_, screen, _) in devices.items():
            ticket = readers[arm][1]["ticket"] if fault else None
            if ticket and arm.startswith("late_"):
                outcome = preview.claim(
                    self.paths[arm],
                    ticket,
                    quote,
                    series=SERIES,
                    clock=old.now,
                    **params,
                )
                now = old.now()
                if outcome == "ready":
                    outcome = shop.gate.check(ticket, quote, now=now, **params)
            else:
                now = old.now()
                outcome = shop.gate.check(ticket, quote, now=now, **params)
            log = decisions[arm] = {"at": now, "status": outcome}
            if outcome == "ready":
                key = old.panel(((SKU, ticket["total"]),))
                need(key in old.PANELS)
                log.update(key=key, send=rec(screen.send, key, timeout=3500))
        if fault in ("no_ack", "hidden_no_ack"):
            # The observer keeps send IDs. The retry has no access to them.
            view["retry"] = {
                k: rec(retry, self.paths[k], k, readers[k][1]["ticket"], quote, params)
                for k in order
            }
        if fault:
            view["after"] = {k: rec(status, self.paths[k], at) for k in order}
        old.until(max(view["firm"] + 10, old.now() + 850))


def measure():
    lab = Trial()
    with patch.multiple(
        trial,
        ARMS=ARMS,
        CASES=CASES,
        sources=sources,
        visit=lab.visit,
        decide=lab.decide,
    ):
        return trial.measure()


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    buf = canonical(measure())
    with FILE.open("xb") as stream:
        stream.write(buf)
    print(len(buf), digest(buf))
