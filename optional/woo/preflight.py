"""Compare admin responses against real WooCommerce imports in throwaway stores."""

import argparse
import hashlib
import json
import subprocess
from collections import Counter
from datetime import timedelta, timezone
from html.parser import HTMLParser
from string import ascii_lowercase

from tools.pack_woo import ROOT, ZIP
from tools.woo_dates import HEADER

from .dates import REPORT as BASELINE
from .dates import ZONES, shift, utc
from .patch import check_update, projection

REPORT = BASELINE.with_name("woo-preflight.json")
TITLE = ",".join(HEADER)
FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def additional():
    # Reference instants are fixed independently of WooCommerce and the UTC tool.
    # Each store sees five dates x 17 encodings, with intentionally mixed endpoints.
    seeds = [
        "2032-02-29T23:45:00Z",
        "2030-03-10T06:45:00Z",
        "2030-11-03T05:45:00Z",
        "2030-03-31T00:45:00Z",
        "2030-10-27T00:45:00Z",
    ]
    styles = [
        (0, 0),
        (345, 0),
        (0, 345),
        (345, 345),
        (-210, -210),
        (765, 765),
        (0, -210),
        (-210, 0),
        (540, 540),
        (840, -720),
        (0, 765),
        (765, 0),
        (345, -210),
        (-210, 345),
        (330, 330),
        (-240, -300),
        (60, 120),
    ]

    def offset(at, minutes):
        return at.astimezone(timezone(timedelta(minutes=minutes))).isoformat()

    fixtures = {}
    for i, start in enumerate(seeds):
        a = utc(start)
        b = a + timedelta(hours=4, seconds=1)
        for j, (left, right) in enumerate(styles):
            name = "edge_" + ascii_lowercase[i] + ascii_lowercase[j]
            fixtures[name] = [
                offset(a, left),
                offset(b, right),
                start,
                b.strftime(FORMAT),
            ]
    return fixtures


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


class Table(HTMLParser):
    """Read the rendered SKU, displayed timestamps and signed shifts, including order."""

    def __init__(self):
        super().__init__()
        self.rows = {}
        self.cells = None

    def handle_starttag(self, tag, attrs):
        meta = dict(attrs)
        if tag == "tr" and "data-state" in meta:
            self.cells = []
            self.fields = (meta["data-state"], meta["data-flags"].split())
        if self.cells is not None and tag in ("td", "th"):
            self.cells.append("")

    def handle_data(self, data):
        if self.cells:
            self.cells[-1] += data.strip()

    def handle_endtag(self, tag):
        if tag == "tr" and self.cells:
            sku, state, first, last, warnings = self.cells
            require(sku not in self.rows and state and warnings, "Malformed results")
            self.rows[sku] = (*self.fields, first, last)
            self.cells = None


def rendered(reply, names):
    require(
        reply["menu"] and not reply["denied"] and reply["lookups"] == len(names),
        "Menu, capability or lookup count failed",
    )
    data = Table()
    data.feed(reply["html"])
    require(list(data.rows) == names, "Unexpected order or omissions")
    return data.rows


def boundary(expected, saved, ko=False):
    if saved is None:
        return expected + ("저장값 없음" if ko else "Missing")
    delta = shift(saved, expected)
    if not delta:
        return expected + saved
    remaining = abs(delta)
    units = []
    for scale, label in zip(
        (86400, 3600, 60, 1),
        ("일", "시간", "분", "초") if ko else ("d", "h", "min", "s"),
        strict=True,
    ):
        count, remaining = divmod(remaining, scale)
        if count:
            units.append(f"{count}{label}")
    sense = ("빠름", "늦음") if ko else ("earlier", "later")
    units.append(sense[int(delta > 0)])
    suffix = "초" if ko else " s"
    return expected + saved + " ".join(units) + f" ({delta:+d}{suffix})"


def planned(cases):
    return {
        "OW-DATE-" + name.upper(): [case["expected_from"], case["expected_to"]]
        for name, case in cases.items()
    }


def schedule_rows(zone, cases):
    csv = projection(zone, cases)
    require(
        csv.splitlines()
        == [TITLE] + [",".join([key, *pair]) for key, pair in planned(cases).items()],
        "UTC projection differs from independent oracle",
    )
    return csv


def classify(delta):
    first, last = delta
    if not first and not last:
        return "equal"
    if not first:
        return "end_only"
    if not last:
        return "start_only"
    return "same_shift" if first == last else "both_distinct"


