"""Offline replay of gaps between the last individual observation and dispatch."""

from statistics import median

from . import lantern_wave as wave

CUTS_MS = (250, 1000, 5000)


def intervals(arm, deadline):
    """Screen labels are positions among winners, not subscription IDs."""
    for lane, buyer in enumerate(arm["winners"]):
        person = arm["people"][buyer]
        checked = person["observations"][1][1]
        sent = arm["lanes"][str(lane)]["send"]
        done = arm["finish"]
        wave.require(
            checked <= person["finish"] <= done <= sent < deadline,
            "Invalid dispatch timeline",
        )
        yield done - checked, sent - done


def exposure(gaps, cutoff):
    """Count dispatches at or beyond a hypothetical strict freshness limit."""
    if type(cutoff) is not int or cutoff <= 0:
        raise ValueError("Positive integer milliseconds required")
    return sum(gap >= cutoff for gap in gaps)


def analyze(doc):
    tables = wave.check(doc)
    result = {}
    for size in wave.exp.SIZES:
        http = timely = wrong = 0
        by_k = {}
        spans = []
        for row, table in zip(doc["rows"], tables, strict=True):
            stats = table[size]
            http += stats["http"]
            timely += stats["timely"]
            wrong += stats["wrong"]
            parts = list(intervals(row["arms"][str(size)], row["after"]["end"] * 1000))
            by_k[row["k"]] = [sum(pair) for pair in parts]
            spans.extend(parts)
        gaps = list(map(sum, spans))
        extra = {cut: exposure(gaps, cut) for cut in CUTS_MS}
        result[size] = {
            "gaps_ms_by_k": by_k,
            "min_median_max_ms": (min(gaps), median(gaps), max(gaps)),
            "longest_before_after_phase_end_ms": max(spans, key=sum),
            "timely": timely,
            "wrong": wrong,
            "http": http,
            "hypothetical_extra_get_min": extra,
            "hypothetical_http_min": {cut: http + n for cut, n in extra.items()},
        }
    return result


def main():
    for size, result in analyze(wave.load()).items():
        print("group size", size, result)


if __name__ == "__main__":
    main()
