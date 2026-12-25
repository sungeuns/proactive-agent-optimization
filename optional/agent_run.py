"""Run real local Qwen generations through disposable OpenClaw agent hooks."""

import argparse
import json
import re
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.intent import MODELS, ROOT, infer
from optional.openclaw import LOCAL, LocalRelay, fire, isolated_gateway, respond
from pao.core import require
from pao.demo import offer

CASES = (
    ("price", 650000),
    ("above_limit", 701000),
    ("unavailable", 590000),
    ("sibling_only", 630000),
    ("cancel_before", 620000),
    ("cancel_after", 640000),
    ("changed", 630000),
    ("restock", 618900),
    ("rebound", 550005),
    ("last_won", 699999),
)


def message(total):
    return f"Verified offer for SKU Q. Total in KRW is {total}. In stock. Return only the SKU, a space, the integer total with no commas, a space, then KRW. No actions."


def exact_or_template(total, reply):
    require(type(total) is int and total > 0)
    canonical = f"Q {total} KRW"
    # A numeric mismatch, extra text or any other deviation discards the draft.
    return canonical, reply == canonical


class InferenceBridge(BaseHTTPRequestHandler):
    """Use the complete gateway message array. Do not retain prompts or model text."""

    def log_message(self, *args):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", "0"))
        if (
            self.path != "/v1/chat/completions"
            or not 0 < n < 4_000_000
            or self.headers.get("Authorization") != "Bearer " + self.server.key
        ):
            self.send_error(400)
            return
        payload = json.loads(self.rfile.read(n))
        messages = payload["messages"]
        model = self.server.model_id
        text = json.dumps(messages)
        total = self.server.total
        if (
            not total
            or message(total) not in text
            or "700000" in text
            or payload.get("tools")
            or payload["model"] != model
        ):
            self.send_error(400)
            return
        draft, stop, rev = infer(MODELS[model], model, messages, limit=64)
        # Paired shadow decode receives the same messages, never the expected number
        # in its grammar. Only the first draft participates in the gateway run.
        shadow, shadow_stop, shadow_rev = infer(
            MODELS[model],
            model,
            messages,
            grammar='root ::= "Q " [0-9]{1,9} " KRW"',
            limit=64,
        )
        require(rev == shadow_rev)
        rendered, exact = exact_or_template(total, draft)
        self.server.calls.append(
            {
                "total": total,
                "exact": exact,
                "price_found": bool(
                    re.search(rf"(?<![0-9]){total}(?![0-9])", draft.replace(",", ""))
                ),
                "format_only_exact": exact_or_template(total, shadow)[1],
                "format_only_finish": shadow_stop,
                "finish": stop,
                "runtime": rev,
                "verified_message": True,
                "tools": False,
                "ceiling_digits_present": False,
            }
        )
        respond(self, payload, model, rendered)


class ModelRelay(LocalRelay):
    def forward(self, port, token, row):
        return fire(port, token, row["event_id"], message(row["total"]), timeout=300)


def episode(folder, case, price, model, port, token):
    before = len(model.calls)
    model.total = price
    restock = case == "restock"
    with ModelRelay(folder) as lab:
        lab.publish(offer(1, stock=not restock))
        sid = lab.watch(approved=True, kind="restock" if restock else "price")
        lab.publish(
            offer(
                2,
                price,
                sku="K" if case == "sibling_only" else "Q",
                stock=case != "unavailable",
            )
        )
        if case == "cancel_before":
            lab.revoke(sid)
        if case == "rebound":
            lab.publish(offer(3, 820000))
            lab.flush()
            require(not lab.agent.receipts())
            lab.publish(offer(4, price))
        lab.flush()
        if case == "cancel_after":
            lab.revoke(sid)
        if case == "changed":
            lab.publish(offer(3, 910000))
        wanted = int(case in ("price", "restock", "rebound", "last_won"))
        rows = lab.agent.receipts()
        require(len(rows) == wanted + int(case in ("cancel_after", "changed")))
        runs = lab.drain(port, token)
        require(len(runs) == wanted)
        if wanted:
            replay = fire(port, token, rows[0]["event_id"], message(price), timeout=300)
            require(replay == runs[0])
        require(len(model.calls) - before == wanted)
        return {
            "case": case,
            "signed_attempts": lab.counts["attempts"],
            "local_receipts": len(rows),
            "gateway_posts": wanted * 2,
            "completed_runs": wanted,
            "replay_same_run": True if wanted else None,
            "generations": model.calls[before:],
        }


def run(name):
    folder = ROOT / "artifacts"
    folder.mkdir(exist_ok=True)
    cases = []
    with (
        TemporaryDirectory(dir=folder, prefix="llm-gateway-") as temp,
        ThreadingHTTPServer((LOCAL, 0), InferenceBridge) as model,
    ):
        model.calls = []
        model.total = None
        model.key = secrets.token_hex(32)
        model.model_id = name
        worker = threading.Thread(target=model.serve_forever, daemon=True)
        worker.start()
        try:
            root = Path(temp)
            with isolated_gateway(root, model) as (port, token):
                for case, total in CASES:
                    cases.append(episode(root / case, case, total, model, port, token))
                    print(case, "ok", flush=True)
        finally:
            model.shutdown()
            worker.join(timeout=3)
    result = {
        "synthetic": True,
        "delivery_enabled": False,
        "model": name,
        "cases": cases,
        "raw_exact": sum(c["exact"] for c in model.calls),
        "canonical_fallbacks": sum(not c["exact"] for c in model.calls),
    }
    path = ROOT / "results" / f"gateway-{name}.json"
    path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf8")
    print(name, "exact", result["raw_exact"], "fallback", result["canonical_fallbacks"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", choices=MODELS)
    run(parser.parse_args().model)
