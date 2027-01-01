"""Check the frozen four-slot, sixteen-row schedule on additional Serbian chains."""

import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from . import catch_renew_budget as budget
from . import catch_renew_reads as capped

lab = budget.lab
check = lab.check
PLAN = lab.PLAN.with_name("catch-renew-chain-plan.ko.md")
PLAN_PIN = "7919b0094809241edb0b3d51b83dad09f9c0761302884cd1e040bb2ba630a15b"
RAW = lab.RAW.with_name("renew-chain")
FILE = lab.FILE.with_name("catch-renew-chain.json")
DATA_PIN = "fb3f451f1e7f33b694f151265c4fc27d19961c82c6f11b40a93be3b0c6007442"
STRICT_PIN = "10a91e9b893589079c89ab22365f38152c40cb5fd36472e958a790eb0b992671"
SOURCES = {
    "lidl": (
        "68f61917f9daecc02d803b84",
        "https://www.lidl.rs/explore/assets/webPriceData/rs/cene_proizvoda_Lidl.csv",
        "0734cfb152310a53893238f09c71a7bb1bbf665d66e78b626f1de9de1d2a9592",
    ),
    "idea": (
        "68f61c62dc53a8c8410427f1",
        "https://ideacenovnici.blob.core.windows.net/cenovnici/drzavni/cene_proizvoda_ideamarketi.csv",
        "b7814030784380d68185c913274a105339477ed3e33a859e2a08622a41d939b7",
    ),
}


def sources():
    check(lab.digest(PLAN) == PLAN_PIN)
    return {
        chain: {
            "source": f"https://data.gov.rs/sr/datasets/{identifier}/",
            "uri": url,
            "download_utc": "2026-12-29",
            "license": "Serbian Open Data License",
            "sha256": sha,
        }
        for chain, (identifier, url, sha) in SOURCES.items()
    }


def nul_triple(row):
    """Post-hoc. Refuse any mixed marker or any NUL in a different column."""
    check(len(row) == 15)
    if not any("\x00" in x for x in row):
        return False
    check(row[10:13] == ["\x00"] * 3)
    check(not any("\x00" in x for x in row[:10] + row[13:]))
    return True


def markers(path):
    counts = Counter()
    nul = Counter()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, delimiter=";", strict=True)
        header = next(reader)
        check(not any("\x00" in x for x in header))
        for row in reader:
            if nul_triple(row):
                nul[str(lab.day(row[7]))] += 1
                continue
            amount, start, end = (x.strip() for x in row[10:13])
            if amount and not start and not end:
                try:
                    unit = lab.cents(amount)
                except ValueError:
                    continue
                if unit == 0:
                    counts[amount] += 1
    return dict(counts), dict(nul)


def normalized(path, expected):
    raw = path.read_bytes()
    token = b";\x00;\x00;\x00;"
    check(raw.count(token) == expected and raw.count(b"\x00") == 3 * expected)
    with TemporaryDirectory() as tmp:
        target = Path(tmp) / "normalized.csv"
        target.write_bytes(raw.replace(token, b";;;;"))
        return lab.read(target)


def extract():
    evidence = {}
    for chain, info in sources().items():
        path = RAW / f"{chain}.csv"
        check(lab.digest(path) == info["sha256"])
        zeros, nul = markers(path)
        check(set(zeros) <= {"0"})
        panels, audit = lab.read(path)
        evidence[chain] = {
            "audit": audit,
            "zero": zeros,
            "nul": nul,
            "strict": budget.extract_chain(chain, panels),
        }
        if zeros:
            alternative, _ = lab.read(path, zero=True)
            evidence[chain]["alternate"] = budget.extract_chain(chain, alternative)
        del panels
        if nul:
            check(chain == "idea")
            alternative, inspected = normalized(path, sum(nul.values()))
            evidence[chain]["nul_sensitivity"] = budget.extract_chain(
                chain, alternative
            )
            evidence[chain]["nul_audit"] = inspected
            evidence[chain]["diagnostic"] = identity_stats(
                chain, alternative, evidence[chain]["nul_sensitivity"]
            )
            del alternative
    return evidence


def identity_stats(chain, panels, queues):
    """Report aggregate repetition only. Never export item identifiers."""
    labels = sorted({key[1] for key, r in panels[0].items() if r and r.end})
    output = []
    across = set()
    for label, queue in zip(labels, queues, strict=True):
        items = sorted(
            (
                key
                for key, r in panels[0].items()
                if key[1] == label
                and r
                and r.end
                and panels[-1].get(key)
                and panels[-1][key].end
            ),
            key=lambda k: budget.draw((chain, *k), "tie"),
        )
        rows = queue["rows"]
        check(len(items) == len(rows))
        all_choices, _, examined = budget.backwards(rows, 4, True)
        selected = ordered(rows, "expiry")[0]
        stats = Counter()
        for i in sorted(
            range(len(rows)), key=lambda i: budget.order("expiry", rows[i])
        )[:examined]:
            key = items[i]
            history = [p.get(key) for p in panels]
            check(rows[i].changed == int(history[0].unit != history[-1].unit))
            if i in all_choices and i not in selected:
                across.add((key[0], key[2]))
                stats["missed"] += 1
                stats["same_initial"] += int(not rows[i].changed)
                stats["only_october"] += int(rows[i].normal == 1)
            if i not in all_choices:
                stats["rejected"] += 1
                if all(x and x.end for x in history):
                    stats["discount_all_dates"] += 1
                    stats["same_all_dates"] += int(len({x.unit for x in history}) == 1)
        output.append(dict(stats))
    return {"lists": output, "distinct_missed_barcode_units": len(across)}


