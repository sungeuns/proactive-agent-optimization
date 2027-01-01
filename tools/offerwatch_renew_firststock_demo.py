"""Run from the extracted archive. No files, carts or notifications are changed."""

from tools import offerwatch_renew_firststock_changes as changes
from tools import offerwatch_renew_firststock_trial as trial


def run():
    h = trial.read(trial.example())
    a, b, c, d = [trial.page(h, "trial", i) for i in range(1, 5)]
    reader = changes.Reader(trial.public.text(a, "json"))
    slot = reader.names.index("ITEM-3")
    key = reader.enroll(slot)
    reader.apply(changes.packet(a, b))
    try:
        reader.apply(changes.packet(c, d))
        raise AssertionError("Skipped an edition")
    except ValueError:
        trial.need(reader.seq == 2)
    reader.restore(trial.public.text(d, "json"))
    result = reader.candidate(slot, key, 100000, "either", 1900000030000)
    trial.need(result == "both")
    return result


if __name__ == "__main__":
    print(run())
