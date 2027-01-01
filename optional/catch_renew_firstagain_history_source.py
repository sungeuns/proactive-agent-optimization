"""Rebuild anonymous paired-price histograms with the frozen Patrol TSV sampler."""

import subprocess
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

from . import patrol_hour as hour

need = hour.require
ROOT = hour.ROOT
REDUCER = Path(__file__).with_name("catch_renew_firstagain_history.cpp")
ONLINE = Path(__file__).with_name("catch_renew_firstagain_history_online.cpp")
SUPPLEMENT = ROOT / "research/catch-renew-firstagain-history-online.ko.md"
ONLINE_FIELDS = [
    "inside",
    "live",
    "found",
    "falseIfNoCursor",
    "rows",
    "evicted",
    "liveEvicted",
    "foundEvicted",
]
PLAN = ROOT / "research/catch-renew-firstagain-history-plan.ko.md"
SIZES = ("anchors", "missing", "invalid", "changed", "complete", "first5", "first1")
FIELDS = [
    "gap",
    "state",
    "days",
    "revisions",
    "peaks",
    "changed",
    "kept",
    "estimates",
    "deliveryOnly",
    "count",
]


def translation_unit():
    # Reuse the canonical sampler with different analytics and a daily view.
    # Generate only a temporary translation unit and leave the original pinned.
    need(hour.digest(hour.REDUCER) == hour.load()["reducerSHA"])
    src = hour.REDUCER.read_text()
    before = src[: src.index("struct Outcomes")]
    slot = src[src.index("struct Hour {") : src.index("struct Source {")]
    after = src[src.index("struct Source {") :]
    for old, new in [
        ("Panel full, paper;", "Panel paper;"),
        ("full.score(d,seller,present);", ""),
        ("full.finishItem();", "paper.daily(data,low,high);"),
        ('s.full.write("full");', ""),
        ('s.paper.write("paper");', "s.paper.write();"),
    ]:
        need(after.count(old) == 1)
        after = after.replace(old, new)
    # Attach the follow-up without changing the frozen primary reducer.
    panel = REDUCER.read_text()
    for old, new in [
        ("struct Panel {", "struct Panel {\n    Online online;"),
        ("++v[4];", "++v[4]; online.reset(d,end);"),
        (
            "if (!inside) {",
            "online.result(d,end,start,offset,limit,high>=0);\n        if (!inside) {",
        ),
        ("void write() const {", "void write() const { online.emit();"),
    ]:
        need(panel.count(old) == 1)
        panel = panel.replace(old, new)
    return before + slot + ONLINE.read_text() + panel + after


def compile_reducer(base):
    source = Path(base) / "firstagain.cpp"
    source.write_text(translation_unit())
    exe = source.with_suffix("")
    subprocess.run(
        ["g++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-O3", source, "-o", exe],
        check=True,
    )
    return exe


def parse(text):
    result = {"sizes": {}, "tables": {}}
    for line in text.splitlines():
        name, *fields = line.split()
        row = list(map(int, fields))
        if name == "source":
            need("source" not in result)
            result["source"] = dict(zip(hour.ATTR.split(), row, strict=True))
        elif name == "size":
            key = str(row[0])
            need(key not in result["sizes"])
            result["sizes"][key] = dict(zip(SIZES, row[1:], strict=True))
        elif name == "online":
            table = (
                result.setdefault("online", {})
                .setdefault(str(row[0]), {})
                .setdefault(str(row[1]), {})
            )
            need(row[2] in range(3) and "ABC"[row[2]] not in table)
            table["ABC"[row[2]]] = dict(zip(ONLINE_FIELDS, row[3:], strict=True))
        else:
            need(name == "cell" and len(row) == 2 + len(FIELDS))
            result["tables"].setdefault(str(row[0]), {}).setdefault(
                str(row[1]), []
            ).append(row[2:])
    return result


def reduce_stream(exe, index, stream):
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
    return parse(text)


def metadata():
    return {
        "source": hour.SOURCE,
        "credit": "Le Chen, Alan Mislove and Christo Wilson. An Empirical Analysis of Algorithmic Pricing on Amazon Marketplace. WWW 2016. Recomputed anonymous hourly and daily histograms.",
        "sourceSHA": hour.SHA,
        "sampler": hour.digest(hour.REDUCER),
        "reducer": hour.digest(REDUCER),
        "plan": hour.digest(PLAN),
        "columns": FIELDS,
    }


def rebuild():
    need(hour.digest(hour.ZIP) == hour.SHA)
    out = {}
    with TemporaryDirectory() as base:
        exe = compile_reducer(base)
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
                        out[key] = reduce_stream(exe, key, files.extractfile(member))
                while source.stdout.read(524288):
                    pass
            finally:
                source.stdout.close()
            need(source.wait() == 0)
    need(set(out) == {"1", "2"})
    extension = {
        "plan": hour.digest(SUPPLEMENT),
        "reducer": hour.digest(ONLINE),
        "files": {k: e.pop("online") for k, e in out.items()},
    }
    return metadata() | {"files": out}, extension
