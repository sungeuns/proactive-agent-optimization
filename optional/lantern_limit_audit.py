"""Counterfactual merchant-side suppression using measured public response snapshots."""

from collections import Counter

from tools import lantern_duet as terms
from tools import lantern_limit_check as seller

from . import lantern_limit as lab
from .lantern_limit_run import cases, inputs, require


def review(doc, rows, mode):
    """Replay the same public readings. No extra live reads were made.

    For this analysis the approval log is reconstructed from the independent
    seller-side configuration and the synthetic copy assigned to that state.
    The host is assumed to observe the exact publication revision during each
    public fetch. Publisher propagation time is therefore outside this replay.
    """
    require(mode in ("marker", "fixed"), "Unexpected publisher")
    page = seller.Page(**doc["pages"][0])
    templates = inputs()
    totals = Counter()
    mismatches = []
    for i, (case, row, out) in enumerate(zip(cases(), doc["rows"], rows, strict=True)):
        _, _, old, _, new, _ = case
        problems = []
        for name in ("baseline", "arms"):
            log = row[name][mode]
            for n, entry in enumerate(log["reads"]):
                if name == "baseline":
                    snapshot, index, version = row["before"], old, 1
                elif n and "change" in log:
                    snapshot, index, version = log["change"], old, 3
                else:
                    snapshot, index, version = row["after"], new, 2
                offer = terms.terms(snapshot, "html")
                text = templates[offer["limit"]][index] if mode == "marker" else None
                approval = seller.Approval(
                    page, version, True, offer, mode == "marker", text
                )
                result = seller.check(
                    page,
                    source=lambda a=approval: a,
                    clock=iter((entry["start"], entry["finish"])).__next__,
                    fetch=lambda path, saved=entry: (
                        page.merchant,
                        saved["path"],
                        True,
                        saved["data"],
                    ),
                )
                totals["observations"] += 1
                if result != "match":
                    problems.append((name, n + 1, result))
        arm = out["arms"][mode]
        if problems:
            mismatches.append((i + 1, row["kind"], problems))
        totals["observed_true"] += arm["success"]
        totals["observed_false"] += arm["stale"]
        totals["retained_true"] += arm["success"] and not problems
        totals["retained_false"] += arm["stale"] and not problems
    return dict(totals), mismatches


def main():
    doc = lab.load()
    rows = lab.check(doc)
    for mode in ("marker", "fixed"):
        print(mode, review(doc, rows, mode))


if __name__ == "__main__":
    main()
