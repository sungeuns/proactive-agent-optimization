"""Disposable authenticated IPv4 loopback Mosquitto. Optional paho-mqtt 2.1.0."""

import secrets
import shutil
import socket
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace

import paho.mqtt.client as mqtt

from tools.mqtt_watch import check

HOST = "127.0.0.1"
PREFIX = "offerwatch/demo/"
ITEM = PREFIX + "LAMP"
LIVE = PREFIX + "updates/LAMP"
LAST = PREFIX + "latest"


@contextmanager
def broker():
    """A fresh private password file for each trial. No configurable remote host."""
    tools = [shutil.which(name) for name in ("mosquitto", "mosquitto_passwd")]
    check(all(tools))
    with TemporaryDirectory(prefix="ow-broker-") as name:
        base = Path(name)
        credentials = {role: secrets.token_hex(16) for role in ("seller", "reader")}
        users = base / "users"
        users.write_text("".join(f"{r}:{s}\n" for r, s in credentials.items()))
        users.chmod(0o600)
        subprocess.run([tools[1], "-U", str(users)], check=True, cwd=base, timeout=10)
        acl = base / "rules"
        acl.write_text(
            f"user seller\ntopic write {PREFIX}#\nuser reader\ntopic read {PREFIX}#\n"
        )
        with socket.socket() as sock:
            sock.bind((HOST, 0))
            port = sock.getsockname()[1]
        cfg = base / "local.conf"
        cfg.write_text(
            f"listener {port} {HOST}\nallow_anonymous false\npassword_file {users}\nacl_file {acl}\npersistence false\nlog_type error\n"
        )
        with subprocess.Popen(
            [tools[0], "-c", str(cfg)], cwd=base, stdin=subprocess.DEVNULL
        ) as proc:
            try:
                for _ in range(200):
                    check(proc.poll() is None)
                    try:
                        with socket.create_connection((HOST, port), timeout=0.2):
                            break
                    except OSError:
                        time.sleep(0.01)
                else:
                    raise TimeoutError("broker startup")
                yield SimpleNamespace(port=port, credentials=credentials)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()


class Count(mqtt.Client):
    """Count actual TCP payloads in both directions, including control frames."""

    sent = 0
    received = 0

    def _sock_recv(self, n):
        chunk = super()._sock_recv(n)
        self.received += len(chunk)
        return chunk

    def _sock_send(self, data):
        n = super()._sock_send(data)
        self.sent += n
        return n


class Link:
    def __init__(
        self, site, name, topic=None, *, session="clean", seller=False, ms=None
    ):
        check(session in ("clean", "save", "return"))
        self.topic = topic
        self.ms = ms or (lambda: time.time_ns() // 1_000_000)
        self.messages = []
        self.start = self.ms()
        self.signal = Event()
        self.ready = Event()
        self.reason = None
        self.finished = Event()
        self.resumed = None
        self.pub = []
        role = "seller" if seller else "reader"
        c = self.client = Count(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=name,
            protocol=mqtt.MQTTv5,
            reconnect_on_failure=False,
        )
        c.username_pw_set(role, site.credentials[role])

        def hello(client, userdata, flags, reason, props):
            self.reason = reason.value
            self.resumed = flags.session_present
            if self.reason == 0 and topic and session != "return":
                self.sub_code = client.subscribe(topic, 1)[0]
            else:
                self.ready.set()

        def subscribed(client, userdata, mid, reasons, props):
            self.reason = 0 if [r.value for r in reasons] == [1] else -1
            self.ready.set()

        def message(client, userdata, msg):
            self.messages.append(
                (self.ms(), msg.topic, bytes(msg.payload), int(msg.retain), msg.qos)
            )
            self.signal.set()

        def published(client, userdata, mid, reason, props):
            self.pub.append(reason.value)

        c.on_connect = hello
        c.on_subscribe = subscribed
        c.on_message = message
        c.on_publish = published
        c.on_disconnect = lambda *_: self.finished.set()
        opts = mqtt.Properties(mqtt.PacketTypes.CONNECT)
        opts.SessionExpiryInterval = 60 if session == "save" else 0
        c.connect(
            HOST,
            site.port,
            keepalive=30,
            clean_start=session != "return",
            properties=opts,
        )
        c.loop_start()
        if (
            not self.ready.wait(8)
            or self.reason
            or self.resumed != (session == "return")
        ):
            self.close()
            raise RuntimeError(
                f"broker grant failed {name} {session} code={self.reason} present={self.resumed}"
            )
        self.opened = self.ms()

    def send(self, topic, body, retain, *, denied=False):
        rc = self.client.publish(topic, body, qos=1, retain=retain)
        rc.wait_for_publish(timeout=3)
        check(rc.is_published())
        code = self.pub[-1]
        check(code == 135 if denied else code in (0, 16))
        return code

    def close(self):
        if not self.finished.is_set():
            self.client.disconnect()
            self.finished.wait(2)
        self.client.loop_stop()
        # Paho 2.1 uses a private socket pair per loop. Release it before
        # the next cohort so collection timing cannot affect the next run.
        self.client._reset_sockets()
        check(self.finished.is_set())
        self.end = self.ms()

    def stats(self):
        return [
            self.start,
            self.opened,
            self.end,
            self.client.sent,
            self.client.received,
            int(self.resumed),
        ]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
