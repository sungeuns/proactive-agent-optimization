"""A private loopback-only SMTP/IMAP GreenMail fixture. No external delivery."""

import hashlib
import imaplib
import secrets
import select
import shutil
import subprocess
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "optional"
JAR = ROOT / "artifacts/inbox/greenmail-standalone-2.1.18.jar"
PIN = "8f019f365616fd530a0ca68460a29bd65df646301f89ac4b762981813f0d1387"
HOST = "127.0.0.1"


@dataclass(frozen=True)
class Box:
    smtp: int
    imap: int
    _tokens: tuple = field(repr=False)

    def __post_init__(self):
        if self.smtp == self.imap or not all(
            1024 <= p <= 65535 for p in (self.smtp, self.imap)
        ):
            raise ValueError("Expected two dynamic unprivileged ports")

    def connect(self, index):
        if type(index) is not int or not 0 <= index < len(self._tokens):
            raise ValueError("Expected a provisioned synthetic account")
        conn = imaplib.IMAP4(HOST, self.imap, timeout=10)
        try:
            conn.login(f"buyer{index}@example.invalid", self._tokens[index])
            if "IDLE" not in conn.capabilities:
                raise RuntimeError("Missing IMAP IDLE")
            return conn
        except Exception:
            conn.shutdown()
            raise


@contextmanager
def lab(accounts=2):
    if type(accounts) is not int or accounts not in (2, 8):
        raise ValueError("Expected two or eight private mailboxes")
    java = shutil.which("java")
    if (
        not java
        or not JAR.is_file()
        or hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN
    ):
        raise RuntimeError(
            "Expected Java and pinned GreenMail dependency in artifacts/inbox"
        )
    tokens = tuple(secrets.token_hex(24) for _ in range(accounts))
    with TemporaryDirectory(prefix="ow-inbox-") as work:
        proc = subprocess.Popen(
            [
                java,
                "-Xmx192m",
                "-Djava.net.preferIPv4Stack=true",
                "-Djava.awt.headless=true",
                f"-Duser.home={work}",
                f"-Djava.io.tmpdir={work}",
                "-cp",
                str(JAR),
                str(HERE / "InboxLab.java"),
                str(accounts),
            ],
            env={"HOME": work, "LANG": "C.UTF-8", "TZ": "UTC"},
            cwd=work,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        try:
            proc.stdin.write(("".join(t + "\n" for t in tokens)).encode("ascii"))
            proc.stdin.flush()
            if not select.select([proc.stdout], [], [], 20)[0]:
                raise RuntimeError("Test inbox startup timed out")
            ports = proc.stdout.readline(40).split()
            if len(ports) != 2 or not all(p.isdigit() for p in ports):
                raise RuntimeError("GreenMail failed to start")
            yield Box(int(ports[0]), int(ports[1]), tokens)
        finally:
            proc.stdin.close()
            proc.stdout.close()
            try:
                proc.wait(timeout=6)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
