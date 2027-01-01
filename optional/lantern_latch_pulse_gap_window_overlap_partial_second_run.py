"""Repeat the locked 2014 calculations on a different collection period."""

import argparse
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import lantern_latch_pulse_gap_window_overlap_partial_wait as device

from . import lantern_latch_pulse_gap_window_overlap_partial_join as audit
from . import lantern_latch_pulse_gap_window_overlap_partial_wait as pilot
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

run = audit.run
base = run.base
data = base.data
source = data.source
PLAN = base.PLAN.with_name(base.STEM + "-second-plan.ko.md")
PLAN_SHA = "96363ef0db47fb3f56900da2d035f0c3abc45eb428ec43dc4fb2d375ff2c4bf5"
FILE = base.FILE.with_name(base.STEM + "-second.json")


COVERAGE = PLAN.with_name(base.STEM + "-coverage-plan.ko.md")
COVERAGE_SHA = "507e48e662babefb57ac506dd7b4852562ff690a4110b0b76cbbb15c6d43dd6d"


def unit():
    """Run the period shift and an explicitly separate anchor-only cohort."""
    text = data.REDUCER.read_text()
    for a, b in (
        ("16377*24-1; // 2014-11-02 23 UTC", "16664*24-1; // 2015-08-16 23 UTC"),
        ("i<14;", "i<16;"),
        ("i==13", "i==15"),
        ("i<13", "i<15"),
        (
            "Retail():Source(0,0){}",
            """bool relaxed;
        int maximum=0;
        I sufficient=0, atEnd=0;
        array<bool,TRAIN+1> observed{};
        explicit Retail(bool relax):Source(0,0),relaxed(relax){}""",
        ),
        (
            "if(slots[0]) for",
            """for(int t=1;t<=TRAIN;++t) if(slots[t]) observed[t]=true;
        if(slots[0]) for""",
        ),
        (
            "if(!p[TRAIN] || count<TRAIN*3/4) continue;",
            """maximum=max(maximum,count);
            sufficient+=(count>=TRAIN*3/4);
            atEnd+=(p[TRAIN]>0);
            if(!relaxed && (!p[TRAIN] || count<TRAIN*3/4)) continue;""",
        ),
        ("Retail panel;", "Retail panel(false), diagnostic(true);"),
        (
            "panel.read(fields);",
            """panel.read(fields);
        if(fields[0]!=diagnostic.product) diagnostic.finish();
        diagnostic.read(fields);""",
        ),
        (
            "panel.report();",
            """diagnostic.finish();
    int blank=0;
    for(int t=1;t<=TRAIN;++t) blank+=!panel.observed[t];
    cout<<panel.maximum<<' '<<panel.sufficient<<' '<<panel.atEnd<<' '<<blank<<'\\n';
    panel.report();
    cout<<"alternative\\n";
    diagnostic.report();""",
        ),
    ):
        need(text.count(a) == 1)
        text = text.replace(a, b)
    return (source.REDUCER.read_text().split("int main(", 1)[0] + text).encode("ascii")


def sources():
    audit.read()
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    need(digest(COVERAGE.read_bytes()) == COVERAGE_SHA)
    return {
        "plan": PLAN_SHA,
        "diagnostic_plan": COVERAGE_SHA,
        "parent": audit.PIN,
        "translation_unit": digest(unit()),
        "archive": source.SHA,
        "member": "crawl2.txt",
        "credit": data.previous.CREDIT["credit"],
        "source": source.SOURCE,
        "changes": "Aggregate counts. 2015 eligibility and one week of simulated first-available enrollment. No offer listings or dispatch.",
        "files": {
            Path(p).name: digest(Path(p).read_bytes())
            for p in (__file__, device.__file__, pilot.__file__)
        },
    }


def load():
    need(source.digest(source.ZIP) == source.SHA)
    with TemporaryDirectory() as folder:
        exe = Path(folder) / "second"
        subprocess.run(
            [
                "g++",
                "-std=c++17",
                "-O3",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-x",
                "c++",
                "-",
                "-o",
                exe,
            ],
            input=unit(),
            check=True,
        )
        with subprocess.Popen(
            ["tar", "--use-compress-program=pigz", "-xOf", source.ZIP, "crawl2.txt"],
            stdout=subprocess.PIPE,
        ) as proc:
            with proc.stdout:
                raw = subprocess.check_output([exe], stdin=proc.stdout)
            need(proc.wait() == 0)
    counts, rest = raw.decode("ascii").split("\n", 1)
    locked, relaxed = rest.split("alternative\n")
    diag = dict(
        zip(
            ("maximum", "sufficient", "at_end", "blank_hours"),
            map(int, counts.split()),
            strict=True,
        )
    )
    return diag, data._parse(locked), data._parse(relaxed)


def analyze(meta, shops):
    exact([meta["rows"], meta["products"]], [20740268, 987])
    first = base.panel(meta, shops)
    print(meta, first["windows"]["8"], flush=True)
    if not shops:
        return {
            "primary": first,
            "enrollment": {
                "totals": dict.fromkeys(
                    ("sections", "watches", "target", "with_target", "sqlite_replays"),
                    0,
                ),
                "sample": {},
                "windows": {
                    str(k): {
                        label: {
                            key: dict.fromkeys(
                                (
                                    "enrolled",
                                    "late",
                                    "closed",
                                    "found",
                                    "with_found",
                                    "additional",
                                ),
                                0,
                            )
                            for key in run.POLICIES
                        }
                        for label in run.CASES
                    }
                    for k in run.LENGTHS
                },
            },
            "verified": 0,
        }
    enrollment = run.evaluate(shops)
    print(enrollment, flush=True)
    selected = [
        part
        for group in shops
        for part in base.chunks(group, 500)
        if run.crossings(part)
    ]
    need(len(selected) == enrollment["totals"]["with_target"])
    checks = 0
    for k in run.LENGTHS:
        for label, continuous in run.CASES.items():
            comparisons = [pilot.replay(rows, k, continuous) for rows in selected]
            checks += len(comparisons)
            for i, policy in enumerate(("opening", "waiting")):
                expected = enrollment["windows"][str(k)][label][policy]
                counts = [p[i] for p in comparisons]
                exact(
                    [sum(counts), sum(x > 0 for x in counts)],
                    [expected["found"], expected["with_found"]],
                )
            print(k, label, len(comparisons), flush=True)
    return {"primary": first, "enrollment": enrollment, "verified": checks}


def collect():
    src = sources()
    counts, locked, alternative = load()
    print(counts, flush=True)
    result = {
        "sources": src,
        "coverage": counts,
        "locked": analyze(*locked),
        "anchor_only": analyze(*alternative),
    }
    exact(sources(), src)
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true", required=True)
    cli.parse_args()
    need(FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(collect())
    with FILE.open("xb") as out:
        out.write(raw)
    print(digest(raw))
