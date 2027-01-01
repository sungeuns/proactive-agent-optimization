"""Use one Switchboard reader for whole-list and compact subscribers."""

import queue
import threading
from contextlib import contextmanager

from . import offerwatch_renew_compact_codec as codec
from . import offerwatch_renew_switchboard_server as hub


class Fanout(hub.Fanout):
    def __init__(self, directory, fetch, interval, wait, heartbeat):
        def remember():
            self.received = fetch()
            return self.received

        super().__init__(directory, remember, interval, wait, heartbeat)
        self.mode = threading.local()
        self.received = None
        self.previous = None
        self.seq = 0

    @contextmanager
    def subscribe(self):
        # Set mode before the first publisher can observe this subscriber.
        inbox = queue.Queue(maxsize=1)
        inbox.compact = getattr(self.mode, "compact", False)
        inbox.base = None
        with self.lock:
            self.clients.add(inbox)
            self.joined.add(inbox)
            self.lock.notify()
        try:
            yield inbox
        finally:
            with self.lock:
                self.clients.discard(inbox)
                self.joined.discard(inbox)
                self.lock.notify()

    def publish(self, group, packet):
        # The inherited loop validates the entire seller response and checks the
        # change token again before publishing. Only this worker mutates bases.
        if packet == hub.HOLD:
            self.previous = None
            for q in group:
                q.base = None
            super().publish(group, packet)
            return
        now = self.received
        old = self.previous
        if self.seq >= codec.MAX_SEQ or (old is not None and now.at < old.at):
            self.publish(group, hub.HOLD)
            return
        # A read made just for new subscribers must not invalidate other bases.
        joining = all(q.base is None for q in group)
        stable = old is not None and old.items == now.items and old.next == now.next
        base = self.seq
        if not (joining and stable):
            self.seq += 1
        self.previous = now
        whole = patch = None
        for q in group:
            try:
                q.get_nowait()
            except queue.Empty:
                pass
            else:
                # Superseding an unread message breaks the chain. Repair locally
                # with a fresh entire view, never with an unverified earlier price.
                q.base = None
            out = packet
            if q.compact:
                if whole is None:
                    whole = codec.full(self.seq, now)
                out = whole
                if old is not None and q.base == base and self.seq > base:
                    if patch is None:
                        patch = codec.delta(self.seq, now, base, old)
                    if len(patch) < len(whole):
                        out = patch
            q.base = self.seq
            q.put_nowait(out)


class Handler(hub.Handler):
    def do_GET(self):
        compact = self.path == codec.PATH
        self.server.fanout.mode.compact = compact
        if compact:
            self.path = hub.STREAM
        super().do_GET()


@contextmanager
def service(directory, fetch, port=0, interval=300, wait=0.08, heartbeat=2):
    board = Fanout(directory, fetch, interval, wait, heartbeat)
    with hub.Server(port, board) as server:
        server.RequestHandlerClass = Handler
        worker = threading.Thread(target=board.loop, daemon=True)
        serving = threading.Thread(
            target=server.serve_forever, args=(0.05,), daemon=True
        )
        worker.start()
        serving.start()
        try:
            yield server
        finally:
            board.stop.set()
            with board.lock:
                board.lock.notify_all()
            server.shutdown()
            serving.join(timeout=2)
            worker.join(timeout=6)
