"""Loopback only, with no redirects, cookies, remote requests or WordPress writes."""

import http.client
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from . import catch_renew_firstgrid_bytes as lab


class Serve(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        lab.need(self.path == "/list" and not self.headers.get("Cookie"))
        coding = self.headers.get("Accept-Encoding")
        lab.need(coding in ("identity", "gzip"))
        wire = lab.payload(self.server.text.encode(), coding)
        self.send_response(200)
        self.send_header("Content-Encoding", coding)
        self.send_header("Content-Length", str(len(wire)))
        self.end_headers()
        self.wfile.write(wire)


def run():
    lab.need(Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")])
    frames = []
    with HTTPServer(("127.0.0.1", 0), Serve) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            for t, name, text, coding in lab.bodies():
                server.text = text
                c = http.client.HTTPConnection(
                    "127.0.0.1", server.server_port, timeout=3
                )
                try:
                    c.request("GET", "/list", headers={"Accept-Encoding": coding})
                    reply = c.getresponse()
                    wire = reply.read(max(lab.SLABS) + 1)
                    lab.need(
                        reply.status == 200
                        and reply.getheader("Content-Encoding") == coding
                    )
                    lab.need(
                        len(wire)
                        == int(reply.getheader("Content-Length"))
                        <= max(lab.SLABS)
                    )
                    frames.append(lab.observation(t, name, coding, wire))
                finally:
                    c.close()
        finally:
            server.shutdown()
            worker.join(timeout=2)
    print(json.dumps({"sources": lab.sources(), "http": frames}, separators=(",", ":")))


if __name__ == "__main__":
    run()
