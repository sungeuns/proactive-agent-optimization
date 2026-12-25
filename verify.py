"""Run the local checks and reproduce public fixtures without updating the checkout."""

import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
PYTHON = (sys.executable, "-B")

CHECKS = (
    (*PYTHON, "-m", "unittest", "discover", "-s", "tests"),
    (*PYTHON, "experiments/check.py"),
    (*PYTHON, "experiments/test_policies.py"),
    (*PYTHON, "experiments/policies.py", "--check"),
    (*PYTHON, "experiments/storefront.py", "--check"),
    (*PYTHON, "experiments/bench_page.py", "--check"),
    (*PYTHON, "experiments/intent_page.py", "--check"),
    (*PYTHON, "-m", "experiments.seats", "--check"),
    ("node", "--test", "tests/audit.test.cjs"),
    ("node", "test.js"),
    ("node", "--test", "tests/bindings.test.js"),
    (*PYTHON, "-m", "pao.conformance"),
    (*PYTHON, "-m", "pao.demo"),
)

# The four original generators write relative to their own source files.
# Copy the generators and their one shared dependency, never the worktree.
GENERATORS = (
    ("node", "run.js"),
    ("node", "experiments/replay.js"),
    ("node", "experiments/matched.js"),
    (*PYTHON, "experiments/prices.py"),
)
BASELINES = (
    "pilot/example.json",
    "results/example-report.json",
    "results/timing.json",
    "results/replay-rows.json",
    "results/replay-summary.json",
    "results/matched.json",
    "results/prices.csv",
)


def run(command, cwd=ROOT):
    print("+", *command, flush=True)
    subprocess.run(command, cwd=cwd, check=True)


def check_baselines():
    with TemporaryDirectory(prefix="pao-baselines-") as folder:
        dest = Path(folder)
        for directory in ("docs", "experiments", "pilot", "results"):
            (dest / directory).mkdir()
        shutil.copyfile(ROOT / "docs/engine.js", dest / "docs/engine.js")
        for command in GENERATORS:
            script = command[-1]
            shutil.copyfile(ROOT / script, dest / script)
            run(command, cwd=dest)

        mismatches = [
            name
            for name in BASELINES
            if not (ROOT / name).is_file()
            or not (dest / name).is_file()
            or (ROOT / name).read_bytes() != (dest / name).read_bytes()
        ]
        if mismatches:
            raise SystemExit(
                "Missing or changed baseline files\n" + "\n".join(mismatches)
            )
    print(f"Verified {len(BASELINES)} baseline files byte for byte.")


def main():
    if not shutil.which("node"):
        raise SystemExit("Install Node.js 20+ to run the JavaScript and interop tests.")
    for command in CHECKS:
        run(command)
    check_baselines()
    print("All local checks passed.")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        raise SystemExit(
            f"Failed command {' '.join(exc.cmd)} (exit {exc.returncode})"
        ) from None
