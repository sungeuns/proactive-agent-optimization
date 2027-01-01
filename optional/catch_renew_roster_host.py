"""Exercise the installed OpenClaw runtime only in the offline disposable mount."""

import subprocess
import tempfile
from pathlib import Path

from . import catch_finish_host as previous
from .catch_renew_roster_app import package

WORKER = Path(__file__).with_suffix(".cjs").absolute()


def run(wake=False, retry=False, checked=False):
    worker = WORKER.with_name("catch_renew_roster_wake.cjs") if wake else WORKER
    with tempfile.TemporaryDirectory() as home:
        exe = Path(home).resolve() / "roster.pyz"
        if checked:
            from .catch_renew_roster_kit import guarded

            exe.write_bytes(guarded())
        else:
            exe.write_bytes(package())
        cmd = previous.sandbox(exe)
        i = cmd.index(previous.WORKER)
        if cmd[i - 1] != "--ro-bind" or worker.resolve(strict=True) != worker:
            raise ValueError("Unrecognized sandbox")
        cmd[i] = worker
        if wake:
            script = WORKER.parent.parent / "examples/renew-roster/watch.py"
            if script.resolve(strict=True) != script:
                raise ValueError("Unexpected script")
            cmd[i - 1 : i - 1] = ["--ro-bind", script, "/lab/watch.py"]
            if retry:
                relay = script.with_name("relay.py")
                if relay.resolve(strict=True) != relay:
                    raise ValueError("Unexpected relay")
                cmd[i - 1 : i - 1] = ["--ro-bind", relay, "/lab/relay.py"]
                cmd.append("retry")
        i = cmd.index(exe)
        if cmd[i - 1] != "--ro-bind" or cmd[i + 1] != "/lab/finish.pyz":
            raise ValueError("Unexpected bundle path")
        cmd[i + 1] = "/lab/roster.pyz"
        return subprocess.check_output(
            cmd, env={}, stdin=subprocess.DEVNULL, timeout=60
        )


if __name__ == "__main__":
    import sys

    print(
        run(
            "--wake" in sys.argv or "--retry" in sys.argv,
            "--retry" in sys.argv,
            "--checked" in sys.argv,
        )
        .decode()
        .strip()
    )
