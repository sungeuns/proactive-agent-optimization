"""Hourly seller prices after a known week of daily observations. Anonymous counts only."""

import argparse
import hashlib
import json
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from . import catch_renew_stitch_timing as reader
from . import catch_renew_usual_history as daily

hourly = reader.hourly
source = hourly.source
PLAN = reader.PLAN.with_name("catch-renew-intraday-market-plan.ko.md")
OUT = reader.OUT.with_name("catch-renew-intraday-market.json")
PLAN_PIN = "e15309ad30b35b4d1456fd60943374942b74c4c7d6ede1d6ab3b0687aaee6670"
FIRST_PIN = "09179ed1621bf4181350d2ac49d360c8d8f9139b33d8f56bad204b5a57d81337"
MAIN_PIN = "baa9a354d95a653f6495f142dbd0790eb9916744b6a0811727e03499817c138c"
PIN = "16245667d4778a604f749b8b1a89f7c7afb392451f93321d62471e24f8b07fe7"
FULL = (1 << 24) - 1
INTERVALS = (24, 12, 6, 3, 1)
FIELDS = (
    "priorWeek",
    "priorAndOpening",
    "watch",
    "observations",
    "opening",
    "withinOpening",
    "full",
    "partial",
    "absent",
    "riseOrFall",
    "lower",
    "opportunities",
    "products",
    "biggestProduct",
    "sellerIds",
    "biggestSeller",
    "two",
    "three",
)
CALLBACK = r"""
struct Week {
    int first, last, cohort;
    I prior=0, both=0, watch=0, observations=0, opening=0, within=0;
    I full=0, partial=0, absent=0, changes=0, lows=0, wanted=0;
    I products=0, top=0, largest=0, doubles=0, triples=0;
    unordered_map<string,I> counts{};
    map<array<int,8>, I> patterns{};
    Week(int f,int l,int c):first(f),last(l),cohort(c){}
    static I quote(const Hour *h, const string& seller, int flags) {
        if (!h) return -1;
        auto it=h->sellers.find(seller);
        if(it==h->sellers.end() || !it->second.usable() || it->second.flags!=flags) return -1;
        return it->second.total();
    }
    void score(Source& s) {
        if(s.product.empty()) return;
        ensure(s.finished.insert(s.product).second);
        vector<Hour*> slots((last-first+1)*24+1,nullptr);
        for(auto& [h,slot]:s.data) if(h>=24*first && h/24<=last) slots[h-first*24]=&slot;
        map<pair<string,int>,I> registration;
        I perProduct=0;
        // For each yesterday opening known, decide whom to watch before reading today.
        for(int d=0;d<last-first;++d) {
            const int h=(d+1)*24;
            if(!slots[h-24]) continue;
            for(const auto& [seller, row]:slots[h-24]->sellers) {
                if(!row.usable()) continue;
                I initial=registration.emplace(make_pair(seller,row.flags),row.total()).first->second;
                if(d<6) continue;
                auto get=[&](int delta){return quote(slots[h+delta],seller,row.flags);};
                array<I,7> prices{};
                for(int i=0;i<7;++i) prices[i]=get(-168+i*24);
                if(*min_element(prices.begin(),prices.end())<1) continue;
                ++prior;
                both+=get(0)>0;
                const I cap=initial*95/100;
                if(row.total()<=cap) continue;
                ++watch;
                const I drop=(initial*5+99)/100;
                sort(prices.begin(),prices.end());
                const I limit=min(cap,prices[2]-drop);
                int avail=0, hit=0, change=0, low=0, two=0, three=0, streak=0;
                I prev=-1, best=-1, pairLow=-1, tripleLow=-1;
                for(int i=0;i<24;++i) {
                    const I x=get(i);
                    if(x>0) {
                        ++observations;
                        if(!i) {++opening;within+=x<=cap;}
                        avail|=1<<i;
                        if(x<=limit) hit|=1<<i;
                        if(x!=prev) {
                            change|=1<<i; changes+=i!=0;
                            if(pairLow<0 || x<pairLow) {two|=1<<i; doubles+=i!=0;}
                            if(tripleLow<0 || x<tripleLow) {three|=1<<i; triples+=i!=0;}
                        }
                        streak=x==prev ? streak+1 : 1;
                        if(streak==2 && (pairLow<0 || x<pairLow)) pairLow=x;
                        if(streak==3 && (tripleLow<0 || x<tripleLow)) tripleLow=x;
                        if(best<0 || x<best) { best=x; low|=1<<i; lows+=i!=0; }
                    } else streak=0;
                    prev=x;
                }
                if(avail==0)++absent;
                else if(avail==(1<<24)-1)++full;
                else ++partial;
                if(!hit) continue;
                ++wanted;
                ++perProduct;
                largest=max(largest,++counts[seller]);
                auto edge=[&](I x){return x<0 ? -1 : int(x<=limit);};
                ++patterns[{avail,hit,change,low,two,three,edge(get(-1)),edge(get(24))}];
            }
        }
        top=max(top,perProduct);
        products+=perProduct>0;
        s.product.clear();s.data.clear();
    }
    void finish(Source& s){
        score(s);
        ensure(s.first<=first && s.last==last);
        cout<<"S "<<cohort<<' '<<s.raw<<' '<<s.finished.size()<<' '<<prior<<' '<<both
            <<' '<<watch<<' '<<observations<<' '<<opening<<' '<<within<<' '<<full
            <<' '<<partial<<' '<<absent<<' '<<changes<<' '<<lows<<' '<<wanted
            <<' '<<products<<' '<<top<<' '<<counts.size()<<' '<<largest
            <<' '<<doubles<<' '<<triples<<'\n';
        for(const auto& [tag,n]:patterns){
            cout<<cohort;
            for(int k:tag) cout<<' '<<k;
            cout<<' '<<n<<'\n';
        }
    }
};
"""


