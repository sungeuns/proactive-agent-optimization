"""A private Xvfb framebuffer and one real notification server per test lane.

There is deliberately no way to select the logged-in desktop or session bus.
The only payloads are predefined synthetic catalog terms.
"""

import hashlib
import mmap
import os
import secrets
import shutil
import struct
import subprocess
import tempfile
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "artifacts/native-tools/tool/usr/bin"
SERVICE = "org.freedesktop.Notifications"
COMMANDS = "org.dunstproject.cmd0"
WIDTH, HEIGHT = 620, 170
CONFIG = r"""
[global]
    width = 560
    height = 118
    origin = top-center
    offset = (0, 22)
    notification_limit = 1
    show_indicators = no
    frame_width = 3
    corner_radius = 14
    padding = 14
    horizontal_padding = 22
    font = Noto Sans CJK KR 16
    line_height = 6
    markup = no
    format = "%s\n%b"
    icon_position = off
    show_age_threshold = -1
    history_length = 0
    stack_duplicates = false
    mouse_left_click = none
    mouse_middle_click = none
    mouse_right_click = none
    force_xwayland = true
[urgency_normal]
    background = "#152844"
    foreground = "#F5F8FF"
    frame_color = "#55D8B2"
    timeout = 12s
"""
PANEL = {
    "exact": ("OfferWatch   /   Q", "퀸 매트리스  ·  배송비 포함 700,000원"),
    "wrong": ("OfferWatch   /   Q", "퀸 매트리스  ·  배송비 포함 700,001원"),
    "woo_exact": ("OfferWatch   /   UTC", "행사 상품  ·  쿠폰과 배송비 적용 90,000원"),
    "woo_wrong": ("OfferWatch   /   UTC", "행사 상품  ·  쿠폰과 배송비 적용 90,001원"),
    "hold_exact": ("OfferWatch   /   OW-42", "행사 상품  ·  쿠폰과 배송비 적용 90,000원"),
    "hold_wrong": ("OfferWatch   /   OW-42", "행사 상품  ·  쿠폰과 배송비 적용 90,001원"),
}


def ms():
    return time.monotonic_ns() // 1_000_000


def must(ok, message):
    if not ok:
        raise RuntimeError(message)


@contextmanager
def child(args, env):
    p = subprocess.Popen(
        args, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL
    )
    try:
        yield p
    finally:
        if p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()


def binary(name):
    executable = BIN / name
    if not executable.exists():
        executable = Path("/usr/bin") / name
    must(executable.is_file(), f"Install {name} or use the optional package setup")
    return str(executable)


def wait_until(check, process, message):
    until = ms() + 5000
    while ms() < until:
        must(process.poll() is None, message)
        if check():
            return
        time.sleep(0.01)
    raise RuntimeError(message)


@contextmanager
def desktop():
    import dbus

    with ExitStack() as exits:
        d = Path(
            exits.enter_context(
                tempfile.TemporaryDirectory(dir="/tmp", prefix="offer-screen-")
            )
        )
        address = "unix:path=" + str(d / "bus")
        # No parent's environment, D-Bus activation directories or compositor socket.
        env = {
            "HOME": str(d),
            "LANG": "C.UTF-8",
            "XDG_RUNTIME_DIR": str(d),
            "XDG_CONFIG_HOME": str(d),
            "XDG_CONFIG_DIRS": str(d),
            "PATH": "/usr/bin:/bin",
            "DBUS_SESSION_BUS_ADDRESS": address,
            "DISPLAY": ":" + str(1000 + secrets.randbelow(15000)),
            "XAUTHORITY": str(d / "auth"),
            "NO_AT_BRIDGE": "1",
            "GDK_BACKEND": "x11",
        }
        (d / "auth").touch(mode=0o600)
        subprocess.run(
            ["xauth", "-f", str(d / "auth"), "source", "-"],
            env=env,
            input=(f"add {env['DISPLAY']} . {secrets.token_hex(16)}\n").encode(),
            check=True,
            timeout=2,
        )
        x = exits.enter_context(
            child(
                [
                    binary("Xvfb"),
                    env["DISPLAY"],
                    "-screen",
                    "0",
                    f"{WIDTH}x{HEIGHT}x24",
                    "-auth",
                    env["XAUTHORITY"],
                    "-nolisten",
                    "tcp",
                    "-noreset",
                    "-nocursor",
                    "-fbdir",
                    str(d),
                ],
                env,
            )
        )
        fb = d / "Xvfb_screen0"
        wait_until(
            lambda: (
                fb.is_file()
                and fb.stat().st_size > WIDTH * HEIGHT * 4
                and (Path("/tmp/.X11-unix") / ("X" + env["DISPLAY"][1:])).exists()
            ),
            x,
            "private X server failed",
        )
        (d / "private.conf").write_text(f"""<busconfig>
<type>session</type><listen>{address}</listen><auth>EXTERNAL</auth>
<policy context="default"><allow user="{os.getuid()}"/><allow own="*"/>
<allow send_destination="*"/><allow receive_sender="*"/></policy></busconfig>""")
        daemon = exits.enter_context(
            child(
                [
                    "dbus-daemon",
                    "--config-file=" + str(d / "private.conf"),
                    "--nofork",
                    "--nopidfile",
                ],
                env,
            )
        )
        wait_until(lambda: (d / "bus").is_socket(), daemon, "private bus failed")
        bus = dbus.bus.BusConnection(address)
        exits.callback(bus.close)
        (d / "dunstrc").write_text(CONFIG)
        server = exits.enter_context(
            child([binary("dunst"), "-config", str(d / "dunstrc")], env)
        )
        wait_until(lambda: bus.name_has_owner(SERVICE), server, "Dunst did not start")
        owner = bus.get_name_owner(SERVICE)
        daemon_iface = dbus.Interface(
            bus.get_object("org.freedesktop.DBus", "/org/freedesktop/DBus"),
            "org.freedesktop.DBus",
        )
        must(
            int(daemon_iface.GetConnectionUnixProcessID(owner)) == server.pid,
            "wrong notification owner",
        )
        obj = bus.get_object(owner, "/org/freedesktop/Notifications")
        handle = exits.enter_context(fb.open("rb"))
        frame = exits.enter_context(
            mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        )
        yield Screen(
            env,
            frame,
            dbus.Interface(obj, SERVICE),
            dbus.Interface(obj, "org.freedesktop.DBus.Properties"),
            (x, daemon, server),
        )


