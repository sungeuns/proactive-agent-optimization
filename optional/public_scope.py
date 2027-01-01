"""Local synthetic same-URL variants. Separate representation errors from stale timing."""

import argparse
import hashlib
import json
import shutil
import threading
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .woo.fresh_origin import process, rpc

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results/public-scope.json"
FRESH = "public, max-age=120"
PRIVATE = "private, max-age=120"
# Only laboratory selectors, no real sessions or external service.
REGION = "X-Lab-Market"
RULES = {
    "same": (None, None, FRESH),
    "region": (REGION, REGION, FRESH),
    "language": ("Accept-Language", "Accept-Language", FRESH),
    "currency": ("X-Lab-Currency", "X-Lab-Currency", FRESH),
    "format": ("Accept", "Accept", FRESH),
    "missing": (REGION, None, FRESH),
    "wildcard": (REGION, "*", FRESH),
    "no_store": (REGION, REGION, "no-store"),
    "no_cache": (REGION, REGION, "public, no-cache"),
    "private": (REGION, REGION, PRIVATE),
    "authorization": ("Authorization", None, PRIVATE),
    "cookie": ("Cookie", None, PRIVATE),
    "set_cookie": (REGION, REGION, FRESH),
}
HEADERS = {
    REGION: ("KR", "JP"),
    "Accept-Language": ("ko", "ja"),
    "X-Lab-Currency": ("KRW", "JPY"),
    "Accept": ("text/html", "text/markdown"),
    "Authorization": ("Example A", "Example B"),
    "Cookie": ("lab=a", "lab=b"),
}
MODES = (
    "fresh",
    "url",
    "scope",
    "validate",
    "cohort",
    "one_browser",
    "separate",
    "separate_validate",
)
ORDER = (0, 1, 2, 3, 3, 2, 1, 0, 0, 1, 2, 3)


def material(kind, variant, rev):
    # Format is a pure representation difference, all other selectors
    # except 'same' shift the public start by one hour in this experiment.
    selector = RULES[kind][0]
    scope = "all" if not selector else HEADERS[selector][variant]
    if selector in ("Cookie", "Authorization"):
        scope = ("group-1", "group-2")[variant]
    hour = 9 + (variant if kind != "format" else 0) - rev * 3
    line = f"Q | {scope} | 2032-01-02T{hour:02d}:00:00Z"
    if kind == "format" and variant:
        return ("text/markdown", "# Sale\n\n" + line + "\n")
    return ("text/html", "<!doctype html><p>" + line + "</p>")


def tag(body):
    return '"' + hashlib.sha256(body.encode()).hexdigest() + '"'


def selector(kind, person):
    dim = RULES[kind][0]
    return {dim: HEADERS[dim][person % 2]} if dim else {}


class Fixture(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def log_message(self, *_):
        pass

    def do_GET(self):
        server = self.server
        if self.headers["Host"] != f"127.0.0.1:{server.server_port}":
            self.send_error(404)
            return
        if self.path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", "0")
            self.send_header(
                "Content-Security-Policy", "default-src 'none'; connect-src 'self'"
            )
            self.end_headers()
            return
        kind = self.path.removeprefix("/")
        if kind not in RULES:
            self.send_error(404)
            return
        dim, vary, cc = RULES[kind]
        variant = HEADERS[dim].index(self.headers.get(dim)) if dim else 0
        rev = server.revision
        mime, body = material(kind, variant, rev)
        etag = tag(body)
        code = 304 if self.headers.get("If-None-Match") == etag else 200
        server.log.append([variant, rev, code])
        self.send_response(code)
        self.send_header("Cache-Control", cc)
        self.send_header("ETag", etag)
        if vary:
            self.send_header("Vary", vary)
        if kind == "set_cookie":
            self.send_header(
                "Set-Cookie", "lab_seen=1; Path=/set_cookie; SameSite=Strict"
            )
        self.send_header("Content-Type", mime)
        if code == 200:
            self.send_header("Content-Length", str(len(body.encode())))
        self.end_headers()
        if code == 200:
            self.wfile.write(body.encode())


def shared(kind, headers, response):
    # A closed lab allowlist. A Vary header alone does not prove public scope.
    dim = RULES[kind][0]
    return (
        "Cookie" not in headers
        and "Authorization" not in headers
        and not response.getheader("Set-Cookie")
        and response.getheader("Cache-Control") in (FRESH, "public, no-cache")
        and response.getheader("Vary") == dim
        and (
            dim is None
            or dim in (REGION, "Accept", "Accept-Language", "X-Lab-Currency")
        )
    )


def read(port, mode, kind, person, cache, batch):
    headers = selector(kind, person)
    # Known synthetic scope. TTL exceeds the complete phase sequence.
    key = (kind,) if mode == "url" else (kind, tuple(headers.items()))
    prior = cache.get(key)
    if prior:
        if mode in ("url", "scope") or (
            mode == "cohort" and prior[2] == batch and prior[3]
        ):
            return prior[1]
        headers["If-None-Match"] = prior[0]
    conn = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", "/" + kind, headers=headers)
        response = conn.getresponse()
        body = response.read().decode()
        if response.status == 304 and prior and not body:
            if response.getheader("ETag") != prior[0] or not shared(
                kind, headers, response
            ):
                raise ValueError("Unexpected 304")
            cache[key] = (
                prior[0],
                prior[1],
                batch,
                response.getheader("Cache-Control") == FRESH,
            )
            return prior[1]
        if response.status != 200 or response.getheader("ETag") != tag(body):
            raise ValueError("Unexpected body")
        result = (response.getheader("Content-Type"), body)
        public = response.getheader("Cache-Control") == FRESH
        allowed = (
            mode == "url"
            and public
            and "Cookie" not in headers
            and "Authorization" not in headers
        ) or (
            mode in ("scope", "validate", "cohort")
            and (public or mode in ("validate", "cohort"))
            and shared(kind, headers, response)
        )
        if allowed:
            cache[key] = (tag(body), result, batch, public)
        return result
    finally:
        conn.close()


@contextmanager
def local():
    with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
        server.log = []
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.05}
        )
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join(timeout=3)


