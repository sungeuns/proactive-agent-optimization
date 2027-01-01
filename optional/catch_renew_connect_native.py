"""Verify lab CSV and Merchant snapshots, then score actual Store API observations."""

import csv
import io
import json
from collections import Counter
from datetime import datetime
from hashlib import sha256
from itertools import combinations
from zoneinfo import ZoneInfo

from . import catch_renew_connect_native_live as lab

need = lab.need
OUT = lab.ROOT / "results/catch-renew-connect-native.json"
RAW = OUT.parent / "measured" / OUT.name
SAMPLES = lab.ROOT / "examples/renew-connect"
PIN = "ad1bb052bee127bd2c158d26dd5f930f08699d40eb2d2aea5859c34bd0a9aa69"
SKUS = ["OW-" + v for v in "ABCDEFGHIJ"]
KEYS = ["Date sale price starts", "Date sale price ends"]


def same(a, b):
    need(json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True))


def local_time(raw, zone):
    if not raw:
        return set()
    value = datetime.strptime(raw, "%Y-%m-%d %H:%M:%S").replace(tzinfo=zone)
    choices = set()
    for fold in (0, 1):
        stamp = int(value.replace(tzinfo=zone, fold=fold).timestamp())
        if datetime.fromtimestamp(stamp, zone) == value:
            choices.add(stamp)
    return choices


def csv_rows(snapshot):
    it = csv.DictReader(io.StringIO(snapshot["csv"].removeprefix("\ufeff"), newline=""))
    rows = list(it)
    need(len(set(it.fieldnames)) == len(it.fieldnames))
    same([r["SKU"] for r in rows], SKUS)
    return rows


def exact(row):
    d = row["productAttributes"].get("salePriceEffectiveDate")
    if not d:
        return (None, None)
    need(set(d) == {"startTime", "endTime"})
    values = [datetime.fromisoformat(d[k]) for k in ("startTime", "endTime")]
    need(all(v.tzinfo and not v.microsecond for v in values))
    return tuple(int(v.timestamp()) for v in values)


def pair(csv_row, gla, zone):
    """Verify that both endpoints exist natively before taking offsets from a mapped schedule."""
    attrs = gla["productAttributes"]
    need(gla["offerId"] == "gla_" + csv_row["ID"] and gla["feedLabel"] == "KR")
    need(csv_row["Type"].startswith("simple") and csv_row["Published"] == "1")
    fields = [local_time(csv_row[k], zone) for k in KEYS]
    if not all(fields) or not csv_row["Sale price"]:
        return None
    price = int(csv_row["Sale price"])
    for k, v in [("price", int(csv_row["Regular price"])), ("salePrice", price)]:
        need(attrs[k] == {"currencyCode": "KRW", "amountMicros": str(v * 10**6)})
    starts, ends = exact(gla)
    need(starts in fields[0] and ends in fields[1] and starts < ends)
    need(csv_row["In stock?"] in ("0", "1"))
    stock = csv_row["In stock?"] == "1"
    same(attrs["availability"], "IN_STOCK" if stock else "OUT_OF_STOCK")
    return [price, starts, ends, stock]


def product_or_none(record):
    price, start, stop, stock = record
    if price is not None and start is not None and stop is not None:
        return [price, start, stop, stock]


