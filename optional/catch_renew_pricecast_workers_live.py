"""Private, separately metered PHP processes sharing one local shop and database."""

import socket
import subprocess
import sys
import time
from contextlib import ExitStack, contextmanager
from queue import Queue
from unittest.mock import patch

from . import catch_renew_freshgroup_live as shared
from . import catch_renew_wave_live as wave
from .catch_renew_freshgroup_cases import SKUS
from .catch_renew_wave_live import need

COUNTS = (1, 4, 16)


def matrix(rep):
    rows = [(n, mode) for n in COUNTS for mode in ("alone", "local")]
    return rows[::-1] if rep else rows


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(4)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def metered(path):
    src = path.read_text()
    tag = 'file_put_contents("$dir/metrics",json_encode($row)."\\n",FILE_APPEND);'
    need(src.count(tag) == 1)
    path.write_text(
        src.replace(
            tag,
            r"""
    $row[]=(int)getenv('OW_LANE');
    $row[]=(int)floor($_SERVER['REQUEST_TIME_FLOAT']*1000000);
    $row[]=(int)floor(microtime(true)*1000000);
    file_put_contents("$dir/metrics",json_encode($row)."\n",FILE_APPEND|LOCK_EX);""",
        )
    )
    return path


def main(mode):
    service = wave.lab.service
    launch = subprocess.Popen
    router = wave.lab.router
    ports = []
    captured = []

    def observe(args, *a, **kw):
        if isinstance(args, list) and "--max-connections=14" in args:
            args = args[:]
            args[args.index("--max-connections=14")] = "--max-connections=32"
        if (
            isinstance(args, list)
            and "-S" in args
            and "OW_LAB_KEY" in kw.get("env", {})
        ):
            captured.append((args, kw))
        return launch(args, *a, **kw)

    @contextmanager
    def parallel(root):
        with (
            patch.object(subprocess, "Popen", observe),
            patch.object(wave.lab, "router", lambda *a: metered(router(*a))),
            service(root) as ctx,
            ExitStack() as stack,
        ):
            ((args, kw),) = captured
            index = args.index("-S") + 1
            need(args[index] == f"127.0.0.1:{ctx[2]}")
            ports.append(ctx[2])
            for i in range(1, 16):
                with socket.socket() as listener:
                    listener.bind(("127.0.0.1", 0))
                    port = listener.getsockname()[1]
                cmd = args[:]
                cmd[index] = f"127.0.0.1:{port}"
                child = launch(cmd, **(kw | {"env": kw["env"] | {"OW_LANE": str(i)}}))
                stack.callback(stop, child)
                for _ in range(100):
                    need(child.poll() is None)
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                            break
                    except ConnectionRefusedError:
                        time.sleep(0.02)
                else:
                    raise RuntimeError("worker unavailable")
                ports.append(port)
            yield ctx

    def on(ctx, lane, policy, keys):
        local = list(ctx)
        local[2] = ports[lane]
        q, result = wave.query(local, policy, keys)
        q["lane"] = lane
        return q, result

    def bench(ctx, rep, smoke):
        rows = shared.old.bench(ctx, rep, smoke)
        # Configure all prices again so warm-up doesn't depend on the previous expiry.
        ctx[1]["warmPage"] = ctx[0](
            "shelf", op="clock", **wave.plan.settings("plain", 30)
        )
        ctx[1]["primed"] = [on(ctx, i, "full", list(SKUS))[0] for i in range(16)]
        return rows

    def trial(ctx, desks, pool, *args):
        n, method, rep = (16, "alone", False) if mode == "smoke" else args
        queue = Queue()
        for i in range(n):
            queue.put(i)

        def request(ctx, policy, keys):
            i = queue.get(timeout=24)
            try:
                return on(ctx, i, policy, keys)
            finally:
                queue.put(i)

        with patch.object(shared, "query", request):
            row = shared.run(ctx, desks, pool, "burst", method, rep)
        row["workers"] = n
        return row

    with (
        patch.object(wave.lab, "service", parallel),
        patch.object(wave, "benchmark", bench),
        patch.object(wave, "trial", trial),
        patch.object(wave.plan, "matrix", matrix),
    ):
        wave.main(mode)


if __name__ == "__main__":
    main(sys.argv[1])