def ordered(rows, method):
    def rank(i):
        r = rows[i]
        if method == "change_first":
            return r.due, -r.changed, r.price
        if method == "reverse_ties":
            return r.due, r.price, -i
        return budget.order(method, r)

    def read(i, month):
        r = rows[i]
        bit = 1 << (month - 10)
        return None if r.missing & bit else (bool(r.normal & bit), bool(r.higher & bit))

    return capped.search(sorted(range(len(rows)), key=rank), read, 4, 16)


def diagnostic(queues):
    out = {}
    for method in ("expiry", "change_first", "reverse_ties", "price", "discount"):
        total = Counter()
        for q in queues:
            rows = [budget.Row(*r) for r in q["rows"]]
            ids, calls = ordered(rows, method)
            prior = ordered(rows, "expiry")[0]
            total.update(
                reads=calls,
                hits=sum(rows[i].truth is True for i in ids),
                unknown=sum(rows[i].truth is None for i in ids),
                same=sum(not rows[i].changed for i in ids),
                retained=len(set(ids) & set(prior)),
            )
        out[method] = dict(total)
    return out


def summarize(chain, queues):
    counts = Counter()
    details = []
    for queue in queues:
        rows = [budget.Row(*row) for row in queue["rows"]]
        eligible = sum(row.truth is True for row in rows)
        enrolled = sum(n for _, _, n in queue["cost"])
        check(enrolled >= len(rows))
        counts.update(
            enrolled=enrolled,
            current=len(rows),
            complete=sum(row.complete for row in rows),
            eligible=eligible,
            ceiling=min(4, eligible),
            lists=1,
        )
        details.append(
            {
                "eligible": eligible,
                "enrolled": enrolled,
                "current": len(rows),
                "bounded": capped.trial(queue, 4, 4),
                "open": capped.trial(queue, 4, None),
            }
        )
    data = {chain: queues}
    baseline = {
        mode: budget.aggregate(data, mode, (4,))["4"]
        for mode in ("price", "expiry", "two", "archive")
    }
    series = {}
    for factor in capped.FACTORS:
        label = str(4 * factor) if factor else "open"
        total = Counter()
        for q in queues:
            total.update(capped.trial(q, 4, factor))
        check(total["hits"] <= counts["ceiling"])
        series[label] = dict(total)
    return {
        "overview": dict(counts),
        "lists": details,
        "baseline": baseline,
        "series": series,
    }


def report(evidence):
    check(evidence.keys() == SOURCES.keys())
    result = {}
    for chain, record in evidence.items():
        audit = record["audit"]
        check(len(audit) == 5 and all(x["rows"] > 0 for x in audit))
        strict = summarize(chain, record["strict"])
        check(strict["overview"]["enrolled"] == audit[0]["sale"])
        alternate = summarize(chain, record.get("alternate", record["strict"]))
        sensitivity = summarize(chain, record.get("nul_sensitivity", record["strict"]))
        second = record.get("nul_audit", audit)
        for day, first, next_row in zip(lab.DATES, audit, second, strict=True):
            check(
                first["rows"] == next_row["rows"] and first["sale"] == next_row["sale"]
            )
            check(
                next_row["regular"] - first["regular"]
                == first["unknown_keys"] - next_row["unknown_keys"]
                == record["nul"].get(str(day), 0)
            )
        result[chain] = {
            "source_rows": sum(x["rows"] for x in audit),
            "zero": sum(record["zero"].values()),
            "nul": sum(record["nul"].values()),
            "strict": strict,
            "alternate": alternate,
            "posthoc_nul": sensitivity,
            "posthoc_order": {
                mode: diagnostic(record.get(field, record["strict"]))
                for mode, field in (("strict", "strict"), ("nul", "nul_sensitivity"))
            },
        }
    old = json.loads(budget.FILE.read_bytes())
    budget.verify(old)
    result["previous_order"] = {
        chain: diagnostic(queues) for chain, queues in old["evidence"].items()
    }
    result["previous_order"]["univerexport_zero"] = diagnostic(old["alternate_only"])
    return result


def build():
    info = sources()
    facts = extract()
    return {
        "plan": PLAN_PIN,
        "sources": info,
        "evidence": facts,
        "results": report(facts),
    }


def verify(doc):
    check(doc["plan"] == PLAN_PIN and doc["sources"] == sources())
    initial = {
        k: {f: v[f] for f in ("zero", "audit", "strict")}
        for k, v in doc["evidence"].items()
    }
    check(hashlib.sha256(lab.encode(initial)).hexdigest() == STRICT_PIN)
    check(hashlib.sha256(lab.encode(doc["evidence"])).hexdigest() == DATA_PIN)
    score = report(doc["evidence"])
    check(lab.encode(score) == lab.encode(doc["results"]))
    return score


if __name__ == "__main__":
    check(sys.argv[1:] in ([], ["--replay"]))
    doc = json.loads(FILE.read_bytes())
    out = verify(doc)
    if sys.argv[1:]:
        check(lab.encode(doc) == lab.encode(build()))
    print(
        json.dumps(
            {
                k: {
                    arm: {mode: v[arm]["series"][mode] for mode in ("16", "open")}
                    for arm in ("strict", "posthoc_nul")
                }
                for k, v in out.items()
                if k in SOURCES
            },
            sort_keys=True,
        )
    )
