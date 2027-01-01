"""Optional local numbered public files. Never publishes the device or its budgets."""

import os
import tempfile
from pathlib import Path

from . import lantern_latch_pulse as p

need = p.need


def public_file(folder, series, n):
    folder = Path(folder).absolute()
    need(folder.resolve() == folder and folder.is_dir())
    p.series_id(series)
    p.f.positive(n)
    return folder / f"{series}-{n}.json"


def read(path, limit):
    need(path.resolve() == path and path.is_file())
    with path.open("rb") as source:
        body = source.read(limit + 1)
    need(len(body) <= limit)
    return body


def save(folder, doc):
    """Export an enrollment baseline or one unambiguous public step. Never overwrite."""
    if "head" in doc:
        n = doc["head"][0]
    else:
        need(len(doc["steps"]) == 1)
        n = doc["steps"][0][0]
    path = public_file(folder, doc["series"], n)
    raw = p.encode(doc)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        file = Path(tmp) / "publication"
        with file.open("xb") as out:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
        try:
            p.install(file, path)
        except FileExistsError:
            need(read(path, len(raw)) == raw)
    return {"through": n, "file": path.name, "bytes": len(raw)}


def pull(path, folder, expected):
    """Combine all missing files before committing. Do not reveal transient episodes."""
    p.f.positive(expected)
    with p.locked(path, "agent") as s:
        if s.get("closed"):
            return p.reply(s, "withdrawn")
        base = head = s["head"]
        series = s["series"]
        need(0 <= expected - base[0] <= p.WINDOW)
    steps = []
    remaining = p.LIMIT
    for n in range(base[0] + 1, expected + 1):
        raw = read(public_file(folder, series, n), remaining)
        remaining -= len(raw)
        doc = p.parse(raw)
        p.validate(doc, series, "base steps")
        need(p.encode(doc["base"]) == p.encode(head))
        need(type(doc["steps"]) is list and len(doc["steps"]) == 1)
        step = doc["steps"][0]
        need(type(step) is list and len(step) == 4 and step[0] == n)
        steps.append(step)
        head = [n, step[1], step[3]]
    return p.sync(
        path, {"v": 1, "series": series, "base": base, "steps": steps}, expected
    )
