"""Operate only the disposable network-free OfferWatch Android-x86 live guest."""

import base64
import gzip
import hashlib
import os
import secrets
import socket
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "artifacts/mobile-lab"
FULL = os.getenv("OFFERWATCH_ANDROID_FULL") == "1"
RUN = LAB / ("run2" if FULL else "run4")
APP = ROOT / "artifacts/OfferWatch-Mobile.apk"


class Device:
    def __init__(self):
        if (
            RUN.resolve() != RUN
            or LAB.stat().st_uid != os.getuid()
            or LAB.stat().st_mode & 0o077
        ):
            raise RuntimeError("Private Android lab missing")
        self.console = self._connect("serial")
        try:
            self.shell("set +o emacs; set +o vi; stty -echo -iuclc 115200", timeout=15)
            if self.shell("echo MiXeD; getprop ro.build.version.sdk").split() != [
                "MiXeD",
                "28",
            ]:
                raise RuntimeError("Wrong Android live console")
        except Exception:
            self.close()
            raise

    def _connect(self, name):
        addr = RUN / name
        if (
            addr.resolve() != addr
            or not addr.is_socket()
            or addr.stat().st_uid != os.getuid()
        ):
            raise RuntimeError("Expected private QEMU socket")
        client = socket.socket(socket.AF_UNIX)
        client.settimeout(4)
        client.connect(str(addr))
        return client

    def shell(self, command, timeout=30):
        if not command.isascii() or "\n" in command or len(command) > 2600:
            raise ValueError("Use a short one-line guest QA command")
        k = secrets.token_hex(6)
        prefix = "start" + k
        suffix = "done" + k
        payload = (
            "echo start$(echo " + k + "); " + command + "; echo done$(echo " + k + ")\n"
        )
        self.console.settimeout(timeout)
        self.console.sendall(payload.encode())
        data = bytearray()
        deadline = time.monotonic() + timeout
        while suffix.encode() not in data:
            self.console.settimeout(max(0.05, deadline - time.monotonic()))
            part = self.console.recv(8192)
            if len(data) > 4000000 or not part or time.monotonic() >= deadline:
                raise RuntimeError("Missing guest reply")
            data.extend(part)
        out = data.decode(errors="replace").replace("\r", "")
        if prefix not in out:
            raise ValueError("Guest command truncated")
        return out.split(prefix, 1)[1].split(suffix, 1)[0].strip()

    def wait_ready(self, timeout=3600):
        """A responsive console can precede PackageManager readiness by minutes."""
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            if self.shell("getprop sys.boot_completed") == "1":
                return
            time.sleep(10)
        raise TimeoutError("Still waiting for the guest's first boot")

    def install(self):
        self.wait_ready()
        if not APP.is_file() or APP.resolve() != APP or APP.stat().st_size > 100000:
            raise ValueError("Expected the local lab APK")
        blob = APP.read_bytes()
        src = base64.b64encode(blob).decode()
        path = "/data/local/tmp/offerwatch"
        self.shell(f": > {path}.b64")
        for i in range(0, len(src), 960):
            self.shell(f"echo {src[i : i + 960]} >> {path}.b64")
        result = self.shell(
            f"base64 -d {path}.b64 > {path}.apk && sha256sum {path}.apk"
        )
        if result.split()[:1] != [hashlib.sha256(blob).hexdigest()]:
            raise ValueError("APK transfer mismatch")
        out = self.shell(f"cmd package install -r {path}.apk", timeout=300)
        if "Success" not in out or "package:" not in self.shell(
            "cmd package path org.offerwatch.lab"
        ):
            raise RuntimeError(out)
        return out

    def close(self):
        self.console.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _monitor(self, cmd):
        with self._connect("monitor") as s:

            def receive():
                buf = bytearray()
                while b"(qemu)" not in buf:
                    part = s.recv(4096)
                    if not part or len(buf) > 50000:
                        raise RuntimeError("Monitor closed")
                    buf.extend(part)
                return bytes(buf)

            receive()
            s.sendall(cmd.encode() + b"\n")
            if cmd != "quit":
                return receive()

    def pixels(self):
        path = RUN / "guest.ppm"
        if path.is_symlink():
            raise ValueError("Expected regular guest frame")
        previous = path.stat().st_mtime_ns if path.exists() else None
        self._monitor("screendump guest.ppm")
        if previous is not None and path.stat().st_mtime_ns <= previous:
            raise RuntimeError("No fresh QEMU screendump")
        data = path.read_bytes()
        if (
            not data.startswith(b"P6\n640 480\n255\n")
            or len(data) != 640 * 480 * 3 + 15
        ):
            raise ValueError("Unexpected QEMU framebuffer")
        return data[15:]

    def capture(self, path):
        dest = Path(path).absolute()
        if dest.suffix != ".png" or dest.resolve() != dest:
            raise ValueError("Use a local PNG path")
        self.pixels()
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-loglevel",
                "error",
                "-i",
                RUN / "guest.ppm",
                "-frames:v",
                "1",
                "-y",
                dest,
            ],
            check=True,
            timeout=6,
        )

    def shutdown(self):
        self.close()
        self._monitor("quit")


