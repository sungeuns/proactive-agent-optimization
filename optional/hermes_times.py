"""Exercise Hermes browser_exec against synthetic HTML in a disconnected sandbox."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

COMMIT = "3158e0779add50282a6fa69e16e4eb2a26a9a623"
HARNESS = "0.1.13"
OUTPUT = Path(__file__).resolve().parents[1] / "results/hermes-times.json"
TOOLS = '''# Inspect the visible text and tag times on local fixtures
import hashlib
import json
from pathlib import Path
rows=[]
frame=cdp("Page.getFrameTree")["frameTree"]["frame"]["id"]
for html in json.loads(Path("/tmp/batch.json").read_text()):
    cdp("Page.setDocumentContent",frameId=frame,html=html)
    row=js("""({
      length:Array.from(document.body.innerText).length,
      text:document.body.innerText,
      time:Array.from(document.querySelectorAll('time[datetime]'),el=>[el.parentElement.innerText,el.getAttribute('datetime')]),
      ld:Array.from(document.querySelectorAll('script[type="application/ld+json"]'),el=>el.textContent)
    })""")
    row["source_sha256"]=hashlib.sha256(html.encode()).hexdigest()
    rows.append(row)
print(json.dumps(rows,ensure_ascii=False))'''


def child():
    import http.client
    import importlib.metadata

    sys.path[:0] = ["/lab/code", "/lab/site"]
    from tools.browser_use_cli import browser_exec, stop_harness_daemons

    if importlib.metadata.version("browser-harness") != HARNESS:
        raise RuntimeError("Wrong browser-harness version")
    os.environ["BU_CDP_URL"] = "http://127.0.0.1:9321"
    chrome = [
        "/lab/headless/chrome-headless-shell",
        "--no-sandbox",
        "--disable-dev-shm-usage",
        "--disable-background-networking",
        "--disable-gpu",
        "--no-first-run",
        "--user-data-dir=/tmp/browser",
        "--remote-debugging-port=9321",
        "about:blank",
    ]
    with subprocess.Popen(
        chrome, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    ) as browser:
        try:
            for _ in range(120):
                conn = http.client.HTTPConnection("127.0.0.1", 9321, timeout=2)
                try:
                    conn.request("GET", "/json/version")
                    version = json.loads(conn.getresponse().read())["Browser"]
                    break
                except OSError:
                    time.sleep(0.05)
                finally:
                    conn.close()
            else:
                raise RuntimeError("Chromium unavailable")
            frames = json.load(sys.stdin)
            batches = []
            for index in range(0, len(frames), 5):
                items = frames[index : index + 5]
                Path("/tmp/batch.json").write_text(json.dumps(items))
                reply = json.loads(browser_exec(TOOLS, timeout_s=60))
                if not reply.get("success") or reply.get("truncated"):
                    raise RuntimeError(str(reply)[:1800])
                result = json.loads(reply["output"])
                if len(result) != len(items):
                    raise RuntimeError("Missing Hermes rows")
                batches += result
            print(json.dumps({"browser": version, "rows": batches}))
        finally:
            stop_harness_daemons()
            browser.terminate()


def _capture(pages):
    """Only call with the fixed local panel. Keep all browser state in a new namespace."""
    base = Path.home() / ".hermes"
    tree = base / "hermes-agent"
    candidates = [
        p
        for p in base.glob(
            "installs/*/environments/*/venv/lib/python3.14/site-packages"
        )
        if (p / f"browser_harness-{HARNESS}.dist-info").is_dir()
    ]
    if not candidates:
        raise RuntimeError("Missing pinned browser-harness in the Hermes installation.")
    site = max(candidates, key=lambda p: p.stat().st_mtime)
    py = (site.parents[2] / "bin/python").resolve().parents[1]
    headless = (
        Path.home()
        / ".cache/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-linux64"
    )
    with tempfile.TemporaryDirectory() as temp:
        dest = Path(temp)
        source = dest / "src"
        source.mkdir()
        with (
            subprocess.Popen(
                ["git", "archive", COMMIT, "*.py", "hermes_cli/process_supervisor.sh"],
                cwd=tree,
                stdout=subprocess.PIPE,
            ) as proc,
            tarfile.open(fileobj=proc.stdout, mode="r|") as tar,
        ):
            for member in tar:
                if (
                    member.isfile()
                    and member.name.endswith((".py", ".sh"))
                    and not member.name.startswith(
                        ("tests/", "scripts/", "skills/", "evals/")
                    )
                ):
                    tar.extract(member, source, filter="data")
        if proc.returncode:
            raise RuntimeError("Missing pinned Hermes sources")
        cmd = [
            "bwrap",
            "--die-with-parent",
            "--unshare-net",
            "--unshare-pid",
            "--unshare-ipc",
            "--ro-bind",
            "/usr",
            "/usr",
            "--symlink",
            "usr/lib",
            "/lib",
            "--symlink",
            "usr/lib64",
            "/lib64",
            "--symlink",
            "usr/bin",
            "/bin",
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--tmpfs",
            "/tmp",
        ]
        for root, target in [
            (py, "python"),
            (source, "code"),
            (site, "site"),
            (headless, "headless"),
            (Path(__file__).resolve(), "run.py"),
        ]:
            cmd += ["--ro-bind", str(root), "/lab/" + target]
        cmd += [
            "--chdir",
            "/tmp",
            "--clearenv",
            "--setenv",
            "HOME",
            "/tmp",
            "--setenv",
            "HERMES_HOME",
            "/tmp/profile",
            "--setenv",
            "PATH",
            "/lab/python/bin:/usr/bin",
            "--setenv",
            "LANG",
            "C.UTF-8",
            "--setenv",
            "PYTHONDONTWRITEBYTECODE",
            "1",
            "--setenv",
            "ANONYMIZED_TELEMETRY",
            "false",
            "--",
            "/lab/python/bin/python3",
            "-IB",
            "/lab/run.py",
        ]
        return json.loads(
            subprocess.check_output(cmd, input=json.dumps(pages).encode(), timeout=150)
        )


def dom(row):
    """Read only the two known structured templates on our synthetic panel."""
    from optional.announcement_panel import PREFIX
    from tools.sale_times import iso, parse_time, unique

    if row["time"] and row["ld"]:
        return None
    stamps = set()
    try:
        for line, stamp in row["time"]:
            if line.startswith("Q" + PREFIX):
                stamps.add(iso(parse_time(stamp)))
        for value in row["ld"]:
            obj = json.loads(value, object_pairs_hook=unique)
            if obj["@type"] == "Offer" and obj["sku"] == "Q":
                stamps.add(iso(parse_time(obj["validFrom"])))
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    return next(iter(stamps)) if len(stamps) == 1 else None


def evaluate(row):
    from optional.announcement_panel import read

    text = row["text"]
    complete = (
        not row.get("truncated", False)
        and row["length"] == len(text)
        and text.rstrip().endswith("가상 예시이며 구매할 수 없습니다.")
    )
    readings = {"strict": None, "broad": None, "dom": None}
    if complete:
        readings.update(strict=read(text), broad=read(text, broad=True), dom=dom(row))
    return dict(row, truncated=not complete, readings=readings)


def payloads(cases):
    """Reserialize the same browser fields separately. This is not a token estimate."""
    from optional.announcement_panel import PREFIX, read

    def size(row, value):
        payload = {"complete": not row["truncated"], "value": value}
        return len(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
        )

    long = [c for c in cases if c["kind"] in ("front", "buried")]
    short = [c for c in cases if c["kind"] not in ("front", "buried")]
    output = {}
    for style, field in (
        ("plain", None),
        ("time", "time"),
        ("markup", "ld"),
        ("stamp", "time"),
    ):
        output[style] = {}
        for name, subset in (("all", cases), ("long", long), ("short", short)):
            rows = [c["results"][style] for c in subset]
            projected = [
                row[field]
                if field
                else "\n".join(
                    line for line in row["text"].splitlines() if PREFIX in line
                )
                for row in rows
            ]
            output[style][name] = {
                "n": len(rows),
                "full": sum(size(row, row["text"]) for row in rows),
                "selected": sum(
                    size(row, value) for row, value in zip(rows, projected, strict=True)
                ),
                "same_reading": sum(
                    not row["truncated"]
                    and row["readings"]["broad"]
                    == (row["readings"]["dom"] if field else read(value, broad=True))
                    for row, value in zip(rows, projected, strict=True)
                ),
            }
    return output


def report(panel, capture):
    from optional.announcement_panel import STYLES

    rows = capture["rows"]
    if len(rows) != len(panel) * len(STYLES):
        raise ValueError("Missing or extra browser rows")
    cases = []
    iterator = iter(rows)
    for case in panel:
        results = {}
        for style in STYLES:
            row = next(iterator)
            if (
                row["source_sha256"]
                != hashlib.sha256(case["pages"][style].encode()).hexdigest()
            ):
                raise ValueError("Unexpected page or ordering")
            results[style] = evaluate(row)
        cases.append(
            {key: case[key] for key in ("id", "kind", "expected")}
            | {"results": results}
        )
    scores = {}
    for style in STYLES:
        data = [(c["expected"], c["results"][style]) for c in cases]
        scores[style] = {"complete": sum(not row["truncated"] for _, row in data)}
        for method in ("strict", "broad", "dom"):
            values = [(expected, row["readings"][method]) for expected, row in data]
            scores[style][method] = {
                "correct": sum(e is not None and e == v for e, v in values),
                "wrong_time": sum(
                    e is not None and v is not None and e != v for e, v in values
                ),
                "false_positive": sum(e is None and v is not None for e, v in values),
            }
    matched = 0
    for c in cases:
        trio = [c["results"][s] for s in ("plain", "time", "markup")]
        if (
            all(not r["truncated"] for r in trio)
            and len({r["text"] for r in trio}) == 1
        ):
            matched += 1
    return {
        "hermes_commit": COMMIT,
        "browser_harness": HARNESS,
        "chrome": capture["browser"],
        # Scope the fixture to the HTML we supplied and the labels we score.
        "fixture_sha256": hashlib.sha256(
            json.dumps(
                [{k: c[k] for k in ("id", "kind", "expected", "pages")} for c in panel],
                sort_keys=True,
            ).encode()
        ).hexdigest(),
        "positives": sum(c["expected"] is not None for c in cases),
        "controls": sum(c["expected"] is None for c in cases),
        "identical_complete_plain_time_markup": matched,
        "serialized_utf8_bytes": payloads(cases),
        "scores": scores,
        "cases": cases,
    }


def main():
    from optional.announcement_panel import STYLES, panel

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Compare a fresh capture with the checked-in results",
    )
    args = parser.parse_args()
    fixtures = panel()
    capture = _capture([case["pages"][s] for case in fixtures for s in STYLES])
    result = report(fixtures, capture)
    print(json.dumps(result["scores"], ensure_ascii=False))
    if any(score["complete"] != len(fixtures) for score in result["scores"].values()):
        raise SystemExit("Partial results. Capture not saved.")
    if not args.check:
        OUTPUT.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    elif result != json.loads(OUTPUT.read_text(encoding="utf-8")):
        raise SystemExit("Live output differs from checked-in capture.")


if __name__ == "__main__":
    if __file__ == "/lab/run.py":
        child()
    else:
        main()
