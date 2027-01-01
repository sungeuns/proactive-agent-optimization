"""Play the fixed synthetic drill through the existing on-disk agent scheduler."""

import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from pao.core import Agent
from pao.demo import offer
from pao.schedule import Schedule
from tools.change_drill import SCOPE, challenge
from tools.notice_changes import decode, tag
from tools.sale_times import iso, parse_time


def play(panel):
    now = int(parse_time(panel["now"]).timestamp())
    expires = now + 2 * 86400
    output = {}
    for case in panel["cases"]:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "watch.sqlite"

            def restore(path=path):
                return Schedule(Agent(path, lambda: now))

            scheduler = restore()
            agent = scheduler.agent
            initial = offer(1, sku=SCOPE["sku"], until=expires)
            sid = agent.propose(
                initial,
                "local",
                approved=True,
                kind="price",
                ceiling=700000,
                expires=expires,
            )
            agent.decide(sid, initial, 1, "setup", activate=True)
            scheduler.approve(sid, approved=True, market=SCOPE["market"])
            trace = []
            for event in case["events"]:
                op = event["event"]
                if op == "restart":
                    scheduler = restore()
                elif op == "revoke":
                    scheduler.agent.revoke(sid)
                elif op == "publish":
                    if event["scope"] == SCOPE:
                        if tag(event["html"]) != event["tag"]:
                            raise ValueError("Unexpected synthetic document")
                        when = decode(
                            event["html"], SCOPE["sku"], case["mode"] == "offer"
                        )
                        start = int(parse_time(when).timestamp()) if when else None
                        # The exercise defines a fixed one-minute local verification
                        # window. No ending time or eligibility is inferred from HTML.
                        scheduler.suggest(
                            sid,
                            sku=SCOPE["sku"],
                            market=SCOPE["market"],
                            revision=event["revision"],
                            start=start,
                            end=start + 60 if start is not None else None,
                        )
                elif op not in ("silent", "again"):
                    raise ValueError("Unknown step")
                due = scheduler.next_due()
                trace.append(
                    None
                    if due is None
                    else iso(datetime.fromtimestamp(due, timezone.utc))
                )
                if scheduler.agent.receipts():
                    raise ValueError("Scheduling alone must never send a notification")
            output[case["id"]] = trace
    return output


if __name__ == "__main__":
    print(json.dumps(play(challenge()), indent=2))