def compare(rows, cases, repaired=False):
    deltas = {}
    for (name, row), (sku, expected) in zip(
        cases.items(), planned(cases).items(), strict=True
    ):
        state, flags, start, end = rows[sku]
        saved = expected if repaired else [row["stored_from"], row["stored_to"]]
        require(
            [start, end]
            == [boundary(a, b) for a, b in zip(expected, saved, strict=True)],
            f"Displayed date or shift disagrees for {name}: {start} {end} {saved}",
        )
        require(
            state == ("match" if saved == expected else "different"),
            "Schedule classification",
        )
        warning = ["unpublished"] + (["stock"] if name == "offset_minutes" else [])
        if max(expected[0], saved[0]) > min(expected[1], saved[1]):
            warning.append("disjoint")
        require(flags == warning, f"Unexpected draft flags {name} {flags}")
        deltas[name] = [shift(b, a) for a, b in zip(expected, saved, strict=True)]
    return deltas


def batch(request, zone, cases):
    plan = schedule_rows(zone, cases)
    names = list(planned(cases))

    def snapshot():
        return request("preflight", op="snapshot", skus=names)

    def check(repaired):
        before = snapshot()
        reply = request("preflight", op="render", csv=plan, actor="manager")
        rows = rendered(reply, names)
        urgent = [sku for sku in names if "disjoint" in rows[sku][1]]
        require(
            ("The planned and saved windows never overlap." in reply["html"])
            == bool(urgent),
            "Urgent banner presence disagrees with results",
        )
        if urgent:
            require(
                "<div>" + ", ".join(urgent) + "</div>" in reply["html"],
                "Urgent SKU list",
            )
        require(before == snapshot(), "Read changed stored terms")
        return compare(rows, cases, repaired)

    raw = check(False)
    keys = list(cases)
    for pos in range(0, len(keys), 50):
        portion = {k: cases[k] for k in keys[pos : pos + 50]}
        update = request("patch", csv=schedule_rows(zone, portion))
        check_update(update, set(planned(portion)))
        for key, old in update["before"].items():
            require(
                old["terms"] == update["after"][key]["terms"],
                "Terms changed during external correction",
            )
    fixed = check(True)
    require(all(pair == [0, 0] for pair in fixed.values()), "Residual date problem")
    return {
        "before_shift_seconds": raw,
        "matched_after_external_import": len(fixed),
        "catalog_snapshots_equal": 2,
    }


def controls(request):
    times = request("preflight", op="seed")
    names = [
        "OW-" + label
        for label in (
            "GOOD",
            "FREE",
            "DRIFT",
            "NOSALE",
            "OPEN",
            "BACKORDER",
            "DUP",
            "VARIABLE",
            "MISSING",
        )
    ] + ["ow-date-date_only"]
    a, b = times["start"], times["end"]
    line = f",{a},{b}"
    csv = "\n".join([TITLE] + [sku + line for sku in names]) + "\n"
    result = request("preflight", op="render", actor="manager", csv=csv)
    rows = rendered(result, names)
    expected = [
        ("match", []),
        ("match", []),
        ("match", ["current"]),
        ("match", ["sale"]),
        ("different", []),
        ("match", ["backorders"]),
        *[("unavailable", [])] * 4,
    ]
    require(
        [v[:2] for v in rows.values()] == expected,
        f"Wrong public control results {rows}",
    )
    for sku, (state, _, first, last) in rows.items():
        if state == "unavailable":
            require(
                first == a + "—" and last == b + "—", "Data leaked in unavailable row"
            )
        else:
            require(
                first == boundary(a, a)
                and last == boundary(b, None if sku == "OW-OPEN" else b),
                "Control times inconsistent",
            )
    single = TITLE + "\nOW-GOOD" + line
    blocked = request(
        "preflight", op="render", actor="manager", csv=single, denied_sku="OW-GOOD"
    )
    require(
        rendered(blocked, ["OW-GOOD"])["OW-GOOD"] == rows["OW-MISSING"],
        "Permission disclosure",
    )
    for actor in ("subscriber", "manager"):
        denied = request(
            "preflight",
            op="render",
            csv=single,
            actor=actor,
            nonce=actor == "subscriber",
        )
        require(
            denied["denied"]
            and denied["menu"] == (actor == "manager")
            and not denied["lookups"]
            and "OW-GOOD" not in denied["html"]
            and "ow-results" not in denied["html"],
            "Role or nonce control failed",
        )
    get = request("preflight", op="render", actor="manager")
    require(
        get["menu"]
        and not get["denied"]
        and not get["lookups"]
        and "ow-results" not in get["html"]
        and "OW-GOOD" not in get["html"],
        "GET retained input",
    )
    return {
        "control_states": {
            sku: [state, flags] for sku, (state, flags, *_) in rows.items()
        },
        "denied_role": True,
        "denied_nonce": True,
        "denied_product": True,
        "fresh_get": True,
    }, get["html"]


