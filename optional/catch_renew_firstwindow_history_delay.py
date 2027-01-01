"""Frequency of the first confirmed return by hour and number of previous drops."""

from . import catch_renew_firstwindow_history_once as once
from . import catch_renew_firstwindow_history_source as source
from . import catch_renew_firstwindow_history_wake as wake

need = source.need
RAW = source.ROOT / "results/measured/catch-renew-firstwindow-history-delay.json"


def unit():
    # A direct filtered hit necessarily includes its triggering drop.
    cpp = once.unit()
    for old, new in [
        (
            "struct FirstStudy {",
            "struct FirstStudy {\n    array<I,169> delays{},priorDrops{};",
        ),
        (
            "++c.hits; break;",
            "++c.hits; if(method==6) { ++delays[at-seen]; ++priorDrops[drops-1]; } break;",
        ),
        (
            "scores[i].emit(offset,100+i);",
            """scores[i].emit(offset,100+i);
        if(gap==168 && offset==5) {
            cout<<"hist";
            for(I x:delays) cout<<' '<<x;
            for(I x:priorDrops) cout<<' '<<x;
            cout<<'\\n';
        }""",
        ),
    ]:
        need(cpp.count(old) == 1)
        cpp = cpp.replace(old, new)
    return cpp


def parse(text):
    lines = text.splitlines()
    hist = [line for line in lines if line.startswith("hist ")]
    need(len(hist) == 1)
    values = list(map(int, hist[0].split()[1:]))
    need(len(values) == 338)
    main, signals, first = once.parse(
        "\n".join(line for line in lines if not line.startswith("hist "))
    )
    distribution = {
        "first": main["cells"]["168"]["5"]["first"],
        "hours": values[:169],
        "priorDrops": values[169:],
    }
    return main, signals, first, distribution


def rebuild():
    main = source.rebuild(unit(), parse)
    scores, first, delays = {}, {}, {}
    for key, parts in main["files"].items():
        main["files"][key], scores[key], first[key], delays[key] = parts
    return (
        main,
        wake.metadata() | {"files": scores},
        once.metadata() | {"files": first},
        delays,
    )


PIN = "b0cabc36bc81955477e892ea64b68cf380ad427440e3ef5880203a7e220a6237"
OUT = source.ROOT / "results/catch-renew-firstwindow-history-delay.json"


def quantiles(hist):
    need(len(hist) == 169 and all(type(n) is int and n >= 0 for n in hist))
    count = sum(hist)
    need(count > 0)
    values = []
    cumulative = 0
    for i, n in enumerate(hist):
        cumulative += n
        while len(values) < 3 and 4 * cumulative >= count * (len(values) + 1):
            values.append(i)
    return values


def summarize(data, report, first):
    need(set(data) == {"1", "2"})
    output = {"input": PIN, "panels": {}}
    for key, hist in data.items():
        year = str(2013 + int(key))
        q = report["panels"][year]["168"]["discount"]["5"]
        ref = first["panels"][year]["5"]["complete"]
        need(set(hist) == {"first", "hours", "priorDrops"})
        need(hist["first"] == q["first"])
        wins = ref["local"]["checks"]
        hours = hist["hours"]
        drops = hist["priorDrops"]
        need(sum(hours) == sum(drops) == wins)
        need(hours[0] == hours[1] == 0)
        waiting = sum(i * n for i, n in enumerate(hours))
        need(waiting + 168 * (q["first"] - wins) == ref["hourly"]["checks"])
        need(sum((i + 1) * n for i, n in enumerate(drops)) <= ref["local"]["sent"])
        output["panels"][year] = {
            "first": q["first"],
            "success": wins,
            "hoursQ1MedianQ3": quantiles(hours),
            "priorDropsQ1MedianQ3": quantiles(drops),
        }
    return output