def need(ok):
    if not ok:
        raise ValueError("Invalid intraday replay evidence")


def check_files():
    need(
        source.digest(PLAN) == PLAN_PIN
        and source.digest(hourly.REDUCER) == hourly.REDUCER_SHA
        and source.digest(Path(reader.__file__)) == MAIN_PIN
        and source.digest(Path(hourly.__file__)) == reader.READER_SHA
    )


def compile_reader(binary):
    check_files()
    code = hourly.REDUCER.read_text().split("int main(", 1)[0] + CALLBACK + reader.MAIN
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


def extract():
    need(source.digest(hourly.SOURCE) == source.ZIP_SHA)
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / "intraday"
        compile_reader(binary)
        with subprocess.Popen(
            [
                "tar",
                "--use-compress-program=pigz",
                "-xOf",
                hourly.SOURCE,
                "crawl1.txt",
                "crawl2.txt",
            ],
            stdout=subprocess.PIPE,
        ) as archive:
            try:
                raw = subprocess.check_output([binary], stdin=archive.stdout)
            finally:
                archive.stdout.close()
            need(archive.wait() == 0)
    return raw


def parse(raw):
    panels = {}
    for line in raw.decode("ascii").splitlines():
        head, *fields = line.split()
        if head == "S":
            k, rows, products, *tally = map(int, fields)
            need(k in hourly.WINDOWS and (rows, products) == hourly.WINDOWS[k][2:])
            need(str(k) not in panels)
            panels[str(k)] = {
                "counts": dict(zip(FIELDS, tally, strict=True)),
                "patterns": [],
            }
        else:
            need(head in panels)
            panels[head]["patterns"].append(list(map(int, fields)))
    need(set(panels) == {"1", "2"})
    return panels


def schedule(period, phase=0):
    need(period in INTERVALS and 0 <= phase < period)
    return sum(1 << h for h in range(phase, 24, period))


POLICIES = {f"every{k}": schedule(k) for k in INTERVALS}
POLICIES.update({"change": 0, "low": 0, "two": 0, "three": 0})
METRICS = (
    "sameSlot",
    "sameFirstRun",
    "slotWait",
    "nextSlot",
    "nextFirstRun",
    "refreshed",
    "retryChecks",
    "twice",
    "twiceFirstRun",
    "secondChecks",
)


def initial(mask):
    """First *observed* contiguous spell. An unknown breaks it."""
    first = mask & -mask
    return ((mask + first) ^ mask) & mask


def measure(available, wanted, changes, trigger):
    """Check on publication or one observation later. The day stops at slot 23."""
    first = initial(wanted)
    hints = wanted & trigger
    # A day never carries a pending request to tomorrow. At most one recheck per hint.
    eligible = hints & (wanted >> 1)
    steady = available & ~changes
    stable = hints & (steady >> 1)
    twice = stable & (steady >> 2)
    need(not stable & ~eligible)

    # Charge through the first same-total confirmation. Later hints stay in the feed.
    def checks(marks, depth):
        candidates = hints & (FULL >> depth)
        if marks:
            candidates &= marks ^ (marks - 1)
        return candidates.bit_count()

    return (
        int(bool(hints)),
        int(bool(hints & first)),
        ((hints & -hints).bit_length() - (wanted & -wanted).bit_length())
        if hints
        else 0,
        int(bool(stable)),
        int(bool(stable & first)),
        int(bool(eligible)),
        checks(stable, 1),
        int(bool(twice)),
        int(bool(twice & first)),
        checks(twice, 2),
    )


