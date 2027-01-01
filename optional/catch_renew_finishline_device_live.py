"""Synthetic private desktop. Frame evidence is captured from the real Xvfb buffer."""

import hashlib
import json
import os
import socket
import sys
import time
from contextlib import ExitStack
from pathlib import Path

from . import catch_renew_finishline_device as lab
from . import native_display as nd

nd.HEIGHT = 500
CONFIG = (
    nd.CONFIG.replace("height = 118", "height = 454")
    .replace(
        "notification_limit = 1", "notification_limit = 6\n    indicate_hidden = false"
    )
    .replace("font = Noto Sans CJK KR 16", "font = Noto Sans CJK KR 14")
    .replace("padding = 14", "padding = 10")
    .replace("line_height = 6", "line_height = 4")
    .replace('format = "%s\\n%b"', 'format = "%b"')
)
THIN = (
    CONFIG.replace("notification_limit = 6", "notification_limit = 12")
    .replace("padding = 10", "padding = 1")
    .replace("frame_width = 3", "frame_width = 1")
    .replace("corner_radius = 14", "corner_radius = 0")
)
nd.CONFIG = CONFIG
WIDTH = nd.WIDTH
WHITE = bytes(int(i > 170) for i in range(256))
NORMAL = [f"OW-{x:02d}   ·   배송 포함   {100000 - x:,}원" for x in range(12)]
ALT = [f"OW-{x:02d}   ·   배송 포함   {100001 - x:,}원" for x in range(12)]
MENU = [*NORMAL, *ALT, "—", "OW-90   ·   배송 포함   100,000원"]


def need(ok):
    if not ok:
        raise RuntimeError("Invalid desktop fixture")


def private():
    need(Path.cwd() == Path("/lab") and not Path("/run/user").exists())
    need(socket.if_nameindex() == [(1, "lo")])
    need(
        not any(
            k in os.environ
            for k in ["DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "WAYLAND_DISPLAY"]
        )
    )


def show(s, rows, ref=0):
    import dbus

    s.check()
    need(1 <= len(rows) <= 18 and all(0 <= x < len(MENU) for x in rows))
    return int(
        s.notify.Notify(
            "OfferWatch",
            dbus.UInt32(ref),
            "",
            "OfferWatch",
            "\n".join(MENU[i] for i in rows),
            dbus.Array([], signature="s"),
            dbus.Dictionary({"transient": dbus.Boolean(True)}, signature="sv"),
            dbus.Int32(10000),
            timeout=2,
        )
    )


def rows_of(data):
    mask = data[2::4].translate(WHITE)
    groups = []
    for y in range(nd.HEIGHT):
        line = mask[y * WIDTH : (y + 1) * WIDTH]
        if b"\x01" not in line:
            continue
        if not groups or y - groups[-1][-1] > 4:
            groups.append([y])
        else:
            groups[-1].append(y)
    return [
        [
            ys[0],
            ys[-1],
            hashlib.sha256(mask[ys[0] * WIDTH : (ys[-1] + 1) * WIDTH]).hexdigest(),
        ]
        for ys in groups
    ]


def calibration(screens):
    session = [(screens[0], 1, 12), (screens[1], 6, 1), (screens[4], 12, 1)]
    blanks = [s.stable() for s in screens]
    need(len(set(blanks)) == 1)
    records = []
    for ident in [*range(len(MENU)), 0]:
        refs = [
            [show(s, [ident] * length) for _ in range(count)]
            for s, count, length in session
        ]
        time.sleep(0.085)
        captures = []
        for s, count, length in session:
            data = s.pixels()
            rows = rows_of(data)
            need(len(rows) == count * length)
            captures.append(rows)
            need(s.pixels() == data)
        records.append(captures)
        for (s, _, _), ids in zip(session, refs, strict=True):
            for ref in ids:
                s.close(ref)
        time.sleep(0.035)
        need(all(s.snapshot() == blanks[0] for s in screens))
    need(records[0] == records[-1])
    known = {}
    for i, values in enumerate(records[:-1]):
        for rows in values:
            for _, _, h in rows:
                need(known.setdefault(h, i) == i)
    s = screens[0]
    ref = show(s, list(range(18)))
    card = s.stable(blanks[0])
    clipped = rows_of(s.pixels())
    s.close(ref)
    need(s.stable(card) == blanks[0])
    print(
        "calibrated",
        len(known),
        [known.get(h) for _, _, h in clipped],
        file=sys.stderr,
        flush=True,
    )
    return {"blank": blanks[0], "controls": records, "oversize": clipped}


def run_group(index, rep, screens, images, empty):
    scene = lab.SCENES[index]
    stop = max(v[2] for v in lab.scenario(scene).values()) + 180
    active = {}
    output = []
    for method in lab.METHODS:
        pos = lab.lane(index, rep, method)
        screen = screens[pos]
        need(screen.snapshot() == empty)
        line = {"screen": pos, "method": method, "spans": [], "events": []}
        active[method] = (lab.Dispatch(scene, method), screen, {}, line)
        output.append(line)
    order = list(active.values())
    i = (rep + index) % len(order)
    order = order[i:] + order[:i]
    zero = nd.ms()

    def clock():
        return nd.ms() - zero

    ticks = []
    while clock() < stop:
        t = clock()
        ticks.append(t)
        for policy, s, refs, line in order:
            due, wants = policy.step(t)
            moves = []
            for k, rows in wants:
                prev = refs.get(k, 0)
                a = clock()
                if rows:
                    current = refs[k] = show(s, rows, prev)
                else:
                    s.close(refs.pop(k))
                    current = 0
                moves.append([k, rows, a, clock(), prev, current])
            if moves or due:
                line["events"].append([t, due, moves])
        for _, s, _, line in order:
            a = clock()
            pixels = s.pixels()
            b = clock()
            if pixels != getattr(s, "last", None):
                s.last = pixels
                s.hash = lab.sha(pixels)
                if s.hash not in images:
                    images[s.hash] = rows_of(pixels)
            frame = s.hash if b - a <= 5 else "slow"
            spans = line["spans"]
            if not spans or spans[-1][0] != frame:
                spans.append([frame, []])
            spans[-1][1].append(b)
        time.sleep(0.009)
    need(all(not refs and s.snapshot() == empty for _, s, refs, _ in order))
    print("sampled", scene, rep, len(ticks), clock(), file=sys.stderr, flush=True)
    return {"scene": scene, "rep": rep, "ticks": ticks, "end": clock(), "lanes": output}


def run(mode):
    private()
    os.umask(0o077)
    need(mode in ("--calibrate", "--measure"))
    with ExitStack() as stack:
        screens = []
        for i in range(6):
            nd.CONFIG = CONFIG if i < 4 else THIN
            screens.append(stack.enter_context(nd.desktop()))
        cal = calibration(screens)
        if mode == "--calibrate":
            return
        images = {}
        groups = [
            run_group(idx, rep, screens, images, cal["blank"])
            for rep in range(lab.REPS)
            for idx in range(len(lab.SCENES))
        ]
        doc = {
            "calibration": cal,
            "images": images,
            "groups": groups,
            "version": list(screens[0].notify.GetServerInformation()),
            "renderer": lab.sha(Path(__file__).read_bytes()),
            "source": lab.sha(Path(nd.__file__).read_bytes()),
            "settings": [lab.sha(s.encode()) for s in [CONFIG, THIN]],
        }
        print(json.dumps(doc, separators=(",", ":")))


if __name__ == "__main__":
    need(len(sys.argv) == 2)
    run(sys.argv[1])
