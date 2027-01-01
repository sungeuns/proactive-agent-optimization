"""Measure full promotion membership and explicit quantity evidence for minima two and three."""

import argparse
import json
import re
from collections import Counter, defaultdict
from math import comb
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require, unique

from . import lantern_tide_units as u

h = u.h
OUT = u.OUT.with_name("lantern-duet-history.json")
PLAN = h.PLAN.with_name("lantern-duet-history-plan.ko.md")
PIN = "724575bcf49926328a65cac704a4163181e4daa741da4ef868d114dca3c2e4df"
QTY = {
    "minqty",
    "maxqty",
    "minnoofitemoffered",
    "minnoofitemofered",
    "bisweighted",
    "isweightedpromo",
}
LIMITS = {
    "additionalrestrictions",
    "additionaliscoupon",
    "allowmultiplediscounts",
    "clubid",
    "clubs",
    "isgiftitem",
    "minpurchaseamount",
    "redemptionlimit",
    "promotiondays",
    "discounttype",
    "rewardtype",
}
KEYWORDS = re.compile(
    r"mix|combin|combo|bundle|sameitem|sameproduct|samesku|different|distinct|multipleof|multiplesof|repeat|increment|stepqty|assort|multipack"
)
TEXT = {
    "mix": re.compile(
        r"לערבב|ערבוב|לשלב|שילוב|קומבינצי|מוצרים שונים|mix[ -]?(?:and|&)?[ -]?match|combin(?:e|ation)|different products",
        re.IGNORECASE,
    ),
    "same": re.compile(
        r"מאותו (?:מוצר|סוג|פריט)|מוצר זהה|אותו פריט|same (?:item|sku|product)|identical items",
        re.IGNORECASE,
    ),
    "repeat": re.compile(
        r"מכפלות|כפולות|כל צמד|כל זוג|multiples? of|repeat(?:ed)? discount|every (?:two|three|pair)",
        re.IGNORECASE,
    ),
    "selection": re.compile(
        r"מגוון|מבחר|ו/או|לבחירה|assortment|choose from|and/or", re.IGNORECASE
    ),
}
SIGNALS = (
    "direct_key",
    "description",
    "mix",
    "same",
    "repeat",
    "selection",
    "stacking",
    "positive_upper",
    "positive_aux",
    "aux_gt_qty",
    "aux_gt_full",
    "positive_spend",
    "positive_limit",
)
NEXT = (
    "event",
    "list_change",
    "count_change",
    "linked",
    "quantity",
    "restriction",
    "both",
    "strict",
    "left_catalog",
    "joined_catalog",
)


def sources():
    return {
        p.name: h.r.w.digest(p)
        for p in (PLAN, u.OUT, h.OUT, Path(h.__file__), Path(u.__file__))
    }


def focus(row):
    loc = u.scope(row)
    if loc in ("item", "offer"):
        value = row[1 if loc == "item" else 2]
        if value in ("2", "3"):
            return loc + "_" + value
    return None


def names(value):
    if isinstance(value, dict):
        for name, v in value.items():
            require(re.fullmatch("[a-z_]{1,64}", name))
            yield name
            yield from names(v)
    elif isinstance(value, list):
        for v in value:
            yield from names(v)


def parts(body):
    raw = body[2]
    general = raw.copy()
    separate = "groups" if "groups" in raw else "promotionitems"
    root = json.loads(general.pop(separate), object_pairs_hook=unique)
    for field in ("additionalrestrictions", "clubs"):
        v = general.get(field, "")
        if v.startswith(("{", "[")):
            general[field] = json.loads(v, object_pairs_hook=unique)
    group = root.get("group", root)
    items = group.get("promotionitems", group)
    key = "promotionitem" if "promotionitem" in items else "item"
    clauses = items.pop(key)
    by_code = defaultdict(list)
    for item in clauses if isinstance(clauses, list) else [clauses]:
        by_code[item["itemcode"]].append(item)
    wrappers = [
        general,
        root,
        group if group is not root else {},
        items if items is not group else {},
    ]
    return (
        wrappers,
        by_code,
        {separate, key, *names(wrappers), *names(list(by_code.values()))},
    )


def project(components, code):
    wrapper, by_code, _ = components

    def fields(wanted):
        return [
            {k: v for k, v in x.items() if k in wanted}
            for x in (*wrapper, *by_code[code])
        ]

    return fields(QTY), fields(LIMITS)


def positive(value):
    val = h.source.numeric(value)
    return val is not None and val > 0


