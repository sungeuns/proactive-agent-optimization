"""Local seller save hooks, actual cart checks and repeated Chrome alarms."""

import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_shelf_live as lab

HERE = Path(__file__).resolve().parent
now, need = lab.now, lab.need
original = lab.lab.reassign
MODES = ("price", "all", "once", "after", "wait", "reload", "merge")
READER = """
async read(job,i) {
 const {screen,rows,reload,merge}=offerWatchSaves;
 let frame=await this.rpc("read",i);
 rows(frame,Date.now());
 const k=job.source;
 if(frame[3].length&&(k==="reload"||k==="merge")){
   const answer=await this.rpc(k,[i,frame[1]]);
   frame=(k==="reload"?reload:merge)(frame,answer,Date.now());
 }
 const previous=job.events.slice(0,i);
 return screen(frame,previous,Date.now(),["price","all","once"].includes(k)?k:"after");
},
"""


def prepare(dest):
    original(dest)
    path = dest / "bootstrap.php"
    source = path.read_text()
    marker = "if ($role==='wake') require"
    need(source.count(marker) == 1)
    (dest / "saves.php").write_bytes((HERE / "catch_renew_saves.php").read_bytes())
    path.write_text(
        source.replace(
            marker,
            "if (in_array($role,['proof','wake'],true)) require __DIR__.'/saves.php';\n"
            + marker,
        )
    )
    wake = dest / "wake.php"
    code = wake.read_text()
    need(code.count("time()+12;") == 1)
    wake.write_text(code.replace("time()+12;", "time()+180;"))


def pages(current, before, after, revision, until, delay):
    previous = {k: [s, p] for k, s, p in before}
    latest = {k: [s, p] for k, s, p in after}

    def page(slow):
        sheet = []
        for sku, unit, on, _, end in current:
            need(on and end > until)
            pair = previous[sku] if sku in slow else latest[sku]
            sheet.append([sku, unit, end, *pair])
        return ["obs1", revision, until, slow, sheet]

    return (
        page([]),
        page(delay),
        ["amend1", revision, until, [[k, *latest[k]] for k in delay]],
    )


class Observed(lab.Trial):
    partial = True

    def action(self, mode, op, payload):
        if op == "plan":
            with self.lock:
                if not self.times:
                    t = now()
                    self.times = [t + 43500, t + 90500]
        if op not in ("read", "reload", "merge"):
            return super().action(mode, op, payload)
        start = now()
        i = payload if op == "read" else payload[0]
        full, stale, delta = self.bundles[i]
        need(self.times[i] <= start < full[2])
        if op == "read":
            reply = stale if mode in ("wait", "reload", "merge") else full
            if mode == "price":
                reply = [*full[:4], [[*row[:3], 0, 0] for row in full[4]]]
        else:
            need(mode == op and payload == [i, full[1]] and stale[3])
            reply = full if op == "reload" else delta
        raw = lab.encode(reply)
        self.reads[mode].append([op, start, payload, len(raw), reply])
        return 200, raw

    def phase(self, i, op):
        if op == "reset" and i == 0:
            self.bundles = []
            self.proofs = []
        was = now()
        if op != "end" and not (i == 1 and op == "reset"):
            self.ask("wake", op=op, round=1 - i)
        inspect = self.ask("wake", op="inspect", round=1 - i)
        proof = self.ask("proof")
        rev = now()
        self.proofs.append([i, op, was, rev, proof, inspect])
        if op == "reset":
            self.before = proof
        if op == "again":
            until = self.times[i] + 9600
            pending = (
                []
                if i == 0
                else [
                    p[0]
                    for p in proof
                    if not self.partial or p[0] not in ("WX-101", "WX-102", "WX-106")
                ]
            )
            self.bundles.append(pages(inspect, self.before, proof, rev, until, pending))
            return [[*r[:4], until] for r in inspect]
        if op == "end" and i == 1:
            with (
                lab.OUTPUT
                / ("partial" if self.partial else "total")
                / "observations.json"
            ).open("xb") as out:
                out.write(lab.encode(self.proofs))
        return inspect


def calibrate():
    with tempfile.TemporaryDirectory() as f:
        temp = Path(f)
        prepare(temp)
        with (
            patch.object(lab.lab.trial.rt, "HERE", temp),
            lab.native.store() as fixture,
        ):
            ask = fixture[0]
            for i in (1, 0):
                for op in (["reset"] if i == 1 else []) + ["normal", "again"]:
                    ask("wake", op=op, round=i)
                    data = ask("proof")
                    print(i, op, data, flush=True)
                    need(
                        sum(x[1] > 0 for x in data)
                        == (0 if op == "reset" else 5 if i == 1 else 7)
                    )


def run():
    need(Path.cwd() == Path("/lab"))
    if sys.argv[1:] == ["--probe"]:
        calibrate()
        return
    need(not sys.argv[1:])
    old = 'read(job,i){return this.rpc("read",i)},'
    need(lab.MARKET.count(old) == 1)
    script = (
        (lab.ROOT / "tools/offerwatch_renew_saves.js").read_text()
        + "\n"
        + lab.MARKET.replace(old, READER)
    )
    with (
        patch.object(lab, "Trial", Observed),
        patch.object(lab.lab, "reassign", prepare),
        patch.object(lab, "MARKET", script),
        patch.object(lab, "MODES", {m: (m, "brief", 5) for m in MODES}),
    ):
        for width, name in [(380, "partial"), (560, "total")]:
            Observed.partial = name == "partial"
            lab.run(width, lab.OUTPUT / name)


if __name__ == "__main__":
    run()