def edges(available, wanted, prev, nxt):
    first = initial(wanted)
    begin = (first & -first).bit_length() - 1
    end = first.bit_length() - 1
    before = prev if begin == 0 else 0 if available & (1 << (begin - 1)) else -1
    after = nxt if end == 23 else 0 if available & (1 << (end + 1)) else -1
    later = wanted ^ first
    again = "singleRun"
    if later:
        gap = ((1 << later.bit_length()) - 1) ^ ((1 << (end + 1)) - 1)
        again = "return" if gap & available & ~wanted else "uncertainReturn"
    result = [
        "opens" if not begin else "laterOnly",
        "leftKnown" if before == 0 else "overnight" if before == 1 else "leftGap",
        "rightKnown" if after == 0 else "nextDay" if after == 1 else "rightGap",
        again,
    ]
    if begin == end:
        result.append("oneSample")
    if end == 23:
        result.append("lastSlot")
    if before == after == 0:
        result.append("bounded")
        if begin == end:
            result.append("boundedOne")
        if begin and end < 23:
            result.append("inside")
    return result


TAGS = (
    "opens",
    "laterOnly",
    "leftKnown",
    "overnight",
    "leftGap",
    "rightKnown",
    "nextDay",
    "rightGap",
    "singleRun",
    "return",
    "uncertainReturn",
    "oneSample",
    "lastSlot",
    "bounded",
    "boundedOne",
    "inside",
)


def blank():
    return {
        "cases": 0,
        "edges": dict.fromkeys(TAGS, 0),
        "methods": {k: dict.fromkeys(METRICS, 0) for k in POLICIES},
        "phases": {str(k): [0] * k for k in INTERVALS},
    }


def validate_row(row):
    need(len(row) == 9 and all(type(x) is int for x in row))
    avail, hit, change, low, two, three, prev, nxt, count = row
    need(prev in (-1, 0, 1) and nxt in (-1, 0, 1) and count > 0)
    need(
        0 < hit <= FULL and 0 < low <= FULL and 0 < avail <= FULL and 0 < change <= FULL
    )
    need(
        not ((hit | change) & ~avail)
        and not (low & ~two)
        and not (two & ~three)
        and not (three & ~change)
    )
    need(not ((avail & ~(avail << 1)) & ~change))
    need(not ((hit ^ (hit << 1)) & avail & ~change))
    need(low & (avail & -avail) and low & (hit & -hit))
    need(not ((low & ~((hit & -hit) - 1)) & ~hit))
    same = avail & ~change
    for selected, confirmed in ((two, same), (three, same & (same << 1))):
        if not confirmed:
            need(selected == change)
        else:
            need(not ((change & ~selected) & ((confirmed & -confirmed) - 1)))
        confirmed &= hit
        if confirmed:
            need(not ((selected & ~((confirmed & -confirmed) - 1)) & ~hit))


