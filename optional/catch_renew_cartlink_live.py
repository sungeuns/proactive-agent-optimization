"""Run the real extension in a private browser, display server and network namespace."""

import base64
import ctypes
import json
import os
import socket
import subprocess
import sys
import time
import zlib
from pathlib import Path

from . import catch_renew_cartlink_native_live as native
from . import native_display as nd


def invoke(env):
    # X11 input is deliberately limited to our new isolated framebuffer.
    assert Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")]
    assert (
        env["XAUTHORITY"].startswith("/tmp/offer-screen-")
        and "DISPLAY" not in os.environ
    )
    os.environ["XAUTHORITY"] = env["XAUTHORITY"]
    x = ctypes.CDLL("libX11.so.6")
    test = ctypes.CDLL("libXtst.so.6")
    x.XOpenDisplay.restype = ctypes.c_void_p
    display = ctypes.c_void_p(x.XOpenDisplay(env["DISPLAY"].encode()))
    try:
        assert display.value
        keys = [x.XKeysymToKeycode(display, k) for k in (0xFFE3, 0xFFE1, ord("y"))]
        for pressed in [1, 0]:
            for key in keys if pressed else reversed(keys):
                assert test.XTestFakeKeyEvent(display, key, pressed, 0)
        x.XSync(display, 0)
    finally:
        if display.value:
            x.XCloseDisplay(display)
        del os.environ["XAUTHORITY"]


def plugin(pid):
    raw = Path("tools/offerwatch_renew_cartlink_woo.php").read_bytes()
    return (
        b"<?php if (file_exists('/tmp/undated')) return; define('OFFERWATCH_CARTLINK_IDS',["
        + str(pid).encode()
        + b"]);define('OFFERWATCH_CARTLINK_SHIPPING',5000);\n"
        + raw.removeprefix(b"<?php")
    )


def main():
    assert Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")]
    assert (
        not {"DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS"}
        & os.environ.keys()
    )
    with nd.desktop() as screen:
        observe(screen)


def observe(screen):
    templates = {}
    blank = screen.stable()
    screen.templates = {blank: "blank"}

    def capture(name):
        templates[name] = base64.b64encode(zlib.compress(screen.pixels())).decode()

    capture("blank")
    nd.WIDTH, nd.HEIGHT = 1200, 860
    with (
        native.shop(
            page=b"<title>Woo lab</title><h1>Private CartLink</h1>", plugin=plugin
        ) as (run, pid, _, port, key),
        nd.desktop() as desktop,
        subprocess.Popen(
            ["/runtime/node", "optional/catch_renew_cartlink_live.cjs"],
            text=True,
            env=desktop.env
            | {"DBUS_SESSION_BUS_ADDRESS": screen.env["DBUS_SESSION_BUS_ADDRESS"]},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as p,
    ):

        def send(row):
            print(json.dumps(row), file=p.stdin, flush=True)

        send([pid, port, key, "--smoke" in sys.argv, "--hidden" in sys.argv])
        for line in p.stdout:
            op, *args = json.loads(line)
            if op == "invoke":
                invoke(desktop.env)
                send(True)
            elif op == "terms":
                start, end, sale, stock, shipping = args
                data = run(
                    "cartlink",
                    action="terms",
                    id=pid,
                    start=start,
                    end=end,
                    sale=sale,
                    stock=stock,
                    status="publish",
                    shipping=shipping,
                    threshold=130000,
                    virtual=False,
                    vat=False,
                    backorders=False,
                )
                assert data == [pid]
                send(True)
            elif op == "expose":
                f = Path("/tmp/undated")
                if args[0]:
                    f.unlink(missing_ok=True)
                else:
                    f.touch()
                send(True)
            elif op == "cal":
                (label,) = args
                if label == "blank":
                    time.sleep(0.16)
                    assert screen.stable() == blank
                else:
                    fingerprint = screen.stable(blank)
                    assert screen.templates.get(fingerprint, label) == label
                    screen.templates[fingerprint] = label
                    capture(label)
                send(True)
            elif op == "observe":
                start, stop = args
                frames = []
                while native.ms() < stop:
                    t = native.ms()
                    frames.append([t, screen.state()])
                    time.sleep(0.039)
                send(frames)
            elif op == "trace":
                result = args[0] | {"templates": templates, "pixels": screen.templates}
                print(json.dumps(result, indent=2), flush=True)
            else:
                raise ValueError("unknown command")
        assert p.wait(timeout=10) == 0


if __name__ == "__main__":
    main()