def _make_ram_overlay(run):
    """Hide optional packages for this guest via Android-x86 startup hooks."""
    (run / "scripts").mkdir(mode=0o700)
    (run / "scripts/99-notice").write_text(
        """# Temporary guest startup, skip optional packages on the virtual lab only.
mkdir -p /android/ow-empty
for pkg in GmsCore GmsCoreSetup Velvet GoogleServicesFramework GoogleLoginService Phonesky GoogleCalendarSyncAdapter GoogleContactsSyncAdapter GoogleBackupTransport GoogleFeedback GoogleOneTimeInitializer GooglePartnerSetup GoogleRestore AnalyticsService Gmail2 Chrome Taskbar; do
  for base in system/app system/priv-app; do
    dir=$base/$pkg
    [ -d "$dir" ] || continue
    mount -o bind /android/ow-empty "$dir" && echo "lab omitted $pkg"
  done
done
""",
        encoding="ascii",
    )
    archive = subprocess.run(
        ["cpio", "--quiet", "-o", "-H", "newc", "--owner=0:0"],
        input=b"scripts/99-notice\n",
        cwd=run,
        stdout=subprocess.PIPE,
        check=True,
    ).stdout
    # Linux loads consecutive compressed cpio archives from one initramfs.
    with (run / "light.img").open("xb") as output:
        output.write((run / "initrd.img").read_bytes())
        output.write(gzip.compress(archive, mtime=0))


def boot():
    """Boot once in the foreground. A second terminal can open Device()."""
    if (
        LAB.resolve() != LAB
        or LAB.stat().st_uid != os.getuid()
        or LAB.stat().st_mode & 0o077
    ):
        raise RuntimeError("Expected private Android lab")
    iso = LAB / "mobile.iso"
    if iso.resolve() != iso or not iso.is_file():
        raise ValueError("Missing local Android-x86 ISO")
    with iso.open("rb") as source:
        key = hashlib.file_digest(source, "sha256").hexdigest()
    if key != "f7eb8fc56f29ad5432335dc054183acf086c539f3990f0b6e9ff58bd6df4604e":
        raise ValueError("Unexpected live ISO")
    tool = "bsdtar"
    local_tool = LAB / "pkg/usr/bin/bsdtar"
    if local_tool.exists():
        if (
            local_tool.resolve() != local_tool
            or not local_tool.is_file()
            or hashlib.sha256(local_tool.read_bytes()).hexdigest()
            != "c6ce871a4a401448b33afde6c4e1a87b4064f98b538ee3ca700bbeb1a53492db"
        ):
            raise ValueError("Unexpected lab copy of bsdtar")
        tool = str(local_tool)
    RUN.mkdir(mode=0o700, exist_ok=False)
    subprocess.run([tool, "-xf", iso, "kernel", "initrd.img"], cwd=RUN, check=True)
    if not FULL:
        _make_ram_overlay(RUN)
    args = [
        "qemu-system-x86_64",
        "-name",
        "ow-notice",
        "-nodefaults",
        "-display",
        "none",
        "-no-reboot",
        "-machine",
        "pc,accel=tcg",
        "-smp",
        "2",
        "-m",
        "2160",
        "-cpu",
        "max",
        "-vga",
        "std",
        "-device",
        "qemu-xhci",
        "-device",
        "usb-tablet",
        "-device",
        "usb-kbd",
        "-serial",
        "unix:serial,server=on,wait=off,logfile=boot.log",
        "-monitor",
        "unix:monitor,server=on,wait=off",
        "-nic",
        "none",
        "-drive",
        "if=ide,file=../mobile.iso,media=cdrom,readonly=on,format=raw",
        "-kernel",
        "kernel",
        "-initrd",
        "initrd.img" if FULL else "light.img",
        "-append",
        "root=/dev/ram0 console=ttyS0 SRC= DATA= SETUPWIZARD=0 nomodeset xforcevesa vga=834",
    ]
    print(
        "Serial and monitor are local to the lab. Wait for Android to boot.", flush=True
    )
    subprocess.run(
        args, cwd=RUN, env={"HOME": str(RUN), "PATH": "/usr/bin:/bin"}, check=True
    )


if __name__ == "__main__":
    boot()
