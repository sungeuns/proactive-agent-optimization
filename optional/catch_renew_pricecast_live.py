"""Measure HTTP bytes on isolated sockets, including flushes, headers and recovery."""

import base64
import json
import socket
import sys
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from socketserver import StreamRequestHandler, ThreadingTCPServer
from threading import Thread

from tools.offerwatch_renew_pricecast_stream import cast, fg, stream

from . import catch_renew_pricecast_cases as p

ns = time.time_ns
need = fg.require


def due(q):
    time.sleep(max(0, q.at / 1000 - time.time()))


class Server(ThreadingTCPServer):
    request_queue_size = 64
    daemon_threads = True


class Seller(StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(6)
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        request = self.rfile.read(512)
        arm, i, end, reset = self.server.routes[request]
        seq = self.server.seq
        q = seq[i]
        if arm == "poll":
            due(q)
            body = fg.payload(q, None if reset else seq[i - 1])
            header = p.head(arm, len(body))
            self.server.sent[(arm, i)] = ns()
            self.wfile.write(header + body)
            return
        self.wfile.write(p.head(arm, None))
        chunks = stream(seq[i:end], arm)
        for index in range(i, end):
            due(seq[index])
            part = next(chunks)
            self.server.sent[(arm, index)] = ns()
            self.wfile.write(part)
        for part in chunks:
            self.wfile.write(part)


def run(case, data, rep):
    with (
        Server(("127.0.0.1", 0), Seller) as server,
        ThreadPoolExecutor(max_workers=6) as pool,
    ):
        port = server.server_address[1]
        start = (ns() // p.MS + 250) * p.MS
        seq = server.seq = p.editions(data, case, start)
        server.sent = {}
        paths = {arm: [] for arm in p.ARMS}
        server.routes = {}
        for a, b in p.spans(case):
            for arm in p.ARMS:
                for i in range(a, b) if arm == "poll" else (a,):
                    key = p.request(arm, i, port)
                    server.routes[key] = (arm, i, i + 1 if arm == "poll" else b, i == a)
                    paths[arm].append(key)

        def buyer(arm):
            entries = []
            prev = None
            for key in paths[arm]:
                _, a, b, reset = server.routes[key]
                if reset:
                    prev = None
                if arm == "poll":
                    due(seq[a])
                begin = ns()
                received = bytearray()
                frames = []
                with socket.create_connection(server.server_address, timeout=6) as s:
                    s.sendall(key)
                    s.shutdown(socket.SHUT_WR)
                    d = zlib.decompressobj(31) if arm.startswith("zip") else None
                    buf = b""
                    header = None
                    index = a
                    while block := s.recv(8192):
                        received.extend(block)
                        need(len(received) < 100000)
                        if arm == "poll":
                            continue
                        if header is None:
                            if b"\r\n\r\n" not in received:
                                continue
                            header, block = bytes(received).split(b"\r\n\r\n", 1)
                            need(header + b"\r\n\r\n" == p.head(arm, None))
                        buf += d.decompress(block) if d else block
                        while b"\n\n" in buf:
                            frame, buf = buf.split(b"\n\n", 1)
                            result = cast.receive(
                                seq[index].market, frame + b"\n\n", prev
                            )
                            done = ns()
                            need(result == seq[index])
                            frames.append([done, result.tag()])
                            prev = result
                            index += 1
                    if arm == "poll":
                        body = bytes(received).split(b"\r\n\r\n", 1)[1]
                        need(bytes(received) == p.head(arm, len(body)) + body)
                        prev = fg.receive(seq[a].market, body, prev)
                        done = ns()
                        need(prev == seq[a])
                        frames.append([done, prev.tag()])
                    else:
                        need(
                            not buf
                            and index == b
                            and (not d or d.eof and not d.unused_data)
                        )
                entries.append(
                    [begin, ns(), base64.b64encode(received).decode(), frames]
                )
            return entries

        thread = Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        arms = p.ARMS[::-1] if rep else p.ARMS
        try:
            answers = dict(zip(arms, pool.map(buyer, arms), strict=True))
        finally:
            server.shutdown()
            thread.join()
        sent = {arm: [server.sent[arm, i] for i in range(p.SIZE)] for arm in arms}
        return {
            "port": port,
            "start": start,
            "case": case,
            "answers": answers,
            "sent": sent,
        }


if __name__ == "__main__":
    need(
        socket.if_nameindex() == [(1, "lo")]
        and not Path("/home").exists()
        and p.ROOT == Path("/lab")
    )
    rep = sys.argv[1] == "repeat"
    data = p.read()
    print(json.dumps([run(case, data, rep) for case in p.CASES[:: (-1 if rep else 1)]]))
