"""Project raw observations into the offline player's timeline. No customer or cart IDs."""

import json

from . import catch_renew_firstrecall as research
from . import catch_renew_firstrecall_priority as quick
from .catch_renew_firstrecall_live import CLIENT, ROOT

PAGE = ROOT / "docs/renew-firstrecall.ko.html"
HELPER = CLIENT.with_name("offerwatch_renew_firstrecall_watch.js")


def assets():
    research.check()
    examples = {}
    quick.check()
    a, b = research.frozen()
    for trial in a["trials"] + b["trials"] + quick.frozen()["trials"]:
        if trial["case"] in ("gap", "reload"):
            continue
        commit = trial["commit"]
        typical = trial["case"] == "ok"
        keys = (
            ["static", "slow", "fast", "signal", "html", "json"]
            if typical
            else ["json", "repair", "fast"]
        )
        group = trial["case"]
        if "frozen" in trial:
            keys = ["repair", "urgent", "watch", "fast"]
            group = {"up": "healthy", "slow": "late"}.get(group, "priority")
        cards = []
        for i, row in enumerate(trial["cards"]):
            times = {
                k: [
                    [time - commit, state]
                    for time, state, text in row["frames"][k]
                    if time >= commit - 100
                ]
                for k in keys
            }
            for k in keys:
                prev = [
                    state for time, state, _ in row["frames"][k] if time < commit - 100
                ]
                assert prev[-1] == "taken"
                times[k].insert(0, [-100, "taken"])
            cards.append(
                {
                    "amount": [1000, 1200, 1100, 1300][i],
                    "ended": i >= 2,
                    "times": times,
                    "reads": {
                        k: (row["count"][k][0] if typical else len(row["calls"][k]))
                        for k in keys
                    },
                }
            )
        examples.setdefault(group, []).append(
            {
                "cards": cards,
                "reconnect": trial["resume"] - commit
                if group in ("both", "silent", "late", "priority")
                else None,
                "lead": trial["case"] if group == "priority" else None,
            }
        )
    return {
        "traces": json.dumps(examples, separators=(",", ":")),
        "client": CLIENT.read_text().strip() + "\n" + HELPER.read_text().strip(),
    }


def check():
    page = PAGE.read_text()
    for name, source in assets().items():
        found = page.split(f'id="{name}">')
        assert len(found) == 2 and found[1].split("</script>")[0].strip() == source
    return PAGE.stat().st_size