def collect():
    with (
        local() as origin,
        process(
            [shutil.which("node"), "optional/public_scope.cjs", str(origin.server_port)]
        ) as browser,
    ):
        version = json.loads(browser.stdout.readline())
        rows = {}
        for mode in MODES:
            cache = {}
            rows[mode] = {}
            for kind in RULES:
                rows[mode][kind] = trace = []
                for n, person in enumerate(ORDER):
                    origin.revision = int(n >= 8)
                    origin.log.clear()
                    if mode in ("one_browser", "separate", "separate_validate"):
                        h = selector(kind, person)
                        cookie = h.pop("Cookie", None)
                        payload = {
                            "slot": 0
                            if mode == "one_browser"
                            else person + (5 if mode == "separate_validate" else 1),
                            "fresh": mode == "separate_validate",
                            "path": "/" + kind,
                            "headers": h,
                            "cookie": cookie[-1] if cookie else None,
                        }
                        pair = tuple(rpc(browser, payload))
                    else:
                        pair = read(
                            origin.server_port, mode, kind, person, cache, n // 4
                        )
                    variants = 2 if RULES[kind][0] else 1
                    (observed,) = [
                        (v, rev)
                        for v in range(variants)
                        for rev in (0, 1)
                        if material(kind, v, rev) == pair
                    ]
                    if len(origin.log) > 1:
                        raise ValueError("Unexpected retries")
                    trace.append([*observed, origin.log[0] if origin.log else None])
        return {"chromium": version, "order": list(ORDER), "traces": rows}


def summarize(data):
    """Reconstruct each target from the input and check browser/server observations."""
    if data["order"] != list(ORDER) or set(data["traces"]) != set(MODES):
        raise ValueError("Reader order changed")
    summary = {}
    for mode, paths in data["traces"].items():
        if set(paths) != set(RULES):
            raise ValueError("Missing path")
        get = unchanged = wrong_scope = old = wrong_time = wrong = bytes_in = 0
        for kind, trace in paths.items():
            seen = set()
            for n, (person, (variant, rev, network)) in enumerate(
                zip(ORDER, trace, strict=True)
            ):
                context = person if mode in ("separate", "separate_validate") else 0
                requested = person % 2 if RULES[kind][0] else 0
                current = int(n >= 8)
                ident = (context, variant, rev)
                if network is not None:
                    if network not in (
                        [requested, current, 200],
                        [requested, current, 304],
                    ) or (requested, current) != (variant, rev):
                        raise ValueError("Response differs from the requested fixture")
                    get += 1
                    if network[-1] == 200:
                        seen.add(ident)
                        bytes_in += len(material(kind, variant, rev)[1].encode())
                    else:
                        unchanged += 1
                if ident not in seen:
                    raise ValueError("Used an unobserved document")
                mismatch = variant != requested
                stale = rev != current
                wrong_scope += mismatch
                old += stale
                wrong += mismatch or stale
                wrong_time += stale or (mismatch and kind != "format")
        summary[mode] = {
            "get": get,
            "304": unchanged,
            "bytes": bytes_in,
            "wrong_scope": wrong_scope,
            "older_revision": old,
            "wrong_start": wrong_time,
            "wrong_either": wrong,
        }
    return summary


def verify(data):
    if data.get("summary") != summarize(data):
        raise ValueError("Stored metrics differ from observed traces")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--save", action="store_true")
    action.add_argument("--check", action="store_true")
    action.add_argument("--browser-check", action="store_true")
    args = parser.parse_args()
    if args.save:
        data = collect()
        data["summary"] = summarize(data)
        REPORT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    else:
        data = json.loads(REPORT.read_bytes())
        verify(data)
        if args.browser_check:
            observed = collect()
            if data != observed | {"summary": summarize(observed)}:
                raise ValueError("Live browser observations changed")
    print(json.dumps(data["summary"]))


if __name__ == "__main__":
    main()
