"""Time-of-day sensitivity of a five-day reference price. Aggregates only."""

import argparse
import json
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from . import patrol_history as source

ROOT = source.ROOT
OUT = ROOT / "results/measured/catch-renew-usual-timing.json"
PLAN = ROOT / "research/catch-renew-usual-timing-plan.ko.md"
REDUCER = ROOT / "optional/patrol_hour.cpp"
SOURCE = source.SOURCE
PLAN_SHA = "12dd96b5ba4098319cc546e24c28df2bf693e79e6ab00735ef79cd085ed8b0c6"
REDUCER_SHA = "3ed7d16a140f007712770eb19f1e5895d57c24d01a4fe08829e37f285e5014e5"
PIN = "09bd196c3d9fb1818cdf50f62cf0b9a8932f4add19649c2618a95a17e28152f1"
WINDOWS = {1: (16285, 16412, 188916712, 1180), 2: (16658, 16699, 20740268, 987)}
SAMPLES = (1, 2, 3, 4, 6, 8, 12, 24)
ALL = (1 << 24) - 1
KEYS = ("anchors", "missing", "invalid", "changed", "complete", "one", "five")
# The previous reducer parses cents, shipping, fulfillment flags, duplicates
# and the first product-wide timestamp per hour. A fresh product buffer is
# scored here before Source.read can trigger the old day-level aggregation.
EXTRACT = r"""
struct Week {
    int first, last, cohort;
    I anchored=0, gap=0, bad=0, swap=0, full=0, n1=0, n5=0;
    void score(Source& s) {
        if(s.product.empty()) return;
        ensure(s.finished.insert(s.product).second);
        for (auto &[h, slot]:s.data) {
            if(h%24 != 23 || h/24-6<first || h/24+1>last) continue;
            int start=h-167;
            array<const Hour*,169> hours{};
            for(int t=0;t<169;t++){
                auto iter=s.data.find(t<168 ? start+t : h+13);
                if(iter!=s.data.end()) hours[t]=&iter->second;
            }
            for(auto& [key, prev]:slot.sellers){
                ++anchored;
                bool missing=false,invalid=false,changed=false;
                array<I,169> total{};
                for(int t=0;t<169;t++){
                    if(!hours[t]) { missing=true; break; }
                    const auto& tab=hours[t]->sellers;
                    auto p=tab.find(key);
                    if(p==tab.end()) { missing=true; break; }
                    const auto& r=p->second;
                    invalid|=!r.usable();
                    changed|=r.flags!=prev.flags;
                    total[t]=r.total();
                }
                if(missing) {++gap;continue;}
                if(invalid) {++bad;continue;}
                if(changed) {++swap;continue;}
                ++full;
                for(I pct:{1,5}){
                    I diff=(total[0]*pct+99)/100;
                    I cap=total[0]-diff;
                    if(total[167]<=cap || total[168]>cap) continue;
                    if(pct==1)++n1;else ++n5;
                    I cutoff=total[168]+diff;
                    array<int,7> masks{};
                    int runs=1;
                    for(int t=0;t<168;t++){
                        if(total[t]>=cutoff)masks[t/24]|=1<<(t%24);
                        runs+=t>0 && total[t]!=total[t-1];
                    }
                    ensure(masks[0]&1);
                    // Follow-up cross-check after the first aggregate. A single
                    // threshold reconstructed from the observed price changes
                    // must agree with counting individual hours and days.
                    array<I,7> floors{};
                    int counted=0;
                    I current=0;
                    for(int day=0;day<7;++day){
                        array<I,24> observed{};
                        int hits=0;
                        for(int hour=0;hour<24;++hour){
                            int t=day*24+hour;
                            if(!t || total[t]!=total[t-1]) current=total[t];
                            observed[hour]=current;
                            hits+=(masks[day]>>hour)&1;
                        }
                        sort(observed.begin(),observed.end());
                        floors[day]=observed[11];
                        counted+=hits>=13;
                    }
                    sort(floors.begin(),floors.end());
                    ensure((floors[2]>=cutoff)==(counted>=5));
                    cout<<cohort<<' '<<pct<<' '<<runs;
                    for(int m:masks)cout<<' '<<m;
                    cout<<'\n';
                }
            }
        }
        s.product.clear();s.data.clear();
    }
    void finish(Source& s){
        score(s);
        ensure(first==s.first && last==s.last);
        cout<<"S "<<cohort<<' '<<s.raw<<' '<<s.finished.size()<<' '<<anchored<<' '
            <<gap<<' '<<bad<<' '<<swap<<' '<<full<<' '<<n1<<' '<<n5<<'\n';
    }
};
int main(){
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    Source a(0,0), b(0,0);
    Week early{16285,16412,1}, late{16658,16699,2};
    string line;
    Fields f;
    while(getline(cin,line)) {
        if(!line.empty() && line.back()=='\r') line.pop_back();
        int n=0;
        string_view rest(line);
        while(n<16) {
            auto sep=rest.find('\t');
            f[n++]=rest.substr(0,sep);
            if(sep==string_view::npos) break;
            rest.remove_prefix(sep+1);
            if(n==16) ++n;
        }
        ensure(n==14 || n==16);
        Source& s=(n==14?a:b);
        Week& w=(n==14?early:late);
        if(s.product!=f[0])w.score(s);
        s.read(f);
    }
    ensure(cin.eof());
    early.finish(a);
    late.finish(b);
}
"""