def snapshots(store, zone, stats):
    sets = store["sets"]
    t = store["start"]
    expected = {k: lab.fixed(k) for k in ["old", "move", "open", "explicit"]}
    expected.update(initial=lab.program(t, False), revised=lab.program(t, True))
    same(sorted(sets), sorted(expected))
    previous = 0
    joined = {}
    for name, rows in expected.items():
        s = sets[name]
        need(previous <= s["saved"] <= s["start"] <= s["end"] < (t - 1) * 1000)
        previous = s["end"]
        parsed = csv_rows(s)
        joined[name] = []
        for i, (src, row, gla, plan) in enumerate(
            zip(s["source"], parsed, s["gla"], rows, strict=True)
        ):
            price, start, stop, stock = plan
            sale = str(price or "")
            current = (
                sale
                if price and (not start or start * 1000 <= s["start"])
                else "120000"
            )
            same(
                src,
                [store["ids"][i], SKUS[i], "120000", sale, start, stop, stock, current],
            )
            same(
                [row[k] for k in ["ID", "Regular price", "Sale price", "In stock?"]],
                [str(src[0]), "120000", sale, str(int(stock))],
            )
            values = []
            for key, stamp in zip(KEYS, (start, stop), strict=True):
                candidates = local_time(row[key], zone)
                if stamp is None:
                    need(row[key] == "")
                else:
                    need(stamp in candidates)
                values.append(candidates)
            attrs = gla["productAttributes"]
            same(
                attrs["price"], {"amountMicros": "120000000000", "currencyCode": "KRW"}
            )
            same(attrs["availability"], "IN_STOCK" if stock else "OUT_OF_STOCK")
            if price is None:
                need("salePrice" not in attrs and "salePriceEffectiveDate" not in attrs)
                stats["cancellations"] += 1
            else:
                same(
                    attrs["salePrice"],
                    {"amountMicros": str(price * 10**6), "currencyCode": "KRW"},
                )
                if None in (start, stop):
                    real_start, real_stop = exact(gla)
                    need(real_start == start if start else real_start == lab.CREATED)
                    need(
                        real_stop == stop
                        if stop
                        else real_stop - start in (86400, 90000)
                    )
                    if not stop:
                        stats[
                            "imputed_end_hours_" + str((real_stop - start) // 3600)
                        ] += 1
                    else:
                        stats["imputed_creation_start"] += 1
                    stats["open"] += 1
                else:
                    stats["complete"] += 1
                    stats["five_seconds"] += int(stop - start == 5)
                    same(exact(gla), (start, stop))
                    stats["mapped_exact"] += 1
                    stats["csv_exact_with_zone"] += int(
                        all(len(v) == 1 for v in values)
                    )
                    stats["ambiguous_with_zone"] += int(any(len(v) > 1 for v in values))
            accepted = pair(row, gla, zone)
            same(accepted, product_or_none(plan))
            joined[name].append(accepted)
            stats["agreed_complete"] += int(accepted is not None)
            stats["price_rows_checked"] += 1
    for group in ["csv", "gla"]:
        stats[group + "_identical_after_one_hour_shift"] += int(
            sets["old"][group] == sets["move"][group]
        )
    # Post-hoc stale input stress. This is deliberately NOT an acceptable join.
    for i, row in enumerate(csv_rows(sets["move"])):
        try:
            wrong = pair(row, sets["old"]["gla"][i], zone)
        except ValueError:
            stats["stale_pair_blocked"] += 1
        else:
            need(wrong[1] + 3600 == joined["move"][i][1])
            stats["stale_pair_undetectable"] += 1
    for i in (0, 1):
        stats["same_mapped_despite_missing_endpoint"] += int(
            sets["open"]["gla"][i] == sets["explicit"]["gla"][i]
        )
        need(csv_rows(sets["open"])[i] != csv_rows(sets["explicit"])[i])
    return joined


def api_comparison(item, plan, stamp, stats):
    # Separately measure the visible price, including the final clock second.
    price, start, stop, stock = plan
    active = price is not None and start <= stamp <= stop
    shown = str(price) if active else "120000"
    stats["aligned_inclusive_price_rows"] += int(
        item[3:] == [shown, "120000", shown, active, stock, True]
    )


def observations(store, stats):
    t = store["start"]
    planned = lab.program(t, True)
    traces = {}
    for sec, visit in zip(range(-1, 10), store["visits"], strict=True):
        begin = (t + sec) * 1000
        need(begin <= visit["start"] <= visit["end"] < begin + 1000)
        actions = visit["actions"]
        same(
            [pid for pid, _ in actions],
            [store["ids"][i] for i in lab.FIRES.get(sec, [])],
        )
        need(all(visit["start"] <= stamp <= visit["end"] for _, stamp in actions))
        stats["guest_requests"] += 1
        for i, (item, plan) in enumerate(zip(visit["entries"], planned, strict=True)):
            price, start, stop, stock = plan
            same(item[:3], [store["ids"][i], SKUS[i], "KRW"])
            api_comparison(item, plan, t + sec, stats)
            same(item[4], "120000")
            same(item[7], stock)
            need(
                isinstance(item[6], bool)
                and isinstance(item[8], bool)
                and item[3].isdigit()
                and item[5].isdigit()
            )
            if price is not None and stock and price <= 100000:
                if start == t + sec:
                    stats["at_start"] += 1
                    stats["eligible_at_start"] += int(public(item))
                    if i in (1, 2, 3):
                        stats["eligible_before_or_without_action"] += int(public(item))
                if stop == t + sec:
                    stats["eligible_at_excluded_boundary"] += int(public(item))
            stats["store_items"] += 1
        traces[sec] = visit
    return traces


def public(item):
    return item[6] and item[7] and item[8] and 0 < int(item[3]) <= 100000


def eligible(product):
    return product is not None and product[0] <= 100000 and product[-1]


def score(
    t,
    traces,
    truth,
    *,
    schedule=None,
    retries=(0,),
    times=None,
    events=False,
    blind=False,
):
    """Replays use only the chosen snapshot for scheduling. Truth is used for scoring."""
    checks = Counter()
    offered = set()
    for sec, visit in traces.items():
        if times is not None:
            indexes = range(len(SKUS)) if sec in times else []
        elif events:
            indexes = [
                i
                for i, item in enumerate(visit["entries"])
                if item[0] in {p[0] for p in visit["actions"]}
            ]
        else:
            indexes = [
                i
                for i, p in enumerate(schedule)
                if eligible(p) and sec + t - p[1] in retries and sec + t < p[2]
            ]
        pending = [i for i in indexes if i not in offered]
        if not pending:
            continue
        checks["wake_ticks"] += 1
        if not blind:
            checks["list_reads"] += 1
        for i in pending:
            item = visit["entries"][i]
            if not blind:
                checks["item_checks"] += 1
                if not public(item):
                    continue
            offered.add(i)
            p = truth[i]
            valid = (
                eligible(p)
                and public(item)
                and p[0] == int(item[3])
                and 1000 * p[1] <= visit["end"] < 1000 * p[2]
            )
            if not valid:
                checks["invalid"] += 1
            else:
                checks["hits"] += 1
                checks["first_second"] += int(visit["end"] < 1000 * (p[1] + 1))
                if schedule is not None and schedule[i] != p:
                    checks["stale_terms"] += 1
    return {
        key: checks[key]
        for key in [
            "hits",
            "first_second",
            "invalid",
            "stale_terms",
            "wake_ticks",
            "list_reads",
            "item_checks",
        ]
    }


def compare(t, traces, joined):
    truth = [product_or_none(p) for p in lab.program(t, True)]

    def test(**kwargs):
        return score(t, traces, truth, **kwargs)

    results = {"actions": test(events=True)}
    for name in ("initial", "revised"):
        results[name + "_once"] = test(schedule=joined[name])
        results[name + "_retry"] = test(schedule=joined[name], retries=(0, 2, 4))
        results[name + "_blind"] = test(schedule=joined[name], blind=True)
    for cadence in (1, 2, 3, 4, 5, 9):
        for phase in range(cadence):
            results[f"poll_{cadence}_{phase}"] = test(times=range(phase, 9, cadence))
    for a, b in combinations(range(9), 2):
        results[f"pair_{a}_{b}"] = test(times=[a, b])
    return results


def summarize(raw):
    same(raw["sources"], lab.sources())
    same(raw["google"], lab.PIN)
    stats = Counter()
    replay = {}
    leads = {}
    for zone, store in zip(lab.ZONES, raw["stores"], strict=True):
        same(
            store["version"],
            {
                "wordpress": "7.2",
                "woocommerce": "11.4.1",
                "php": "8.5.4",
                "database": "11.8.6",
                "timezone": zone,
                "db_schema": "11.4.1",
            },
        )
        need(len(set(store["ids"])) == len(SKUS) == len(store["ids"]))
        joined = snapshots(store, ZoneInfo(zone), stats)
        leads[zone] = store["start"] * 1000 - store["sets"]["revised"]["end"]
        traces = observations(store, stats)
        for key, result in compare(store["start"], traces, joined).items():
            replay.setdefault(key, Counter()).update(result)
    return {
        "evidence": dict(stats),
        "eligible": sum(eligible(product_or_none(p)) for p in lab.program(0, True))
        * len(lab.ZONES),
        "revised_lead_ms": leads,
        "replay": replay,
    }


SPARSE_RAW = RAW.with_name("catch-renew-connect-native-sparse.json")
SPARSE_PIN = "e95bb00097b8700628493586af98a9987a5863a0312964a0bf234e638e2b8305"


def sparse_results(raw):
    from . import catch_renew_connect_native_sparse as sparse

    same(raw["sources"], sparse.sources())
    counts = Counter()
    first_lags = []
    for zone, store in zip(lab.ZONES, raw["stores"], strict=True):
        same(store["version"]["timezone"], zone)
        t = store["start"]
        snap = store["snapshot"]
        reference = store["reference"]
        same(store["due"], sparse.wake(snap, zone))
        need(
            snap["start"]
            <= snap["end"]
            <= store["saved"]
            <= reference["start"]
            <= reference["end"]
            < t * 1000
        )
        offers = {}
        for key, s, rows in [
            ("before", snap, lab.program(t, True)),
            ("after", reference, sparse.latest(t)),
        ]:
            offers[key] = []
            for i, (src, c, g, expected) in enumerate(
                zip(s["source"], csv_rows(s), s["gla"], rows, strict=True)
            ):
                price, start, stop, stock = expected
                same(
                    src,
                    [
                        store["ids"][i],
                        SKUS[i],
                        "120000",
                        str(price or ""),
                        start,
                        stop,
                        stock,
                        "120000",
                    ],
                )
                got = pair(c, g, ZoneInfo(zone))
                same(got, product_or_none(expected))
                offers[key].append(got)
        truth = offers["after"]
        reference_rows = sparse.latest(t)
        counts["eligible"] += sum(eligible(p) for p in truth)
        seen = set()
        for stamp, visit in zip(store["due"], store["visits"], strict=True):
            same(visit["actions"], [])
            need(stamp * 1000 <= visit["start"] <= visit["end"] < (stamp + 1) * 1000)
            counts["list_reads"] += 1
            first_lags.append(visit["end"] - stamp * 1000)
            for i, (item, prior, p) in enumerate(
                zip(visit["entries"], offers["before"], truth, strict=True)
            ):
                same(item[:3], [store["ids"][i], SKUS[i], "KRW"])
                api_comparison(item, reference_rows[i], stamp, counts)
                counts["item_rows"] += 1
                due = eligible(prior) and prior[1] == stamp
                confirmed = public(item)
                if due:
                    counts["blind_offers"] += 1
                    counts["rejected_on_live_check"] += int(not confirmed)
                if i in seen or not confirmed:
                    continue
                seen.add(i)
                need(eligible(p) and p[1] <= stamp < p[2] and int(item[3]) == p[0])
                counts["valid_public_prices"] += 1
                if due:
                    same(prior, p)
                    counts["confirmed_in_first_second"] += int(stamp == p[1])
                else:
                    need(prior is None)
                    counts["new_without_known_deadline"] += 1
    return {**counts, "list_finish_lags_ms": first_lags}


def combined(samples=SAMPLES):
    payload = RAW.read_bytes()
    need(sha256(payload).hexdigest() == PIN)
    raw = json.loads(payload)
    first = raw["stores"][0]["sets"]["old"]
    need((samples / "native-seoul.csv").read_bytes() == first["csv"].encode())
    same(json.loads((samples / "native-seoul.json").read_bytes()), first["gla"])
    second = SPARSE_RAW.read_bytes()
    need(sha256(second).hexdigest() == SPARSE_PIN)
    return {
        **summarize(raw),
        "sparse": sparse_results(json.loads(second)),
    }


def verify(samples=SAMPLES):
    measured = combined(samples)
    same(json.loads(OUT.read_bytes()), measured)
    return measured


if __name__ == "__main__":
    checked = verify()
    print(
        json.dumps(
            {k: v for k, v in checked.items() if k != "replay"}, ensure_ascii=False
        )
    )
    print(json.dumps(checked["replay"]["revised_once"]))