class Screen:
    def __init__(self, env, frame, notify, properties, processes):
        self.frame, self.env = frame, env
        self.notify, self.properties = notify, properties
        self.processes = processes
        # Network-order XWD header plus ncolors entries of 12 bytes each.
        h = struct.unpack(">25I", frame[:100])
        self.offset = h[0] + h[19] * 12
        self.end = self.offset + HEIGHT * WIDTH * 4
        must(
            h[1:6] == (7, 2, 24, WIDTH, HEIGHT)
            and h[11:13] == (32, WIDTH * 4)
            and self.end <= len(frame),
            "unexpected XWD format",
        )
        self.templates = {}

    def check(self):
        must(all(p.poll() is None for p in self.processes), "renderer exited")

    def pixels(self):
        self.check()
        return self.frame[self.offset : self.end]

    def snapshot(self):
        return hashlib.sha256(self.pixels()).hexdigest()

    def state(self):
        return self.templates.get(self.snapshot(), "unknown")

    def send(self, which="exact", timeout=10000):
        import dbus

        self.check()
        title, body = PANEL[which]
        return int(
            self.notify.Notify(
                "OfferWatch",
                dbus.UInt32(0),
                "",
                title,
                body,
                dbus.Array([], signature="s"),
                dbus.Dictionary({"transient": dbus.Boolean(True)}, signature="sv"),
                dbus.Int32(timeout),
                timeout=2,
            )
        )

    def close(self, identifier):
        self.notify.CloseNotification(identifier, timeout=2)

    def pause(self, value):
        import dbus

        self.properties.Set(COMMANDS, "paused", dbus.Boolean(value), timeout=2)
        must(
            bool(self.properties.Get(COMMANDS, "paused", timeout=2)) == value,
            "pause failed",
        )

    def capture(self, file):
        # Unmodified screenshot of the private Xvfb server only.
        self.check()
        ffmpeg = shutil.which("ffmpeg")
        must(ffmpeg is not None, "ffmpeg needed for optional screenshot")
        subprocess.run(
            [
                ffmpeg,
                "-loglevel",
                "error",
                "-nostdin",
                "-f",
                "x11grab",
                "-draw_mouse",
                "0",
                "-video_size",
                f"{WIDTH}x{HEIGHT}",
                "-i",
                self.env["DISPLAY"],
                "-frames:v",
                "1",
                "-y",
                str(file),
            ],
            check=True,
            env=self.env,
            timeout=5,
        )

    def stable(self, other=None):
        last, since = None, ms()
        until = ms() + 1600
        while ms() < until:
            value = self.snapshot()
            if last != value:
                last, since = value, ms()
            if value != other and ms() - since >= 60:
                return value
            time.sleep(0.006)
        raise RuntimeError("no stable calibration image")

    def calibrate(self, capture=None, *, prefix=""):
        blank = self.stable()
        self.templates = {blank: "blank"}
        for name in ("exact", "wrong", "exact"):
            ref = self.send(prefix + name)
            fingerprint = self.stable(blank)
            if name in self.templates.values():
                must(
                    self.templates.get(fingerprint) == name,
                    "text template not repeatable",
                )
            else:
                must(fingerprint not in self.templates, "ambiguous templates")
                self.templates[fingerprint] = name
            if name == "exact" and capture:
                self.capture(capture)
                capture = None
            self.close(ref)
            must(self.stable(fingerprint) == blank, "notification did not clear")
        self.check()