def need(ok):
    if not ok:
        raise ValueError("Invalid weekly timing evidence")


def extract():
    need(
        source.digest(SOURCE) == source.ZIP_SHA
        and source.digest(REDUCER) == REDUCER_SHA
    )
    code = REDUCER.read_text().split("int main(", 1)[0] + EXTRACT
    with tempfile.TemporaryDirectory() as folder:
        binary = Path(folder) / "timing"
        subprocess.run(
            [
                "g++",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-O3",
                "-std=c++17",
                "-x",
                "c++",
                "-",
                "-o",
                binary,
            ],
            input=code.encode(),
            check=True,
        )
        with subprocess.Popen(
            [
                "tar",
                "--use-compress-program=pigz",
                "-xOf",
                SOURCE,
                "crawl1.txt",
                "crawl2.txt",
            ],
            stdout=subprocess.PIPE,
        ) as archive:
            raw = subprocess.check_output([binary], stdin=archive.stdout)
            need(archive.wait() == 0)
    return raw


def parse(raw):
    """One record per budget crossing. Masks stay in memory until aggregated."""
    tally = {}
    wanted = {(i, p): Counter() for i in WINDOWS for p in (1, 5)}
    runs = {k: Counter() for k in wanted}
    for line in raw.splitlines():
        head, *rest = line.split()
        if head == b"S":
            cohort, rows, products, *cols = map(int, rest)
            need(cohort not in tally and (rows, products) == WINDOWS[cohort][2:])
            tally[cohort] = dict(zip(KEYS, cols, strict=True))
        else:
            pct, length, *masks = map(int, rest)
            key = int(head), pct
            need(
                key in wanted
                and 1 <= length <= 168
                and len(masks) == 7
                and masks[0] & 1
                and all(0 <= x <= ALL for x in masks)
            )
            wanted[key][tuple(masks)] += 1
            runs[key][length] += 1
    need(set(tally) == set(WINDOWS))
    for (i, p), cases in wanted.items():
        need(
            tally[i]["one" if p == 1 else "five"] == cases.total() == runs[i, p].total()
        )
    return tally, wanted, runs


def reference(masks):
    return sum(x.bit_count() >= 13 for x in masks) >= 5


def paths(support, q):
    """Exact numerator among q**7 independent choices of a daily time offset."""
    dist = [1]
    for h in support:
        nxt = [0] * (len(dist) + 1)
        for successes, mass in enumerate(dist):
            nxt[successes] += mass * (q - h)
            nxt[successes + 1] += mass * h
        dist = nxt
    return sum(dist[5:])


def schedule(masks, n):
    """Return fixed/rotating offset predictions and independent phase count."""
    q = 24 // n
    base = ALL // ((1 << q) - 1)
    rows = [
        [(bits & (base << h)).bit_count() * 2 > n for h in range(q)] for bits in masks
    ]

    def cycle(step):
        return tuple(
            sum(row[(h + i * step) % q] for i, row in enumerate(rows)) >= 5
            for h in range(q)
        )

    return cycle(0), cycle(5), paths(list(map(sum, rows)), q)


def evaluate(cases, runs):
    need(cases.total() == runs.total())
    goals = sum(count for masks, count in cases.items() if reference(masks))
    result = {
        "windows": cases.total(),
        "wanted": goals,
        "runs": sum(x * n for x, n in runs.items()),
        "policies": {},
    }
    for n in SAMPLES:
        q = 24 // n
        fixed = [[0] * q, [0] * q]
        rotate = [[0] * q, [0] * q]
        draws = [0, 0]
        varies = 0
        for masks, count in cases.items():
            truth = reference(masks)
            a, b, p = schedule(masks, n)
            varies += count * (0 < sum(a) < q)
            for state, out in ((a, fixed), (b, rotate)):
                for h, pred in enumerate(state):
                    if pred != truth:
                        out[truth][h] += count
            draws[truth] += count * (q**7 - p if truth else p)
        result["policies"][str(n)] = {
            "fixed": fixed,
            "rotate": rotate,
            "independent": draws,
            "varies": varies,
        }
    return result


