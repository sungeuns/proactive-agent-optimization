"""Build one offline Shopify CSV comparison page without changing the examples."""

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
EXAMPLES = ROOT / "examples/twin"
PAGE = ROOT / "docs/twin.ko.html"
QUEUE = ROOT / "results/twin-queue.json"
DISPLAY = ROOT / "results/windowcap-display.json"
MONTHS = ("2025-07", "2026-08", "2026-11")
POLICIES = ("round", "yesterday", "registration", "fresh", "unseen", "late")


def display_parts(data):
    """Only pool formats with matching display outcomes and cart counts."""
    if type(data["orders"]) is not int or data["orders"] != 24:
        raise ValueError("Recheck the WindowCap approval orders")
    labels = {
        "exact": "마감 정확",
        "equal": "모두 같은 마감",
        "swapped": "마감 오류",
        "cart": "배송비 초과·품절",
    }
    rows = []
    for scene, label in labels.items():
        record = data["scenes"][scene]
        if record["minimumGap"] < 500 or record["minimumSlack"] <= 0:
            raise ValueError("Recheck the WindowCap screen timing")
        stats = record["stats"]
        cells = []
        for modes in (("html", "json"), ("html_end", "json_end", "csv_end")):
            exemplar = stats[modes[0]]
            for mode in modes:
                arm = stats[mode]
                # Transport sizes differ across formats, even for identical displays.
                for key in ("eligible", "received", "carts", "rejected"):
                    if (
                        type(arm[key]) is not int
                        or not 0 <= arm[key] <= 96
                        or arm[key] != exemplar[key]
                    ):
                        raise ValueError("WindowCap formats differ")
                counts = arm["bySku"]
                if not (
                    arm["eligible"] == (48 if scene == "cart" else 96)
                    and arm["received"] <= arm["eligible"]
                    and arm["received"] + arm["rejected"] == arm["carts"]
                    and len(counts) == 4
                    and all(type(n) is int and 0 <= n <= 24 for n in counts)
                    and counts == exemplar["bySku"]
                    and sum(counts) == arm["received"]
                ):
                    raise ValueError("Inconsistent WindowCap results")
            cells.append(f"<td>{exemplar['received']}/{exemplar['eligible']}</td>")
        rows.append(f'<tr><th scope="row">{label}</th>{"".join(cells)}</tr>')
    exact = data["scenes"]["exact"]["stats"]
    return {
        "@TWIN_DISPLAY_ROWS@": "\n".join(rows),
        "@TWIN_DISPLAY_CARTS@": f"{exact['html']['carts']}회에서 {exact['html_end']['carts']}회",
    }


def budget(results):
    """Return only aggregate counts for the six fixed alternatives."""

    def integer(n):
        if type(n) is not int or n < 0:
            raise ValueError("Invalid Twin replay count")
        return n

    months = [results[month] for month in MONTHS]
    closed = sum(integer(m["closed"]) for m in months)
    one = sum(integer(m["one"]) for m in months)
    if (closed, one) != (3003, 1015):
        raise ValueError("Recheck the Twin replay denominators")
    runs = {}
    for limit in ("100", "1000", "10000"):
        runs[limit] = {}
        for policy in POLICIES:
            for suffix in ("", "_retry"):
                key = policy + suffix
                row = dict.fromkeys(("checks", "same", "within", "one"), 0)
                for month in months:
                    data = month["runs"][limit][key]
                    for field in row:
                        row[field] += integer(data[field])
                    if not (
                        data["one"] <= min(data["same"], month["one"])
                        and data["same"] <= data["within"] <= month["closed"]
                        and data["within"] <= data["checks"] <= 14 * int(limit)
                    ):
                        raise ValueError("Inconsistent Twin replay totals")
                runs[limit][key] = row
    return {"closed": closed, "one": one, "runs": runs}


def render():
    samples = {
        key: (EXAMPLES / f"{key}.csv").read_bytes().decode("utf-8")
        for key in ("before", "after", "merchant")
    }
    samples["postage"] = (EXAMPLES / "postage.tsv").read_bytes().decode("utf-8")
    parts = {
        **display_parts(json.loads(DISPLAY.read_text(encoding="utf-8"))),
        "@TWIN_LAUNCH@": (TOOLS / "launch.js").read_text(encoding="utf-8"),
        "@TWIN_CORE@": (TOOLS / "twin.js").read_text(encoding="utf-8"),
        "@TWIN_PATIENCE@": (TOOLS / "patience.js").read_text(encoding="utf-8"),
        "@TWIN_PRICEWINDOW@": (TOOLS / "pricewindow.js").read_text(encoding="utf-8"),
        "@TWIN_WINDOWS@": (TOOLS / "windowcap.js").read_text(encoding="utf-8"),
        "@TWIN_POSTAGE@": (TOOLS / "postage.js").read_text(encoding="utf-8"),
        "@TWIN_VOUCHER@": (TOOLS / "voucher.js").read_text(encoding="utf-8"),
        "@TWIN_RELAYTIME@": (TOOLS / "relaytime.js").read_text(encoding="utf-8"),
        "@TWIN_SPLITFARE@": (TOOLS / "splitfare.js").read_text(encoding="utf-8"),
        "@TWIN_CLEARWIN@": (TOOLS / "clearwin.js").read_text(encoding="utf-8"),
        "@TWIN_UI@": (TOOLS / "twin_ui.js").read_text(encoding="utf-8"),
        "@TWIN_CSS@": (TOOLS / "twin.css").read_text(encoding="utf-8"),
        "@TWIN_BUDGET@": json.dumps(
            budget(json.loads(QUEUE.read_text(encoding="utf-8"))["results"]),
            separators=(",", ":"),
        ),
        "@TWIN_EXAMPLES@": json.dumps(samples, separators=(",", ":")).replace(
            "<", "\\u003c"
        ),
    }
    page = (TOOLS / "twin.html").read_text(encoding="utf-8")
    for key, value in parts.items():
        if (
            page.count(key) != 1
            or not value.strip()
            or any(
                token in value.lower() for token in ("</script", "</style", "@twin_")
            )
        ):
            raise ValueError(f"Check Twin template slot {key}")
        page = page.replace(key, value)
    return page


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    html = render().encode("utf-8")
    if cli.parse_args().check:
        if not PAGE.is_file() or PAGE.read_bytes() != html:
            cli.exit(1, "Rebuild with python3 -B -m tools.twin_page\n")
    else:
        if PAGE.resolve() != PAGE:
            cli.exit(1, "Check the Twin output path\n")
        PAGE.write_bytes(html)
    print(PAGE)