def signals(body, full, minimum):
    layers, entries, keys = parts(body)
    raw = body[2]
    labels = [raw.get(k) for k in ("promotiondescription", "remarks")]
    text = " ".join(t for t in labels if t not in (*h.source.MISSING, None))
    aux = h.source.numeric(raw.get("minnoofitemoffered", raw.get("minnoofitemofered")))
    all_fields = layers + [item for values in entries.values() for item in values]
    indicators = {
        "direct_key": any(KEYWORDS.search(k) for k in keys),
        "description": bool(text.strip()),
        **{field: bool(pat.search(text)) for field, pat in TEXT.items()},
        "stacking": h.source.numeric(raw.get("allowmultiplediscounts")) == 1,
        "positive_upper": any(positive(x.get("maxqty")) for x in all_fields),
        "positive_aux": aux is not None and aux > 0,
        "aux_gt_qty": aux is not None and aux > minimum,
        "aux_gt_full": aux is not None and aux > full,
        "positive_spend": any(positive(x.get("minpurchaseamount")) for x in all_fields),
        "positive_limit": positive(raw.get("redemptionlimit")),
    }
    return [k for k in SIGNALS if indicators[k]], keys


class Follow:
    """Forward every step to the original tracker and inspect only the first transition."""

    def __init__(self, group, old, now, body, units, keys):
        self.track, self.branch, self.row = group, group.branch, group.row
        self.members = now.members[group.pid]
        self.terms = parts(body)
        require(self.members == self.terms[1].keys() and group.codes <= self.members)
        self.detail = {
            "units": units,
            "full": len(self.members),
            "fresh": len(self.members - old.members.get(group.pid, set())),
            "next": [],
        }
        fields, seen = signals(body, len(self.members), int(focus(units)[-1]))
        self.detail["signals"] = fields
        keys.update(seen)

    def step(self, now, bodies):
        group = self.track
        group.step(now, bodies)
        if len(group.row[-1]) != 1:
            return
        current = now.members.get(group.pid, set())
        linked = group.codes & current
        q = r = both = 0
        if linked:
            after = parts(bodies[group.pid])
            for code in linked:
                old_q, old_r = project(self.terms, code)
                new_q, new_r = project(after, code)
                q += old_q == new_q
                r += old_r == new_r
                both += old_q == new_q and old_r == new_r
        step = group.row[-1][0]
        require(step[0] == len(linked))
        self.detail["next"] = [
            int(bool(current)),
            int(bool(current) and current != self.members),
            int(bool(current) and len(current) != len(self.members)),
            len(linked),
            q,
            r,
            both,
            step[2],
            len(self.members - current) if current else 0,
            len(current - self.members),
        ]


def ordered(block):
    return sorted(block, key=lambda v: json.dumps(v, sort_keys=True))


def replay(seller, files, units, older):
    days = defaultdict(list)
    full = defaultdict(list)
    keys = set()
    original = h.start_tracks

    def capture(branch, old, now, bodies):
        for group in original(branch, old, now, bodies):
            body = bodies[group.pid]
            row = u.unit_row(group, body[2])
            full[str(now.day)].append(row)
            if focus(row):
                rec = Follow(group, old, now, body, row, keys)
                days[str(now.day)].append(rec.detail)
                yield rec
            else:
                yield group

    with patch.object(h, "start_tracks", capture):
        require(h.replay(seller, files) == older)
    require({d: sorted(items) for d, items in full.items()} == units)
    return {
        "schema": sorted(keys),
        "days": {d: ordered(items) for d, items in days.items()},
    }


def gather():
    previous, older = u.load(), h.load()
    data = h.r.w.h.verify(
        json.loads(h.r.w.h.OUT.read_bytes(), object_pairs_hook=unique)
    )
    sellers = {
        s: replay(
            s, data["sellers"][s]["files"], previous["sellers"][s], older["sellers"][s]
        )
        for s in h.r.w.h.SELLERS
    }
    return {
        "license": previous["license"],
        "sources": sources(),
        "next": list(NEXT),
        "sellers": sellers,
        "summary": summaries(sellers),
    }