def synthetic():
    # Each week has a known registration quote and a known above-budget close.
    # Only the hourly reference test is varied. Delay applies to the scheduled
    # check near noon, still within the same UTC date.
    result = {}
    for label, day in (
        ("oneHourRise", 1 << 12),
        ("oneHourDip", ALL ^ (1 << 12)),
        ("tie", ((1 << 12) - 1) << 1),
        ("bareMajority", ((1 << 13) - 1) << 1),
    ):
        week = (ALL, day, day, day, day, day, ALL)
        a, b, p = schedule(week, 1)
        result[label] = {
            "criterion": reference(week),
            "noon": a[12],
            "oneHourLate": a[13],
            "rotatingFromNoon": b[12],
            "independentPassNumerator": p,
            "threePerDayFromNoon": schedule(week, 3)[0][4],
        }
    return result


def provenance():
    need(source.digest(PLAN) == PLAN_SHA and source.digest(REDUCER) == REDUCER_SHA)
    return {
        "plan": PLAN_SHA,
        "reducer": REDUCER_SHA,
        "archive": source.ZIP_SHA,
        "credit": source.CREDIT["source"],
        "url": source.CREDIT["url"],
        "definition": "Start at 00 UTC seven days ago. Compare yesterday 23 and today 12. Each of five or more days must have at least 13 of 24 observed totals above or equal to today's total plus the requested drop. Count only. No actual notifications.",
    }


def build(raw):
    tally, wanted, runs = parse(raw)
    payload = {"sources": provenance(), "panels": {}, "simulation": synthetic()}
    for i in WINDOWS:
        payload["panels"][str(i)] = {
            "counts": tally[i],
            "rowCount": WINDOWS[i][2],
            "products": WINDOWS[i][3],
            "targets": {str(p): evaluate(wanted[i, p], runs[i, p]) for p in (1, 5)},
        }
    return payload


def reference_bounds(week):
    """Exact low and high limits for the 13-hour, five-day reference.

    Integers are known cents. A missing observation and an unbounded upper
    result use None. This only addresses the historical condition, never a
    presently unavailable item or unverified budget crossing.
    """
    need(type(week) in (tuple, list) and len(week) == 7)
    lower, upper = [], []
    for day in week:
        need(type(day) in (tuple, list) and len(day) == 24)
        need(all(x is None or type(x) is int and x >= 0 for x in day))
        known = sorted(x for x in day if x is not None)
        lower.append(([0] * (24 - len(known)) + known)[11])
        if len(known) >= 12:
            upper.append(known[11])
    return sorted(lower)[2], sorted(upper)[2] if len(upper) >= 3 else None


def verify(payload):
    """Cross-check anonymous counts without loading the raw archive."""
    need(payload["sources"] == provenance())
    need(payload["simulation"] == synthetic())
    need(set(payload["panels"]) == {"1", "2"})
    for key, panel in payload["panels"].items():
        need((panel["rowCount"], panel["products"]) == WINDOWS[int(key)][2:])
        tally = panel["counts"]
        need(
            set(tally) == set(KEYS)
            and all(type(v) is int and v >= 0 for v in tally.values())
        )
        need(tally["anchors"] == sum(tally[k] for k in KEYS[1:5]))
        need(set(panel["targets"]) == {"1", "5"})
        for pct, target in panel["targets"].items():
            total, goals = target["windows"], target["wanted"]
            need(total == tally["one" if pct == "1" else "five"] <= tally["complete"])
            need(0 <= goals <= total <= target["runs"] <= 168 * total)
            need(set(target["policies"]) == {str(k) for k in SAMPLES})
            for divisor in SAMPLES:
                row = target["policies"][str(divisor)]
                q = 24 // divisor
                need(set(row) == {"fixed", "rotate", "independent", "varies"})
                need(0 <= row["varies"] <= total)
                need(len(row["independent"]) == 2)
                for method in ("fixed", "rotate"):
                    need(len(row[method]) == 2)
                    for j, limit in enumerate((total - goals, goals)):
                        numbers = row[method][j]
                        need(
                            len(numbers) == q
                            and all(type(n) is int and 0 <= n <= limit for n in numbers)
                        )
                        need(0 <= row["independent"][j] <= limit * q**7)
                        if method == "fixed":
                            need(max(numbers) - min(numbers) <= row["varies"])
                if q == 1:
                    need(
                        row
                        == {
                            "fixed": [[0], [0]],
                            "rotate": [[0], [0]],
                            "independent": [0, 0],
                            "varies": 0,
                        }
                    )


def read():
    need(source.digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes())
    verify(data)
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--crosscheck", action="store_true")
    args = p.parse_args()
    data = read()
    if args.crosscheck:
        need(data == build(extract()))
    for key, panel in data["panels"].items():
        case = panel["targets"]["5"]
        print(
            "Usual time",
            key,
            case["wanted"],
            "of",
            case["windows"],
            "eligible,",
            case["policies"]["1"]["varies"],
            "sensitive to fixed offset",
        )


if __name__ == "__main__":
    main()
