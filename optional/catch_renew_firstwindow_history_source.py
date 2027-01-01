"""Anonymous hourly replay using Patrol's original sampler and source archive."""

import hashlib
import subprocess
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

from . import patrol_hour as hour

need = hour.require
ROOT = hour.ROOT
PLAN = ROOT / "research/catch-renew-firstwindow-history-plan.ko.md"
REDUCER = Path(__file__).with_name("catch_renew_firstwindow_history.cpp")
SIZES = ["anchors", "missing", "invalid", "changed", "complete"]
FIELDS = [
    "first",
    "out",
    "expired",
    "live",
    "raw",
    "changes",
    "changeRows",
    "wide",
    "wrong",
    "checked",
    "exact",
    "reads",
    "asks",
    "askReads",
    "hybrid",
    "products",
    "shops",
    "missProducts",
    "missShops",
    "A",
    "B",
    "C",
    "rowsA",
    "rowsB",
    "rowsC",
]


def translation_unit():
    need(hour.digest(hour.REDUCER) == hour.load()["reducerSHA"])
    src = hour.REDUCER.read_text()
    before = src[: src.index("struct Outcomes")]
    slot = src[src.index("struct Hour {") : src.index("struct Source {")]
    after = src[src.index("struct Source {") :]
    i = after.index("            // Start only when")
    j = after.index("        data.clear();", i)
    after = after[:i] + "        }\n        study.item(data,low,high);\n" + after[j:]
    for old, new in [
        ("Panel full, paper;", "Panel study;"),
        ('s.full.write("full");', "s.study.write();"),
        ('s.paper.write("paper");', ""),
    ]:
        need(after.count(old) == 1)
        after = after.replace(old, new)
    return before + slot + REDUCER.read_text() + after


def compile_reducer(base, unit=None):
    source = Path(base) / "firstwindow.cpp"
    source.write_text(translation_unit() if unit is None else unit)
    exe = source.with_suffix("")
    subprocess.run(
        ["g++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-O3", source, "-o", exe],
        check=True,
    )
    return exe


def parse(text):
    result = {"sizes": {}, "cells": {}}
    for line in text.splitlines():
        name, *fields = line.split()
        if name == "source":
            need("source" not in result)
            result["source"] = dict(
                zip(hour.ATTR.split(), map(int, fields), strict=True)
            )
        elif name == "size":
            gap, *values = fields
            need(gap not in result["sizes"])
            result["sizes"][gap] = dict(zip(SIZES, map(int, values), strict=True))
        else:
            need(name == "cell")
            gap, offset, *values = fields
            table = result["cells"].setdefault(gap, {})
            need(offset not in table)
            table[offset] = dict(zip(FIELDS, map(int, values), strict=True))
    return result


def reduce_stream(exe, index, stream, parser=parse):
    with subprocess.Popen(
        [exe, index], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as proc:
        try:
            while block := stream.read(524288):
                proc.stdin.write(block)
        finally:
            proc.stdin.close()
        text = proc.stdout.read().decode("ascii")
        need(proc.wait() == 0)
    return parser(text)


def metadata():
    return {
        "source": hour.SOURCE,
        "credit": "Chen, Mislove and Wilson, WWW 2016. An Empirical Analysis of Algorithmic Pricing on Amazon Marketplace. Derived anonymous counts.",
        "sourceSHA": hour.SHA,
        "plan": hour.digest(PLAN),
        "translationUnitSHA": hashlib.sha256(translation_unit().encode()).hexdigest(),
    }


def rebuild(unit=None, parser=parse):
    need(hour.digest(hour.ZIP) == hour.SHA)
    out = {}
    with TemporaryDirectory() as base:
        exe = compile_reducer(base, unit)
        with subprocess.Popen(
            ["pigz", "-dc", hour.ZIP], stdout=subprocess.PIPE
        ) as source:
            try:
                with tarfile.open(
                    fileobj=source.stdout, mode="r|", bufsize=262144
                ) as files:
                    for member in files:
                        if member.name not in ("crawl1.txt", "crawl2.txt"):
                            continue
                        key = member.name[5]
                        need(key not in out and member.isfile())
                        out[key] = reduce_stream(
                            exe, key, files.extractfile(member), parser
                        )
                while source.stdout.read(524288):
                    pass
            finally:
                source.stdout.close()
            need(source.wait() == 0)
    need(set(out) == {"1", "2"})
    return metadata() | {"files": out}
