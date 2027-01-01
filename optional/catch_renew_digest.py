"""One offline digest per return, with an explicit bound on verified items."""

import argparse
import json
from collections import Counter

from . import catch_renew_notice_retest as retest

audit, n = retest.audit, retest.n
check, sha, encode = n.check, n.sha, n.encode
OUT = n.OUT.with_name("catch-renew-digest.json")
PLAN = n.ext.ROOT / "research/catch-renew-digest-plan.ko.md"
PIN = "19fba0242e078f6a586701e1beaff26d707b9be68da5e97ffb3eea65e1aa4ebe"
RESULT = "7153604e63f1ed2754ae443cedec17868abeb316086a4ffd20a6282fc7c4af21"
CAPS = {"1": 1, "2": 2, "3": 3, "5": 5, "all": 32}
POLICIES = ("price", "drop", "middle", "union", "history", "local")
SCOPES = ("complete", "recovered")
BASE = (
    "selected",
    "hits",
    "same_hits",
    "outside",
    "covered",
    "all_covered",
    "clean",
    "mixed",
    "wrong",
    "messages",
    "quiet",
    "margin_cents",
    "regular_cents",
)
PAIRED = ("gain", "loss", "list_gain", "list_loss")
EFFECTS = tuple(f"{mode}_{k}" for mode in ("history", "gap") for k in PAIRED)
DERIVED = (
    "missed",
    "saved_messages",
    "added_hits",
    "added_checks",
    "added_outside",
    "extra_checks",
)
TOTALS = (
    "known",
    "empty",
    "lists",
    "eligible",
    "target_lists",
    "same",
    "margin_cents",
    "regular_cents",
)


def sources():
    return {
        "plan": sha(PLAN.read_bytes()),
        "notice": n.RESULT,
        "gaps": audit.RESULT,
        "retest": retest.RESULT,
    }


def groups(panels, gap):
    """Use the same fixed sample before seeing any future availability or price."""
    for t in range(len(panels) - gap):
        enrolled = sorted(
            (key for key, v in panels[t].items() if v > 0), key=lambda k: sha(encode(k))
        )[:512]
        for start in range(0, len(enrolled), 32):
            yield (
                t,
                start // 32,
                [
                    tuple(rows.get(k, 0) for rows in panels[t : t + gap + 1])
                    for k in enrolled[start : start + 32]
                ],
            )


