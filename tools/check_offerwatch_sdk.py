"""Install the published SDKs offline and exchange public messages in both directions."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

DOWNLOADS = Path(__file__).resolve().parents[1] / "docs" / "downloads"
WHEEL = DOWNLOADS / "offerwatch_sdk-0.2.0-py3-none-any.whl"
TARBALL = DOWNLOADS / "offerwatch-0.2.0.tgz"

PYTHON = """
import json, sys
from pathlib import Path
target = Path("installed").resolve()
sys.path.insert(0, str(target))
import offerwatch_sdk as sdk
assert Path(sdk.__file__).resolve().is_relative_to(target)

if sys.argv[1] == "publish":
    def pair(n):
        scope = dict(merchant="shop", sku="blue", version=2+n)
        hint = sdk.make_hint(**scope, event_id=f"event_{n}", timestamp="2030-01-01T00:00:00Z")
        quote = sdk.make_quote(**scope, total=700000+n, stock=True, valid_until=1893458700)
        return [hint.decode(), quote.decode()]
    print(json.dumps([pair(0), pair(1)]))
else:
    local = sdk.example()
    watch = dict(local["watch"], merchant="shop", sku="blue")
    pairs = json.load(sys.stdin)
    pairs.append(["{", pairs[0][1]])
    print(json.dumps([sdk.evaluate(h.encode(), q.encode(), watch, local["now"]) for h, q in pairs]))
"""

NODE = """
import { createRequire } from "node:module"
import { readFileSync } from "node:fs"
import { resolve, sep } from "node:path"
import { evaluate, example } from "@sungeuns/offerwatch"
const require = createRequire(import.meta.url)
const name = "@sungeuns/offerwatch"
if (!require.resolve(name).startsWith(resolve("node_modules") + sep)) throw Error("Nonlocal SDK")
const { makeHint, makeQuote } = require(name)
if (process.argv[1] === "publish") {
  console.log(JSON.stringify([0, 1].map(n => {
    const scope = { merchant: "shop", sku: "blue", version: 2 + n }
    return [
      makeHint({...scope, eventId: "event_" + n, timestamp: "2030-01-01T00:00:00Z"}),
      makeQuote({...scope, total: 700000 + n, stock: true, valid_until: 1893458700})
    ]
  })))
} else {
  const { watch, now } = example()
  const pairs = JSON.parse(readFileSync(0, "utf8"))
  pairs.push(["{", pairs[0][1]])
  console.log(JSON.stringify(pairs.map(([hint, quote]) =>
    evaluate({hint, quote, watch: {...watch, merchant: "shop", sku: "blue"}, now}))))
}
"""


def main():
    with TemporaryDirectory(prefix="offerwatch-install-") as folder:
        env = {
            "PATH": os.environ["PATH"],
            "HOME": folder,
            "TMPDIR": folder,
            "PIP_CONFIG_FILE": os.devnull,
            "NPM_CONFIG_UPDATE_NOTIFIER": "false",
        }

        def run(*args, data=b""):
            return subprocess.check_output(
                args, cwd=folder, env=env, input=data, timeout=90
            )

        run(
            sys.executable,
            "-I",
            "-B",
            "-m",
            "pip",
            "install",
            "--no-index",
            "--no-deps",
            "--no-cache-dir",
            "--disable-pip-version-check",
            "--target",
            "installed",
            WHEEL,
        )
        run(
            "npm",
            "install",
            "--prefix",
            folder,
            "--offline",
            "--cache",
            "cache",
            "--ignore-scripts",
            "--no-audit",
            "--no-fund",
            "--no-save",
            TARBALL,
        )
        demos = DOWNLOADS.parents[1] / "sdk" / "examples"
        for total, expected in (
            (700000, b"candidate eligible"),
            (700001, b"silent over-budget"),
        ):
            for file in ("demo.py", "demo.cjs"):
                sample = (demos / file).read_text().replace("700000", str(total))
                if file.endswith(".py"):
                    code = 'import sys\nsys.path.insert(0, "installed")\n' + sample
                    output = run(sys.executable, "-I", "-B", "-S", "-c", code)
                else:
                    output = run("node", "--input-type=commonjs", "-e", sample)
                if output.strip() != expected:
                    raise AssertionError(
                        f"Unexpected SDK example result for {file} and {total}"
                    )
        python = (sys.executable, "-I", "-B", "-S", "-c", PYTHON)
        node = ("node", "--input-type=module", "-e", NODE)
        for source, target in ((python, node), (node, python)):
            bodies = run(*source, "publish")
            results = json.loads(run(*target, "evaluate", data=bodies))
            if results != [
                {"decision": "candidate", "reason": "eligible"},
                {"decision": "silent", "reason": "over-budget"},
                {"decision": "reject", "reason": "json"},
            ]:
                raise AssertionError(
                    f"Unexpected decisions from {target[0]}: {results}"
                )
    print(
        "Offline wheel and npm installs passed both exchanges, budget boundaries and invalid inputs."
    )


if __name__ == "__main__":
    main()
