"""Counterfactual policies for the recorded shop visits, never counted as delivered."""

import json

from . import catch_renew_watchtray as lab
from .catch_renew_nowfeed import need


def replay(raw):
    lab.score(raw)
    hits = {key: [] for key in ("every", "reserve", "retry", "card")}
    mistakes = {
        key: {"miss": [], "repeat": []} for key in ("amount", "product", "entry")
    }
    first_view = 0
    for row in raw["trials"]:
        cut, route = row["cut"], row["route"]
        first = row["first"]["published"]["rev"]
        if row["lost"].get("seen", {}).get("shown"):
            first_view += 1
            for seq in hits.values():
                seq.append(first)
        episode = first
        for event in row["middle"]:
            amount = event["q"]["quote"]["basket_minor"]
            if amount > lab.CAP:
                episode = None
            elif episode is None:
                episode = event["published"]["rev"]
        if not episode or cut == "retire":
            continue
        if cut == "dismiss":
            for key, shown in [
                ("amount", amount != row["first"]["published"]["amount"]),
                ("product", False),
                ("entry", episode != first),
            ]:
                if shown != (episode != first):
                    mistakes[key]["repeat" if shown else "miss"].append(route)
            if first == episode:
                continue
        hits["every"].append(episode)
        hits["card"].append(episode)
        if cut == "staged" or first != episode:
            hits["reserve"].append(episode)
        # Interrupt a retrying agent between first paint and acknowledgement.
        # Stored clicks imply successful acknowledgement before the crash.
        if cut in ("staged", "saved", "paint") or first != episode:
            hits["retry"].append(episode)
    unique = {key: len(set(seq)) for key, seq in hits.items()}
    return {
        "policies": {
            key: [unique[key], len(seq) - unique[key]] for key, seq in hits.items()
        },
        "dismiss": mistakes,
        "reopen": {
            str(p): {
                key: first_view + (unique[key] - first_view) * p
                for key in ("reserve", "card")
            }
            for p in (0, 0.25, 0.5, 0.75, 1)
        },
    }


if __name__ == "__main__":
    result = replay(lab.frozen())
    need(
        result["policies"]
        == {"every": [32, 3], "card": [32, 3], "reserve": [29, 0], "retry": [32, 3]}
    )
    print(json.dumps(result))