def stats(rows):
    total = Counter()
    fields = Counter()
    sizes = sorted(r["full"] for r in rows)
    for row in rows:
        n, full, fresh = row["units"][0], row["full"], row["fresh"]
        total.update(
            groups=1,
            candidates=n,
            full=full,
            fresh=fresh,
            old=full - fresh,
            overlap=fresh - n,
            larger=int(full > n),
            old_included=int(full > fresh),
            overlap_included=int(fresh > n),
            pairs=comb(full, 2),
            candidate_pairs=comb(n, 2),
            pairs_across_sets=n * (full - n),
            full_below_min=int(full < int(focus(row["units"])[-1])),
        )
        fields.update(row["signals"])
        if row["next"]:
            event, changed, resized, linked, q, r, both, strict, lost, added = row[
                "next"
            ]
            other_lost = lost - (n - linked) if event else 0
            total.update(
                observed=1,
                observed_items=n,
                event=event,
                changed=changed,
                resized=resized,
                replaced=changed - resized,
                linked=linked,
                quantity=q,
                restriction=r,
                both=both,
                strict=strict,
                linked_all=int(linked == n),
                both_all=int(both == n),
                any_marker_change=int(linked > both),
                changed_but_all=int(changed and both == n),
                changed_with_loss=int(lost > 0 and both == n),
                changed_with_gain=int(added > 0 and both == n),
                stable_pairs_at_risk=both * other_lost,
                stable_pairs=both * (full - n),
                same_list_changed_marker=int(event and not changed and both < linked),
            )
    return {
        "counts": dict(total),
        "signals": {k: fields[k] for k in SIGNALS},
        "size": {
            str(p): sizes[(len(sizes) * p - 1) // 100] if sizes else None
            for p in (50, 90, 100)
        },
        "histogram": {str(i): count for i, count in Counter(sizes).items()},
    }


def summaries(sellers):
    readers = {
        s: [row for rows in doc["days"].values() for row in rows]
        for s, doc in sellers.items()
    }
    readers["combined"] = [r for rows in readers.values() for r in rows]
    return {
        s: {
            "all": stats(rows),
            **{
                kind: stats([r for r in rows if focus(r["units"]) == kind])
                for kind in ("item_2", "item_3", "offer_2", "offer_3")
            },
        }
        for s, rows in readers.items()
    }


def verify_row(row):
    require(row.keys() == {"full", "fresh", "units", "signals", "next"})
    n = row["units"][0]
    u.verify_row(row["units"])
    require(focus(row["units"]) is not None)
    full, fresh = row["full"], row["fresh"]
    require(type(full) is int and type(fresh) is int and n <= fresh <= full <= 100)
    fields = row["signals"]
    require(fields == [k for k in SIGNALS if k in fields])
    require("aux_gt_full" not in fields or "positive_aux" in fields)
    require("aux_gt_qty" not in fields or "positive_aux" in fields)
    require("description" in fields or not TEXT.keys() & set(fields))
    require(type(row["next"]) is list)
    if row["next"]:
        event, changed, resized, linked, q, r, both, strict, lost, added = row["next"]
        require(all(type(v) is int and v >= 0 for v in row["next"]))
        require(1 >= event >= changed >= resized)
        require(
            bool(lost or added) == bool(changed) and (lost != added) == bool(resized)
        )
        require(n * event - linked <= lost <= (full - n) * event + n * event - linked)
        require(full - lost + added > 0)
        require(linked <= n * event and (not event or changed or linked == n))
        require(max(0, q + r - linked) <= both <= min(q, r) and max(q, r) <= linked)
        require(strict <= both)
    return row["units"]


def check(data):
    prior = u.load()
    require(data["sources"] == sources() and data["license"] == prior["license"])
    require(data["next"] == list(NEXT))
    sellers = data["sellers"]
    require(sellers.keys() == prior["sellers"].keys())
    for seller, doc in sellers.items():
        require(doc["schema"] == sorted(set(doc["schema"])))
        require(all(re.fullmatch("[a-z_]{1,64}", k) for k in doc["schema"]))
        expected = {
            date: [row for row in rows if focus(row)]
            for date, rows in prior["sellers"][seller].items()
            if any(map(focus, rows))
        }
        days = doc["days"]
        require(days.keys() == expected.keys())
        for stamp, rows in days.items():
            require(rows == ordered(rows))
            require(sorted(map(verify_row, rows)) == expected[stamp])
    require(data["summary"] == summaries(sellers))
    return data


def load():
    require(h.r.w.digest(OUT) == PIN)
    return check(json.loads(OUT.read_bytes(), object_pairs_hook=unique))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    data = load()
    if args.replay:
        require(check(gather()) == data)
    for name, block in data["summary"]["combined"].items():
        counts = block["counts"]
        print(
            name,
            counts["groups"],
            "groups",
            counts["full"],
            "listed",
            counts["candidates"],
            "candidates",
            counts["both"],
            "/",
            counts["linked"],
            "surviving links with unchanged markers",
        )


if __name__ == "__main__":
    main()
