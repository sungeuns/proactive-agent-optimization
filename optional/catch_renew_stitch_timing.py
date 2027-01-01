"""Can nearby hours safely fill a gap in a fixed-hour seller history? Counts only."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from . import catch_renew_usual_history as daily
from . import catch_renew_usual_timing as hourly

source = hourly.source
need = hourly.need
PLAN = hourly.PLAN.with_name("catch-renew-stitch-timing-plan.ko.md")
OUT = hourly.OUT.with_name("catch-renew-stitch-timing.json")
PLAN_SHA = "fcc3bb7c68a1cb29933390a6470ada94c9c3c5053dc0fbc153bc7d20cfaabb97"
READER_SHA = "2e59f0c2883486b9d751a61a47e0dbe088b1bb3b5515fa4c454fbb499aac75b7"
PIN = "abf7ee6a41c5c69392236c37143bcbddcca20de35568f7003b96ab6ccf84a901"
METHODS = ("plus1", "plus6", "plus12", "plus23", "plus1and2", "eitherSide", "four")
SECTIONS = ("earlier", "yesterday", "gapEarlier", "gapYesterday")
KEYS = (
    "validRows",
    "tooEarly",
    "noPrevious",
    "gaps",
    "complete",
    "within",
    "entered",
    "qualified",
)
# Keep the exact reader and archive validation used for the time-of-day study.
# The per-product callback below retains neither the shop nor any quoted amount.
CALLBACK = r"""
struct Week {
    int first, last, cohort;
    I valid=0, early=0, absent=0, gaps=0, full=0, within=0, entered=0, qualified=0;
    map<string,I> patterns{};
    Week(int f, int l, int c): first(f), last(l), cohort(c) {}
    static I quote(const Source& s, const string& seller, int flags, int h) {
        auto item=s.data.find(h);
        if(item==s.data.end()) return -1;
        const auto& rows=item->second.sellers;
        auto it=rows.find(seller);
        if(it==rows.end() || !it->second.usable() || it->second.flags!=flags) return -1;
        return it->second.total();
    }
    void trial(const Source& s, const string& seller, int flags, int hour,
               bool yesterday, int known, I cap, I floor, I original) {
        // Classify using only the visible six days. No need to interpolate
        // if no missing price can reverse the outcome.
        bool gap=original<0;
        string tag;
        tag+=gap ? (yesterday ? 'Y' : 'E') : (yesterday ? 'y' : 'e');
        if (known<4 || (!yesterday && known>=5)) {
            tag+=known<4 ? 'n' : 'p';
            ++patterns[tag];
            return;
        }
        auto choose=[&](I amount) {
            return (known>=5 || amount>=floor) && (!yesterday || amount>cap);
        };
        tag+=gap ? '?' : (choose(original) ? '1' : '0');
        auto at=[&](int h){
            if((hour+h)/24<first) return I(-1);
            return quote(s,seller,flags,hour+h);
        };
        I a=at(1), b=at(2), c=at(-1), d=at(-2);
        auto record=[&](initializer_list<I> all) {
            I x=*all.begin();
            if(*min_element(all.begin(),all.end())<0) tag+='-';
            else if(*max_element(all.begin(),all.end())!=*min_element(all.begin(),all.end())) tag+='!';
            else if(!gap && x==original) tag+='=';
            else tag+=choose(x) ? '1' : '0';
        };
        record({a});record({at(6)});record({at(12)});record({at(23)});
        record({a,b});record({c,a});record({c,a,d,b});
        ++patterns[tag];
    }
    void score(Source& s) {
        if(s.product.empty()) return;
        ensure(s.finished.insert(s.product).second);
        map<pair<string,int>,pair<int,I>> registration;
        for(const auto& [h,slot]:s.data) {
            if(h%24!=0 || h/24<first || h/24>last) continue;
            for(const auto& [seller, row]:slot.sellers) {
                if(!row.usable()) continue;
                ++valid;
                auto reg=registration.emplace(make_pair(seller,row.flags),make_pair(h,row.total()));
                const auto& [start, initial]=reg.first->second;
                if(h-start<168) {++early;continue;}
                I cap=initial*95/100, floor=row.total()+(initial*5+99)/100;
                array<I,7> past{};
                int missing=0, above=0, lost=-1;
                for(int i=0;i<7;i++) {
                    I x=quote(s,seller,row.flags,h-168+24*i);
                    past[i]=x;
                    if(x<0) {++missing;lost=i;}
                    else above+=x>=floor;
                }
                if(past[6]<0) ++absent;
                else if(missing) ++gaps;
                else ++full;
                if(row.total()>cap || missing>1) continue;
                if(missing==1) {
                    if(lost==6 || past[6]>cap) {
                        trial(s,seller,row.flags,h-168+24*lost,lost==6,above,cap,floor,-1);
                    }
                    continue;
                }
                ++within;
                trial(s,seller,row.flags,h-24,true,above-(past[6]>=floor),cap,floor,past[6]);
                if(past[6]<=cap) continue;
                ++entered;
                qualified+=above>=5;
                for(int i=0;i<6;i++)
                    trial(s,seller,row.flags,h-168+24*i,false,above-(past[i]>=floor),cap,floor,past[i]);
            }
        }
        s.product.clear();s.data.clear();
    }
    void finish(Source& s) {
        score(s);
        ensure(s.first<=first && last==s.last);
        cout<<"S "<<cohort<<' '<<s.raw<<' '<<s.finished.size()<<' '<<valid<<' '<<early<<' '
            <<absent<<' '<<gaps<<' '<<full<<' '<<within<<' '<<entered<<' '<<qualified<<'\n';
        for(const auto& [tag,n]:patterns) cout<<cohort<<' '<<tag<<' '<<n<<'\n';
    }
};
"""
MAIN = "int main(" + hourly.EXTRACT.split("int main(", 1)[1].replace("16285,", "16328,")


def compile_reducer(binary):
    need(
        source.digest(PLAN) == PLAN_SHA
        and source.digest(hourly.REDUCER) == hourly.REDUCER_SHA
        and source.digest(source.ROOT / "optional/catch_renew_usual_timing.py")
        == READER_SHA
    )
    code = hourly.REDUCER.read_text().split("int main(", 1)[0] + CALLBACK + MAIN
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
        binary = Path(tmp) / "stitch"
        compile_reducer(binary)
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
    """Compact categories only. E/Y are real gaps, e/y are artificial masks."""
    panels = {}
    for line in raw.decode("ascii").splitlines():
        head, *rest = line.split()
        if head == "S":
            k, rows, products, *tally = map(int, rest)
            key = str(k)
            need(k in hourly.WINDOWS and key not in panels)
            need((rows, products) == hourly.WINDOWS[k][2:])
            panels[key] = {
                "counts": dict(zip(KEYS, tally, strict=True)),
                "histograms": {name: {} for name in SECTIONS},
            }
            continue
        need(head in panels)
        tag, count = rest
        need(tag and tag[0] in "eyEY")
        data = panels[head]["histograms"][SECTIONS["eyEY".index(tag[0])]]
        need(tag[1:] not in data and int(count) > 0)
        data[tag[1:]] = int(count)
    need(set(panels) == {"1", "2"})
    return panels


def summarize(hist, *, actual, last):
    """Separate fixed decisions from uncertain ones and preserve the truth label."""
    result = {"windows": 0, "fixedYes": 0, "fixedNo": 0}
    labels = ("unresolved",) if actual else ("wanted", "unwanted")
    result.update(dict.fromkeys(labels, 0))
    cols = (
        ("yes", "no", "missing", "conflict")
        if actual
        else (
            "tp",
            "fp",
            "fn",
            "tn",
            "holdYes",
            "holdNo",
            "missing",
            "conflict",
            "equalYes",
            "equalNo",
        )
    )
    result["methods"] = {name: dict.fromkeys(cols, 0) for name in METHODS}
    for tag, n in sorted(hist.items()):
        need(type(n) is int and n > 0)
        result["windows"] += n
        if tag in ("p", "n"):
            need(tag != "p" or not last)
            result["fixedYes" if tag == "p" else "fixedNo"] += n
            continue
        need(len(tag) == len(METHODS) + 1 and tag[0] in ("?" if actual else "01"))
        truth = tag[0] == "1"
        result[labels[0] if actual or truth else labels[1]] += n
        marks = tag[1:]
        need(set(marks) <= set("01-!" if actual else "01-!="))
        need("!" not in marks[:4])
        # Every consensus includes the +1 observation. Four hours include both pairs.
        for i, j in ((0, 4), (0, 5), (4, 6), (5, 6)):
            if marks[i] == "-":
                need(marks[j] == "-")
            if marks[i] == "!":
                need(marks[j] in "-!")
            if marks[j] not in "-!":
                need(marks[j] == marks[i])
        for m, v in zip(METHODS, marks, strict=True):
            row = result["methods"][m]
            if v in "-!":
                row["missing" if v == "-" else "conflict"] += n
                if not actual:
                    row["holdYes" if truth else "holdNo"] += n
            elif actual:
                row["yes" if v == "1" else "no"] += n
            else:
                if v == "=":
                    row["equalYes" if truth else "equalNo"] += n
                yes = truth if v == "=" else v == "1"
                row[("t" if yes == truth else "f") + ("p" if yes else "n")] += n
    need(result["windows"] == sum(result[k] for k in ("fixedYes", "fixedNo", *labels)))
    for row in result["methods"].values():
        if actual:
            need(sum(row.values()) == result["unresolved"])
        else:
            need(row["tp"] + row["fn"] + row["holdYes"] == result["wanted"])
            need(row["tn"] + row["fp"] + row["holdNo"] == result["unwanted"])
            need(row["missing"] + row["conflict"] == row["holdYes"] + row["holdNo"])
            need(row["equalYes"] <= row["tp"] and row["equalNo"] <= row["tn"])
    return result


def build(panels):
    need(source.digest(PLAN) == PLAN_SHA and source.digest(daily.OUT) == daily.PIN)
    need(
        source.digest(hourly.REDUCER) == hourly.REDUCER_SHA
        and source.digest(source.ROOT / "optional/catch_renew_usual_timing.py")
        == READER_SHA
    )
    control = json.loads(daily.OUT.read_bytes())
    daily.validate(control)
    need(set(panels) == set(control["panels"]))
    summary = {}
    for k, panel in panels.items():
        c = panel["counts"]
        ref = control["panels"][k]
        base = ref["policies"]["cap95drop5"]
        need(set(c) == set(KEYS) and all(type(n) is int and n >= 0 for n in c.values()))
        need(all(c[label] == ref["calendar"][label] for label in KEYS[:5]))
        need(
            all(c[label] == base["counts"][label] for label in ("entered", "qualified"))
        )
        need(c["complete"] >= c["within"] >= c["entered"])
        hist = panel["histograms"]
        need(set(hist) == set(SECTIONS))
        out = {
            name: summarize(hist[name], actual=i >= 2, last=i % 2 == 1)
            for i, name in enumerate(SECTIONS)
        }
        e, y, g, l = map(out.get, SECTIONS)
        need(e["windows"] == c["entered"] * 6)
        need(e["wanted"] + e["fixedYes"] == 6 * c["qualified"])
        need(
            [e[n] for n in ("fixedYes", "fixedNo", "wanted", "unwanted")]
            == [
                base["oneHidden"][n]
                for n in ("yes", "no", "unknownTrue", "unknownFalse")
            ]
        )
        need(y["windows"] == c["within"] and y["wanted"] == c["qualified"])
        need(
            g["windows"] <= sum(base["missing"].values())
            and l["windows"] <= c["noPrevious"]
        )
        summary[k] = out
    return {
        "sources": {
            "archive": source.ZIP_SHA,
            "reducer": hourly.REDUCER_SHA,
            "hourly": READER_SHA,
            "daily": daily.PIN,
            "plan": PLAN_SHA,
            "dates": daily.credit()["datesUTC"],
            "credit": source.CREDIT
            | {
                "changes": "Compared strict UTC 00 decisions with nearby hours under one-day masks. No quote or identifier rows."
            },
        },
        "methodOrder": list(METHODS),
        "panels": panels,
        "summary": summary,
    }


def read():
    need(source.digest(OUT) == PIN)
    result = json.loads(OUT.read_bytes())
    need(result == build(result["panels"]))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crosscheck", action="store_true")
    args = parser.parse_args()
    result = read()
    if args.crosscheck:
        need(result == build(parse(extract())))
    for panel, rows in result["summary"].items():
        print(
            "UTC 00",
            panel,
            rows["earlier"]["wanted"],
            rows["yesterday"]["wanted"],
            "eligible after masking",
        )


if __name__ == "__main__":
    main()
