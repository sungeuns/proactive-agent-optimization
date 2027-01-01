"""Check if the seller's label alone reproduces which first response won."""

import json
import sys

from tools import offerwatch_renew_dropstart_risk as risk

from . import catch_renew_dropstart as baseline


def sample():
    data = baseline.frozen()
    baseline.report(data)
    rows = [",".join(risk.FIELDS)]
    for run in data["runs"]:
        for c in run["cases"]:
            a, b, f = (baseline.first(c, m) for m in ("current", "json", "firm"))
            baseline.need(f == (b if c["fixed"] else a))
            rows.append(
                ",".join(
                    [
                        str(int(c["fixed"])),
                        str(int(c["change"] is not None)),
                        baseline.status(c, a),
                        baseline.status(c, b),
                    ]
                )
            )
    return ("\n".join(rows) + "\n").encode()


if __name__ == "__main__":
    baseline.need(sys.argv[1:] == [])
    print(json.dumps(risk.summary(risk.report(risk.parse(sample())))))
