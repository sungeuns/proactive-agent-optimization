"""Keep both captures and count any ambiguous frame against a separate strict score."""

import json
import sys

from . import catch_field as first

run = first.run
FILE = run.ROOT / "results/measured/catch-field-repeat.json"


def read():
    docs = [json.loads(f.read_bytes()) for f in (run.FILE, FILE)]
    run.need(docs[0]["waves"][-1]["t"] < docs[1]["waves"][0]["t"])
    return [first.verify(d) for d in docs]


def main():
    run.need(sys.argv[1:] in ([], ["--measure"]))
    if sys.argv[1:]:
        doc = run.measure(run.cases.CASES)
        first.verify(doc)
        with FILE.open("x") as out:
            json.dump(doc, out, sort_keys=True, separators=(",", ":"))
            out.write("\n")
    for number, batch in enumerate(read(), 1):
        for name, group in (
            ("matched", run.cases.MAIN),
            ("first", run.cases.FIRST),
            ("extra", run.cases.NEW + run.cases.BLOCK),
            ("errors", run.cases.FAULT),
        ):
            print(
                number,
                name,
                [
                    [
                        sum(batch[c][k][field] for c in group)
                        for field in ("hit", "strict", "wrong", "unknown", "checks")
                    ]
                    for k in run.cases.MODES
                ],
            )


if __name__ == "__main__":
    main()
