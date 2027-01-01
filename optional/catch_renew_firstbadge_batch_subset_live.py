"""Secondary live study of a strict subset of the local experimental catalogue."""

import json
import socket
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstbadge_batch_live as trial

DEPTHS = (1, 2, 4, 8, 12, 24)
prepare = trial.prepare
need = trial.need


def selection(folder):
    prepare(folder)
    path = folder / "batch.php"
    tag = "$request->set_query_params($params);"
    text = path.read_text()
    need(text.count(tag) == 1)
    path.write_text(
        text.replace(
            tag,
            "if (isset($input['chosen'])) $params['include']=$input['chosen'];\n" + tag,
        )
    )


def run(ask):
    data = {"versions": ask("versions")}
    data["theme"] = ask("badge", op="seed")["theme"]
    ids = ask("badge", op="batch", action="catalog")["ids"]
    need(len(ids) == trial.N and sorted(set(ids)) == ids)
    need(ask("badge", op="auto", action="activate")["active"])
    need(ask("badge", op="batch", action="record", paths=trial.PATHS)["saved"])
    records = {}
    full = data["all"] = []
    selected = data["selected"] = {str(d): [] for d in DEPTHS}
    singles = data["separate"] = {}

    def observe(count):
        def call(*args, **kwargs):
            return (
                ask(*args, chosen=ids[:count], **kwargs)
                if count
                else ask(*args, **kwargs)
            )

        rec = trial.stats()
        trial.response(
            rec, call, ids, records, range(count or trial.N), "enabled", thin=True
        )
        return rec

    full.append(observe(0))
    for d in DEPTHS:
        selected[str(d)].append(observe(d))
    counter = trial.stats()
    for n, pid in enumerate(ids, 1):
        trial.response(
            counter, ask, ids, records, [n - 1], "enabled", thin=True, one=pid
        )
        if n in DEPTHS:
            singles[str(n)] = counter.copy()
    for depths in (DEPTHS[::-1], DEPTHS):
        for d in depths:
            selected[str(d)].append(observe(d))
        full.append(observe(0))
    need(len({r["store"] for r in records.values()}) == trial.N)
    return data


if __name__ == "__main__":
    need(Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")])
    with patch.object(trial, "prepare", selection), patch.object(trial, "run", run):
        print(json.dumps(trial.capture(), indent=2))
