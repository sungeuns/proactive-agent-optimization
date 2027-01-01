"""Train one common four-visit clock on the supplied February blocks only."""

ANCHOR = 5
END = 25
VISITS = 4
WIDTH = 10


def train(blocks):
    """Return (four absolute observation numbers, training episodes covered).

    The caller supplies the February split. A new episode starts on an
    above-to-within crossing after registration. Count it once if any visit
    lands inside it. A visit on the final observation is optional.
    """
    # live[t][start] counts episodes that began at start and still exist at t.
    live = [[0] * (END + 1) for _ in range(END + 1)]
    seen = False
    for block in blocks:
        if len(block) != WIDTH:
            raise ValueError("Expected a ten-item training block")
        seen = True
        for row in block:
            if len(row) != END or any(type(p) is not int or p <= 0 for p in row):
                raise ValueError("Expected 25 positive integer prices")
            cap = row[0] * 95 // 100
            start = None
            for t in range(ANCHOR + 1, END + 1):
                if row[t - 1] > cap:
                    start = None
                elif row[t - 2] > cap:
                    start = t
                if start is not None:
                    live[t][start] += 1
    if not seen:
        raise ValueError("Empty training split")

    # An episode covering t was already counted iff it also covers the
    # previous visit s. The incremental gain is the suffix of starts after s.
    gain = [[0] * (END + 1) for _ in range(END + 1)]
    for t in range(ANCHOR + 1, END + 1):
        for s in range(t - 1, ANCHOR - 1, -1):
            gain[s][t] = gain[s + 1][t] + live[t][s + 1]

    # Keep the best prefix per ending tick. Minimizing negative coverage
    # and then the tuple itself breaks ties by earliest complete schedule.
    best = {ANCHOR: (0, ())}
    for count in range(1, VISITS + 1):
        best = {
            t: min(
                (negative - gain[s][t], prefix + (t,))
                for s, (negative, prefix) in best.items()
                if s < t
            )
            for t in range(ANCHOR + count, END + 1)
        }
    negative, times = min(best.values())
    return times, -negative
