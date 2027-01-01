"""Separate experiment. Observe each receipt in the caller before the batch returns."""

import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_wave_fork_live as live
from .catch_renew_shelfstart_woo_live import need

HERE = Path(__file__).resolve().parent
ORIGINAL = HERE / "catch_renew_wave_fork.php"
READ = Path.read_bytes
RUN = subprocess.run
LINE = b"        [$rows[],$guests[],$connections[]]=json_decode($raw,true,16,JSON_THROW_ON_ERROR);"
SEND = b"""
        wave_need(count(array_unique($guests))===count($rows) &&
            count(array_unique($connections))===count($rows));
        $fd=getenv('OW_WAVE_OUTPUT');
        wave_need(is_string($fd) && preg_match('/^[1-9][0-9]*$/D',$fd) && (int)$fd>2);
        $pipe=fopen('php://fd/'.$fd,'wb');
        $line=json_encode(end($rows),JSON_THROW_ON_ERROR)."\\n";
        wave_need($pipe && strlen($line)<1024 && fwrite($pipe,$line)===strlen($line));
        fclose($pipe);
"""


def inject(path):
    raw = READ(path)
    if path == ORIGINAL:
        need(raw.count(LINE) == 1)
        return raw.replace(LINE, LINE + SEND)
    return raw


def observe(read_fd):
    times = []
    rows = []
    with os.fdopen(read_fd, "rb") as channel:
        for line in channel:
            rows.append(json.loads(line))
            times.append(time.monotonic_ns())
    return rows, times


def measure(args, **kwargs):
    data = kwargs.get("input")
    if args[-1] != "shelf" or not data or json.loads(data).get("which") != "fork":
        return RUN(args, **kwargs)
    with ThreadPoolExecutor(max_workers=1) as pool:
        read_fd, write_fd = os.pipe()
        recv = pool.submit(observe, read_fd)
        kwargs["env"] = dict(kwargs["env"], OW_WAVE_OUTPUT=str(write_fd))
        try:
            proc = RUN(args, pass_fds=(write_fd,), **kwargs)
        finally:
            os.close(write_fd)
        rows, times = recv.result()
    result = json.loads(proc.stdout)
    need(len(rows) == 4 and result["rows"] == rows)
    result["receiptNs"] = times
    proc.stdout = json.dumps(result).encode()
    return proc


if __name__ == "__main__":
    need(sys.argv[1:] == ["--run"])
    with (
        patch.object(Path, "read_bytes", inject),
        patch.object(subprocess, "run", measure),
    ):
        live.main(False)