def invalid_cases():
    start = "2030-02-28T01:00:00Z"
    end = "2030-02-28T03:00:00Z"
    row = f"OW-GOOD,{start},{end}"
    plan = TITLE + "\n" + row
    return {
        "header": plan.replace("SKU", "sku"),
        "empty": TITLE,
        "repeated": plan + "\n" + row.lower().replace("t0", "T0").replace("z", "Z"),
        "calendar": plan.replace("02-28", "02-29"),
        "reversed": plan.replace("T03", "T00"),
        "missing": plan.replace(end, ""),
        "missing_start": plan.replace(start, ""),
        "extra": plan + ",other",
        "markup": plan + "\n<img-UNTRUSTED>," + start + "," + end,
        "utc": plan.replace("Z", "+00:00"),
        "blank_line": plan + "\n\n",
        "oversize": plan + "x" * 16384,
        "row_limit": TITLE
        + "\n"
        + "\n".join(row.replace("GOOD", str(i)) for i in range(101)),
        "array": [plan],
    }


def validation(request):
    for name, csv in invalid_cases().items():
        outcome = request("preflight", op="render", csv=csv)
        html = outcome["html"]
        require(
            not outcome["denied"]
            and not outcome["lookups"]
            and 'role="alert"' in html
            and "ow-results" not in html
            and "UNTRUSTED" not in html
            and "OW-GOOD" not in html,
            "Invalid batch produced results for " + name,
        )
        if name == "markup":
            invalid = html
    return invalid


def fragments(request, zone, cases):
    sample = {
        name: cases[name]
        for name in ("local_seconds", "offset_minutes", "half_seconds")
    }
    csv = schedule_rows(zone, sample)
    html = {}
    for language in ("ko", "en"):
        reply = request(
            "preflight",
            op="render",
            csv="\ufeff" + csv.replace("\n", "\r\n"),
            actor="manager",
            ko=language == "ko",
        )
        rows = rendered(reply, list(planned(sample)))
        if language == "ko":
            require(
                "먼저 확인할 상품 1개" in reply["html"]
                and "<div>OW-DATE-OFFSET_MINUTES</div>" in reply["html"],
                "Korean urgent banner",
            )
        require(rows["OW-DATE-HALF_SECONDS"][0] == "different", "Missing preview shift")
        for name, case in sample.items():
            values = rows["OW-DATE-" + name.upper()]
            require(
                list(values[2:])
                == [
                    boundary(
                        case["expected_" + k], case["stored_" + k], language == "ko"
                    )
                    for k in ("from", "to")
                ],
                "Localized duration mismatch",
            )
        html[language] = reply["html"]
    return html


def summary(stores):
    require(set(stores) == set(ZONES), "Missing store")
    counts = Counter()
    for store_result in stores.values():
        raw = store_result["before_shift_seconds"]
        require(len(raw) == 100, "Expected full batch")
        counts.update(classify(pair) for pair in raw.values())
    return {
        "rows": sum(counts.values()),
        "before": dict(counts),
        "correctly_flagged": sum(counts.values()) - counts["equal"],
        "dates_correctly_matched": counts["equal"],
        "matched_after_external_import": sum(
            item["matched_after_external_import"] for item in stores.values()
        ),
        "second_panel_rows": sum(
            len(item["control_states"]) for item in stores.values()
        ),
        "invalid_batches_declined_before_lookups": sum(
            len(item["invalid_inputs"]) for item in stores.values()
        ),
    }


def run(browser=False):
    from .runtime import store

    stores = {}
    for zone in ZONES:
        with store(zone, preflight=True) as request:
            require(
                request("preflight", op="activate") == {"activated": True},
                "Activation failed",
            )
            all_rows = request("dates", extra=additional())["cases"]
            cases = {key: row for key, row in all_rows.items() if key != "no_end"}
            request("patch", prepare_inventory=True)
            if browser and zone == ZONES[0]:
                display = fragments(request, zone, cases)
            panel = batch(request, zone, cases)
            extra, get = controls(request)
            invalid = validation(request)
            if browser and zone == ZONES[0]:
                subprocess.run(
                    ["node", ROOT / "tests/preflight-browser.cjs"],
                    input=json.dumps(dict(display, get=get, invalid=invalid)).encode(),
                    check=True,
                    timeout=60,
                    stdout=subprocess.DEVNULL,
                )
            stores[zone] = dict(panel, **extra, invalid_inputs=sorted(invalid_cases()))
    return {
        "wordpress": "7.2",
        "woocommerce": "11.4.1",
        "plugin_sha256": hashlib.sha256(ZIP.read_bytes()).hexdigest(),
        "stores": stores,
        "summary": summary(stores),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--save", action="store_true")
    mode.add_argument("--check", action="store_true")
    parser.add_argument("--browser", action="store_true")
    args = parser.parse_args()
    data = run(args.browser)
    output = json.dumps(data, sort_keys=True, indent=2) + "\n"
    if args.save:
        REPORT.write_text(output, encoding="utf-8")
    elif args.check:
        if REPORT.read_text(encoding="utf-8") != output:
            raise SystemExit("WooCommerce admin results differ")
    else:
        print(output, end="")
