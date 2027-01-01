"""Frozen trials and literal HTTP headers on the private loopback device hop."""

from .catch_renew_wave_cases import FACES, SKUS

METHODS = ("alone", "shared", "keyed", "local", "ttl", "proof")
SIZES = {
    "one": 1,
    "four": 4,
    "sixteen": 16,
    "burst": 64,
    "split": 64,
    "spread": 64,
    "quiet": 64,
    "silent": 64,
    "lost": 64,
}
CORE = METHODS[:4]


def matrix(reverse):
    trials = []
    for scene in SIZES:
        methods = METHODS if scene == "burst" else CORE
        if scene in ("silent", "quiet"):
            methods = ("shared", "local", "ttl", "proof")
        if scene == "lost":
            methods = ("shared", "keyed", "local")
        if scene == "spread":
            methods = (*CORE, "ttl", "proof")
        trials.extend((scene, m) for m in methods)
    return trials[::-1] if reverse else trials


def request(base):
    return (
        f"GET /public/04524/G1/{base} HTTP/1.1\r\nHost: localhost\r\nAccept-Encoding: gzip\r\nConnection: close\r\n\r\n"
    ).encode()


def headers(size):
    return (
        f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Encoding: gzip\r\nCache-Control: no-store\r\nContent-Length: {size}\r\nConnection: close\r\n\r\n"
    ).encode()


def focus(i):
    return FACES[i] if i < len(FACES) else SKUS[i]


def start_id(i, scene):
    return 1 + i // 16 if scene == "split" else 1


def stages(scene, final):
    n = SIZES[scene]
    step = 16 if scene == ("spread" if final else "split") else n
    return [list(range(k, k + step)) for k in range(0, n, step)]


def fmt(i, rep):
    return ("html", "json")[(i + int(rep)) % 2]