def summarize(panel, ref):
    counts, patterns = panel["counts"], panel["patterns"]
    need(set(panel) == {"counts", "patterns"})
    need(
        set(counts) == set(FIELDS)
        and all(type(x) is int and x >= 0 for x in counts.values())
    )
    base = ref["policies"]["cap95drop5"]["counts"]
    need(counts["priorAndOpening"] == ref["calendar"]["complete"])
    need(
        counts["priorWeek"]
        >= counts["priorAndOpening"]
        >= counts["opening"]
        >= counts["withinOpening"]
        == base["entered"]
    )
    need(
        counts["priorWeek"]
        >= counts["watch"]
        == counts["full"] + counts["partial"] + counts["absent"]
    )
    need(counts["full"] <= counts["opening"] <= counts["full"] + counts["partial"])
    need(
        24 * counts["full"] + counts["partial"]
        <= counts["observations"]
        <= 24 * counts["full"] + 23 * counts["partial"]
    )
    need(
        counts["observations"] - counts["opening"]
        >= counts["riseOrFall"]
        >= counts["three"]
        >= counts["two"]
        >= counts["lower"]
    )
    for group, high in (("products", "biggestProduct"), ("sellerIds", "biggestSeller")):
        need(
            1 <= counts[high] <= counts["opportunities"] <= counts[group] * counts[high]
        )
        need(counts[high] + counts[group] - 1 <= counts["opportunities"])
    need(counts["products"] <= ref["calendar"]["products"])
    tables = {k: blank() for k in ("all", "full", "partial")}
    slots = {str(k): [schedule(k, i) for i in range(k)] for k in INTERVALS}
    signals = Counter()
    last = []
    for row in patterns:
        validate_row(row)
        need(last < row[:-1])
        last = row[:-1]
        avail, hit, change, low, two, three, prev, nxt, n = row
        signals["riseOrFall"] += n * (change & ~1).bit_count()
        signals["lower"] += n * (low & ~1).bit_count()
        signals["two"] += n * (two & ~1).bit_count()
        signals["three"] += n * (three & ~1).bit_count()
        destinations = tables["all"], tables["full" if avail == FULL else "partial"]
        for result in destinations:
            result["cases"] += n
            for key in edges(avail, hit, prev, nxt):
                result["edges"][key] += n
            for k, order in slots.items():
                for ix, mask in enumerate(order):
                    if mask & hit:
                        result["phases"][k][ix] += n
        outcomes = {}
        for name, trigger in (
            POLICIES | {"change": change, "low": low, "two": two, "three": three}
        ).items():
            values = measure(avail, hit, change, trigger)
            outcomes[name] = values
            for result in destinations:
                entry = result["methods"][name]
                for key, v in zip(METRICS, values, strict=True):
                    entry[key] += n * v
        need(
            all(
                outcomes[name][:5] == outcomes["every1"][:5]
                for name in ("change", "two", "three")
            )
        )
        need(
            outcomes["change"][7:9] == outcomes["three"][7:9] == outcomes["every1"][7:9]
        )
    for k, v in signals.items():
        need(v <= counts[k])
    need(tables["all"]["cases"] == counts["opportunities"])
    need(tables["all"]["edges"]["opens"] == base["qualified"])
    need(
        tables["full"]["cases"] <= counts["full"]
        and tables["partial"]["cases"] <= counts["partial"]
    )
    for table in tables.values():
        n = table["cases"]
        e = table["edges"]
        need(
            n
            == e["opens"] + e["laterOnly"]
            == e["leftKnown"] + e["overnight"] + e["leftGap"]
        )
        need(
            n
            == e["rightKnown"] + e["nextDay"] + e["rightGap"]
            == e["singleRun"] + e["return"] + e["uncertainReturn"]
        )
        need(e["inside"] <= e["bounded"] and e["boundedOne"] <= e["oneSample"])
        m = table["methods"]
        need(
            all(
                m[k]["sameFirstRun"] == n
                for k in ("every1", "change", "low", "two", "three")
            )
        )
        need(m["every24"]["sameSlot"] == e["opens"])
        need(
            all(
                m[f"every{k}"]["sameSlot"] == table["phases"][str(k)][0]
                for k in INTERVALS
            )
        )
        for entry in m.values():
            need(
                entry["nextFirstRun"]
                <= entry["nextSlot"]
                <= entry["refreshed"]
                <= entry["sameSlot"]
                <= n
            )
            need(entry["nextFirstRun"] <= entry["sameFirstRun"] <= entry["sameSlot"])
            need(entry["nextSlot"] <= entry["retryChecks"] <= 23 * n)
            need(entry["twiceFirstRun"] <= entry["twice"] <= entry["nextSlot"])
            need(entry["twice"] <= entry["secondChecks"] <= 22 * n)
    need(not tables["full"]["edges"]["uncertainReturn"])
    return tables


def original(panels):
    out = {}
    for k, p in panels.items():
        pats = Counter()
        for row in p["patterns"]:
            pats[tuple(row[:4] + row[6:-1])] += row[-1]
        out[k] = {
            "counts": {
                k: v for k, v in p["counts"].items() if k not in ("two", "three")
            },
            "patterns": [[*tag, n] for tag, n in sorted(pats.items())],
        }
    return hashlib.sha256(
        json.dumps(out, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def build(panels):
    check_files()
    need(source.digest(daily.OUT) == daily.PIN)
    baseline = json.loads(daily.OUT.read_bytes())
    daily.validate(baseline)
    need(set(panels) == set(baseline["panels"]))
    need(original(panels) == FIRST_PIN)
    return {
        "source": daily.credit()
        | {
            "plan": PLAN_PIN,
            "reader": hourly.REDUCER_SHA,
            "driver": MAIN_PIN,
            "initial": FIRST_PIN,
            "hourly": reader.READER_SHA,
            "baseline": daily.PIN,
            "credit": source.CREDIT
            | {
                "changes": "Hourly availability and price-change masks for qualified seller-days. No identifiers or quotes."
            },
        },
        "patternOrder": [
            "available",
            "qualified",
            "changes",
            "newLows",
            "two",
            "three",
            "previous23",
            "next00",
            "count",
        ],
        "panels": panels,
        "summary": {k: summarize(x, baseline["panels"][k]) for k, x in panels.items()},
    }


def read():
    need(source.digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes())
    need(data == build(data["panels"]))
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", action="store_true")
    args = parser.parse_args()
    data = read()
    if args.raw:
        need(data == build(parse(extract())))
    for k, v in data["summary"].items():
        print(
            k,
            "seller-days",
            v["all"]["cases"],
            "qualifying at 00",
            v["all"]["edges"]["opens"],
            "unchanged next slot after new low",
            v["all"]["methods"]["low"]["nextSlot"],
        )


if __name__ == "__main__":
    main()