def rank(paths, recover):
    """Return only positions and valid savings. No private condition changes ranking."""
    rows, local, truth = [], [], {}
    for pos, path in enumerate(paths, 1):
        status = audit.classify(path)
        if recover:
            row = retest.recover(pos, path)
            if row is None:
                continue
            row = [*row, path[(len(path) - 1) // 2]]
        else:
            row = n.watch(pos, path)
            if row is None:
                continue
        rows.append(row)
        # Independent local recorder loses its last normal at every gap.
        last = 0
        for value in path[1:-1]:
            if value <= 0:
                last = -value
        if 0 < path[-1] <= path[0] and path[-1] < last:
            local.append((path[-1] - path[0], pos))
        if status == "eligible":
            truth[pos] = (path[0] - path[-1], last - path[-1])
    choices = {p: n.choose(rows, p) for p in ("price", "drop", "middle", "history")}
    choices["local"] = [pos for _, pos in sorted(local)]
    either = set(choices["drop"]) | set(choices["middle"])
    choices["union"] = [pos for pos in choices["price"] if pos in either]
    check(
        choices["history"] == choices["local"] and set(choices["history"]) == set(truth)
    )
    return len(rows), truth, choices


def tally(truth, selected):
    """A mixed digest counts as reached, but not as a clean digest."""
    check(len(selected) == len(set(selected)))
    hits = truth.keys() & set(selected)
    outside = len(selected) - len(hits)
    return hits, {
        "selected": len(selected),
        "hits": len(hits),
        "outside": outside,
        "same_hits": sum(truth[pos][0] == 0 for pos in hits),
        "margin_cents": sum(truth[pos][0] for pos in hits),
        "regular_cents": sum(truth[pos][1] for pos in hits),
        "covered": int(bool(hits)),
        "all_covered": int(bool(truth) and len(truth) == len(hits)),
        "clean": int(bool(hits) and not outside),
        "mixed": int(bool(hits) and bool(outside)),
        "wrong": int(bool(outside) and not hits),
        "messages": int(bool(selected)),
        "quiet": int(not truth and not selected),
    }


def difference(before, after):
    return (
        len(after - before),
        len(before - after),
        int(bool(after) and not before),
        int(bool(before) and not after),
    )


def blank():
    return {
        **dict.fromkeys(TOTALS, 0),
        "policies": {
            policy: {
                k: {**dict.fromkeys(BASE + EFFECTS, 0), "sizes": Counter()}
                for k in CAPS
            }
            for policy in POLICIES
        },
    }


def add(scope, records, prior=None):
    known, truth, choices = records
    scope["known"] += known
    scope["empty"] += not known
    scope["lists"] += bool(known)
    scope["eligible"] += len(truth)
    scope["target_lists"] += bool(truth)
    scope["same"] += sum(a == 0 for a, b in truth.values())
    scope["margin_cents"] += sum(a for a, b in truth.values())
    scope["regular_cents"] += sum(b for a, b in truth.values())
    credited = {}
    for tag, cap in CAPS.items():
        reference = set(choices["history"][:cap])
        for policy, items in choices.items():
            row = scope["policies"][policy][tag]
            hits, fields = tally(truth, items[:cap])
            if not known:
                fields["quiet"] = 0
            for key, value in fields.items():
                row[key] += value
            if fields["messages"]:
                row["sizes"][str(fields["selected"])] += 1
            credited[tag, policy] = hits
            before = hits if prior is None else prior[tag, policy]
            for key, value in zip(
                EFFECTS,
                difference(hits, reference) + difference(before, hits),
                strict=True,
            ):
                row[key] += value
    return credited


def finish(scope, enrolled, gap):
    scope["excluded"] = enrolled - scope["known"]
    scope["intermediate_checks"] = {
        p: enrolled * ((gap - 1) if p == "local" else int(p in ("middle", "union")))
        for p in POLICIES
    }
    for policy in scope["policies"].values():
        last = Counter()
        for tag in CAPS:
            row = policy[tag]
            row["missed"] = scope["eligible"] - row["hits"]
            row["saved_messages"] = row["selected"] - row["messages"]
            row["extra_checks"] = row["selected"] - policy["1"]["selected"]
            for metric, field in (
                ("added_hits", "hits"),
                ("added_checks", "selected"),
                ("added_outside", "outside"),
            ):
                row[metric] = row[field] - last[field]
            row["sizes"] = dict(row["sizes"])
            last = row


def ticket(start, batch, record):
    size, truth, choices = record
    return [
        start,
        batch,
        size,
        sorted(truth),
        *((choices[p] or [0])[0] for p in ("price", "history")),
    ]


def window(panels, gap, days, expected, restored=None):
    complete, recovered = blank(), blank()
    tickets, extra = [], []
    legacy = {
        p: {
            str(k): Counter(selected=0, hits=0, covered=0, quiet=0, outside=0)
            for k in n.LIMITS
        }
        for p in n.POLICIES
    }
    statuses = Counter()
    for start, batch, paths in groups(panels, gap):
        statuses.update(audit.classify(path) for path in paths)
        a = rank(paths, False)
        b = rank(paths, True)
        check(a[1].items() <= b[1].items())
        prior = add(complete, a)
        add(recovered, b, prior)
        if a[0]:
            tickets.append(ticket(start, batch, a))
            for policy, table in legacy.items():
                for k, base in table.items():
                    _, fields = tally(a[1], a[2][policy][: int(k)])
                    base.update({name: fields[name] for name in base})
        if b[0]:
            extra.append(ticket(start, batch, b))
    check(tickets == expected["tickets"] and legacy == expected["policies"])
    if restored is not None:
        check(extra == restored)
    enrolled = sum(statuses.values())
    finish(complete, enrolled, gap)
    finish(recovered, enrolled, gap)
    return {
        "days": days,
        "enrolled": enrolled,
        "missing_end": statuses["missing_end"],
        "missing_proof": statuses["missing_proof"],
        "complete": complete,
        "recovered": recovered,
    }


def replay():
    check(sources()["plan"] == PIN)
    n.verify()
    retest.verify()
    source = json.loads(n.OUT.read_bytes())["groups"]
    recovered = json.loads(retest.OUT.read_bytes())["tickets"]
    prior = audit.verify()["groups"]
    output = {}
    for name in n.DATA:
        meta, panels = n.load(name)
        check(all(meta[key] == source[name][key] for key in meta))
        runs = output[name] = {}
        for gap in n.GAPS:
            key = str(gap)
            repeat = recovered if name == "supplement" and gap == 7 else None
            days = gap * (2 if name == "supplement" else 1)
            item = window(panels, gap, days, source[name]["windows"][key], repeat)
            item["possible_lists"] = prior[name][key]["totals"]["possible"]
            runs[key] = item
    return validate({"sources": sources(), "groups": output})


def counts(row, names):
    check(all(type(row[k]) is int and row[k] >= 0 for k in names))


def check_pair(row, key, before, after):
    for unit, tag in (("hits", ""), ("covered", "list_")):
        gain, loss = (row[f"{key}_{tag}{k}"] for k in ("gain", "loss"))
        check(gain <= after[unit] and loss <= before[unit])
        check(before[unit] + gain == after[unit] + loss)


def validate_scope(scope, first, enrolled, gap):
    check(set(scope) == {*TOTALS, "excluded", "intermediate_checks", "policies"})
    counts(scope, (*TOTALS, "excluded"))
    check(scope["known"] + scope["excluded"] == enrolled)
    check(scope["target_lists"] <= scope["lists"] <= scope["known"])
    check(scope["target_lists"] <= scope["eligible"] <= scope["known"])
    check(scope["same"] <= scope["eligible"] <= scope["regular_cents"])
    check(scope["lists"] + scope["empty"] == enrolled // 32)
    records = scope["policies"]
    check(set(records) == set(scope["intermediate_checks"]) == set(POLICIES))
    check(records["history"] == records["local"])
    counts(scope["intermediate_checks"], POLICIES)
    for policy, table in records.items():
        weight = {"middle": 1, "union": 1, "local": gap - 1}.get(policy, 0)
        check(scope["intermediate_checks"][policy] == weight * enrolled)
        check(set(table) == set(CAPS))
        last = Counter()
        full = table["all"]
        for tag, cap in CAPS.items():
            row = table[tag]
            check(set(row) == {*BASE, *EFFECTS, *DERIVED, "sizes"})
            counts(row, BASE + EFFECTS + DERIVED)
            sizes = row["sizes"]
            check(
                type(sizes) is dict
                and all(
                    k in {str(i) for i in range(1, cap + 1)}
                    and type(v) is int
                    and v > 0
                    for k, v in sizes.items()
                )
            )
            check(sum(sizes.values()) == row["messages"] <= scope["lists"])
            check(
                sum(int(k) * v for k, v in sizes.items())
                == row["selected"]
                <= scope["known"]
            )
            nested = Counter()
            for k, count in full["sizes"].items():
                nested[str(min(cap, int(k)))] += count
            check(nested == sizes)
            check(row["selected"] == row["hits"] + row["outside"])
            check(row["hits"] + row["missed"] == scope["eligible"])
            check(row["same_hits"] <= min(scope["same"], row["hits"]))
            check(row["hits"] - row["same_hits"] <= scope["eligible"] - scope["same"])
            check(
                row["covered"] == row["clean"] + row["mixed"] <= scope["target_lists"]
            )
            check(row["all_covered"] <= row["covered"] <= row["hits"])
            check(row["messages"] == row["covered"] + row["wrong"])
            check(row["wrong"] + row["mixed"] <= row["outside"])
            check(row["quiet"] <= scope["lists"] - scope["target_lists"])
            check(row["saved_messages"] == row["selected"] - row["messages"])
            check(row["extra_checks"] == row["selected"] - table["1"]["selected"])
            check(
                row["hits"] - row["same_hits"]
                <= row["margin_cents"]
                <= scope["margin_cents"]
            )
            check(row["hits"] <= row["regular_cents"] <= scope["regular_cents"])
            for dest, src in (
                ("added_hits", "hits"),
                ("added_checks", "selected"),
                ("added_outside", "outside"),
            ):
                check(row[dest] == row[src] - last[src])
            for field in (
                "covered",
                "all_covered",
                "same_hits",
                "margin_cents",
                "regular_cents",
                "mixed",
            ):
                check(row[field] >= last[field])
            if tag == "1":
                check(row["mixed"] == 0 and row["covered"] == row["hits"])
            else:
                check(row["wrong"] <= last["wrong"] and row["clean"] <= last["clean"])
                check(row["quiet"] == last["quiet"])
            history = records["history"][tag]
            check_pair(row, "history", row, history)
            check_pair(row, "gap", first["policies"][policy][tag], row)
            if scope is first:
                check(not any(row["gap_" + k] for k in PAIRED))
            if policy in ("history", "local"):
                check(row["outside"] == 0 and row["covered"] == scope["target_lists"])
                check(
                    row["all_covered"]
                    == sum(v for k, v in full["sizes"].items() if int(k) <= cap)
                )
            if policy in ("price", "history", "local"):
                check(
                    row["history_loss"] == 0
                    and history["margin_cents"] >= row["margin_cents"]
                )
                if tag == "all":
                    check(row["missed"] == 0 and row["same_hits"] == scope["same"])
                    check(row["all_covered"] == scope["target_lists"])
                    check(
                        all(
                            row[k] == scope[k]
                            for k in ("margin_cents", "regular_cents")
                        )
                    )
            if policy == "drop":
                check(row["same_hits"] == 0)
            last = row


def validate(data):
    check(
        set(data) == {"sources", "groups"}
        and data["sources"] == sources()
        and sources()["plan"] == PIN
    )
    browser = n.verify()
    gaps = audit.verify()["groups"]
    repeat = retest.verify()
    archived = json.loads(n.OUT.read_bytes())["groups"]
    check(set(data["groups"]) == set(browser))
    for name, series in data["groups"].items():
        check(set(series) == set(browser[name]))
        for key, window_data in series.items():
            gap = int(key)
            fields = (
                "days",
                "enrolled",
                "missing_end",
                "missing_proof",
                "possible_lists",
            )
            check(set(window_data) == {*fields, *SCOPES})
            counts(window_data, fields)
            check(window_data["days"] == gap * (2 if name == "supplement" else 1))
            original = browser[name][key]
            base = original["denominators"]
            check(window_data["enrolled"] == base["enrolled"])
            previous = gaps[name][key]
            check(window_data["possible_lists"] == previous["totals"]["possible"])
            for k in ("missing_end", "missing_proof"):
                check(window_data[k] == previous["broken"][k])
            first, second = (window_data[k] for k in SCOPES)
            check(first["known"] == base["complete"])
            check(
                all(
                    first[k] == base[k]
                    for k in ("eligible", "lists", "empty", "target_lists")
                )
            )
            check(second["target_lists"] == previous["totals"]["known"])
            check(
                second["excluded"]
                == window_data["missing_end"] + window_data["missing_proof"]
            )
            check(
                second["eligible"] == first["eligible"] + previous["broken"]["eligible"]
            )
            for scope in (first, second):
                validate_scope(scope, first, base["enrolled"], gap)
            legacy = archived[name]["windows"][key]["policies"]
            for policy, entries in legacy.items():
                for old, new in (("1", "1"), ("32", "all")):
                    row = first["policies"][policy][new]
                    check(all(row[k] == v for k, v in entries[old].items()))
            for policy, arm in (("price", "html"), ("history", "past_html")):
                r = first["policies"][policy]["1"]
                published = original["arms"][arm]
                check(
                    (r["hits"], r["outside"], r["messages"], r["quiet"])
                    == (
                        published["hit"],
                        published["outside"],
                        published["posted"],
                        published["quiet"],
                    )
                )
                if name == "supplement" and gap == 7:
                    r = second["policies"][policy]["1"]
                    matched = repeat["arms"][arm]
                    check(
                        (r["hits"], r["outside"], r["quiet"])
                        == (matched["hit"], matched["wrong"], matched["quiet"])
                    )
                    if policy == "history":
                        check(
                            r["gap_list_gain"] == matched["new"]
                            and r["gap_loss"] == matched["changed"]
                        )
    return data


def verify():
    raw = OUT.read_bytes()
    check(sha(raw) == RESULT)
    data = json.loads(raw)
    check(encode(data) == raw)
    return validate(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    doc = verify()
    if args.replay:
        check(encode(replay()) == encode(doc))
    for name, series in doc["groups"].items():
        for record in series.values():
            for scope in SCOPES:
                r = record[scope]
                print(
                    name,
                    record["days"],
                    scope,
                    r["eligible"],
                    [r["policies"]["history"][k]["hits"] for k in CAPS],
                )
