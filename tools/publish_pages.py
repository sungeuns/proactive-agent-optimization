"""Check locally by default. Enable Pages only for a published public main commit."""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from http.client import HTTPException, HTTPSConnection
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile

if __package__:
    from . import offerwatch_profile, offerwatch_push, offerwatch_sdk
else:
    import offerwatch_profile
    import offerwatch_push
    import offerwatch_sdk

ROOT = Path(__file__).resolve().parents[1]
OWNER = "sungeuns"
NAME = "proactive-agent-optimization"
REPO = f"{OWNER}/{NAME}"
API = f"repos/{REPO}"
PAGES = API + "/pages"
MAIN = API + "/git/ref/heads/main"
REMOTE = f"https://github.com/{REPO}.git"
HOST = f"{OWNER}.github.io"
SITE = f"https://{HOST}/{NAME}/"
SOURCE = {"branch": "main", "path": "/docs"}
KIT = "OfferWatch-Launchpad.zip"
WOO = "offerwatch-launchpad-woo.zip"
FILES = (
    "index.html",
    "lab.html",
    f"downloads/{KIT}",
    f"downloads/{WOO}",
    "site.css",
    "engine.js",
    "panels.js",
    "page.js",
    "home.css",
    "caret.svg",
    "home.js",
    "bindings.js",
    "headset.svg",
    "pulse.svg",
    "downloads/guide.ko.md",
    "renew-sift.ko.html",
    "renew-sift.js",
    "renew-sift.css",
    "downloads/OfferWatch-Sift.zip",
    "downloads/offerwatch-sift-skill.zip",
    "renew-margin.ko.html",
    "renew-margin.js",
    "renew-margin.css",
    "downloads/offerwatch_margin.py",
    "renew-correct.ko.html",
    "renew-correct.css",
    "renew-correct.js",
    "renew-correct-records.js",
    "downloads/offerwatch_clear.py",
    "renew-fold.ko.html",
    "renew-fold.css",
    "renew-fold.js",
    "downloads/OfferWatch-Fold.zip",
    "renew-proof.js",
    "renew-proof-records.js",
    "renew-proof.css",
    "downloads/offerwatch_proof.py",
    "markup.ko.html",
    "markup.css",
    "markup.js",
    "markup-rate.js",
    "markup-live.js",
    "markup-channel.ko.html",
    "markup-channel.css",
    "markup-channel.js",
    "markup-channel-data.js",
    "markup-shape.ko.html",
    "markup-shape.css",
    "markup-shape.js",
    "markup-shape-data.js",
    "markup-theme.css",
    "markup-theme.js",
    "markup-theme-data.js",
    "markup-wire.css",
    "markup-wire.js",
    "markup-wire-data.js",
    "markup-origin.ko.html",
    "markup-origin.css",
    "markup-origin.js",
    "markup-origin-data.js",
    "markup-flight.ko.html",
    "markup-flight.css",
    "markup-flight.js",
    "markup-flight-data.js",
    "markup-flight-arrivals.js",
    "markup-queue.css",
    "markup-queue.js",
    "markup-queue-data.js",
    "downloads/offerwatch_flight.js",
    "markup-trial.js",
    "downloads/offerwatch_compare.js",
    "downloads/offerwatch_rate.py",
    *offerwatch_profile.PAGES,
    *offerwatch_sdk.PAGES,
    *offerwatch_push.PAGES,
    "push.html",
    "push.css",
    "push.js",
    "push.openapi.json",
    "sdk.html",
    "sdk.js",
    "sdk.css",
)
CONFIG = {"source": SOURCE, "build_type": "legacy"}


class PublishError(Exception):
    """Do not echo secrets, remote URLs from configuration, or response bodies."""


class Temporary(PublishError):
    """Retry only read-only deployment status checks."""


def require(ok, message):
    if not ok:
        raise PublishError(message)


def run(*args, data=None, timeout=60):
    try:
        return subprocess.run(
            args,
            input=data,
            cwd=ROOT,
            capture_output=True,
            check=False,
            timeout=timeout,
            env={
                **os.environ,
                "GH_HOST": "github.com",
                "GH_PROMPT_DISABLED": "1",
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_OPTIONAL_LOCKS": "0",
                "GIT_NO_REPLACE_OBJECTS": "1",
                "GIT_NO_LAZY_FETCH": "1",
            },
        )
    except FileNotFoundError as error:
        raise PublishError(f"Install {args[0]} first.") from error
    except subprocess.TimeoutExpired as error:
        raise Temporary(
            f"{args[0]} timed out. Check the remote before retrying."
        ) from error


def git(*args):
    result = run("git", *args)
    require(
        result.returncode == 0,
        "Local Git check failed. Inspect the checkout and main branch.",
    )
    return result.stdout


def api(path, body=None, *, missing=False):
    require(
        body is None or (path == PAGES and body == CONFIG),
        "Only the fixed Pages source may be configured.",
    )
    method = "GET" if body is None else "POST"
    response = run(
        "gh",
        "api",
        "--hostname",
        "github.com",
        "--include",
        "--method",
        method,
        path,
        *(("--input", "-") if body is not None else ()),
        data=None if body is None else json.dumps(body).encode(),
    )
    head, _, data = response.stdout.replace(b"\r\n", b"\n").partition(b"\n\n")
    match = re.match(rb"HTTP/\S+ (\d{3})\b", head)
    status = int(match[1]) if match else 0
    if (
        missing
        and path in (PAGES, PAGES + "/builds/latest")
        and status == 404
        and method == "GET"
    ):
        return None
    if status in (429, 500, 502, 503, 504):
        raise Temporary(f"GitHub returned HTTP {status}.")
    require(
        response.returncode == 0 and status == (200 if method == "GET" else 201),
        f"GitHub {method} {path} failed (HTTP {status or 'unknown'}). Check gh auth status and permissions.",
    )
    try:
        obj = json.loads(data)
    except ValueError as error:
        raise PublishError("Invalid GitHub response.") from error
    require(isinstance(obj, dict), "Unexpected GitHub response.")
    return obj


def check_origin():
    # Refuse ambiguous local targets even though publication never changes Git.
    entries = run("git", "config", "-z", "--get-regexp", r"^url\..*\.(push)?insteadof$")
    require(entries.returncode in (0, 1), "Cannot inspect Git URL configuration.")
    for entry in entries.stdout.split(b"\0"):
        if entry:
            _, _, prefix = entry.partition(b"\n")
            require(
                not REMOTE.encode().startswith(prefix),
                "Git rewrites the publication URL.",
            )
    if b"origin" not in git("remote").splitlines():
        return False
    for flag in ((), ("--push",)):
        urls = git("remote", "get-url", *flag, "--all", "origin").decode().splitlines()
        require(
            len(urls) == 1
            and urls[0].removesuffix(".git")
            in (
                REMOTE.removesuffix(".git"),
                f"git@github.com:{REPO}",
                f"ssh://git@github.com/{REPO}",
            ),
            "Existing origin points elsewhere. It will not be changed.",
        )
    return True


def documents():
    folder = ROOT / "docs"
    offerwatch_profile.verify(folder)
    offerwatch_sdk.verify(folder)
    offerwatch_push.verify(folder)
    require(not (folder / "CNAME").exists(), "Custom domain detected.")
    for rel in (*FILES, ".nojekyll"):
        path = folder / rel
        require(
            path.resolve() == path and path.is_file(),
            f"Missing or indirect docs/{rel}.",
        )
    files = {s: (folder / s).read_bytes() for s in FILES}
    require(all(files.values()), "Empty Pages file.")
    for rel in (path for path in FILES if path.endswith(".html")):
        require(
            b"<html" in files[rel].lower() and b"connect-src 'none'" in files[rel],
            f"Check docs/{rel}.",
        )
    with (
        ZipFile(BytesIO(files[FILES[2]])) as app,
        ZipFile(BytesIO(files[FILES[3]])) as woo,
    ):
        require(
            app.testzip() is None
            and woo.testzip() is None
            and "__main__.py" in app.namelist()
            and woo.namelist() == ["offerwatch-bulletin/offerwatch-bulletin.php"]
            and WOO in app.namelist()
            and app.read(WOO) == files[FILES[3]],
            "Check Launchpad ZIP files.",
        )
    with ZipFile(BytesIO(files["downloads/OfferWatch-Sift.zip"])) as demo:
        require(
            demo.testzip() is None
            and {
                "__main__.py",
                "tools/samples.json",
                "tools/offerwatch_renew_sift_demo.py",
            }.issubset(demo.namelist()),
            "Check the Sift replay download.",
        )
    with ZipFile(BytesIO(files["downloads/OfferWatch-Fold.zip"])) as fold:
        require(
            fold.testzip() is None
            and {
                "__main__.py",
                "tools/offerwatch_renew_fold.py",
                "docs/downloads/offerwatch_clear.py",
            }.issubset(fold.namelist())
            and fold.read("docs/downloads/offerwatch_clear.py")
            == files["downloads/offerwatch_clear.py"]
            and fold.read("tools/offerwatch_renew_fold.py")
            == (ROOT / "tools/offerwatch_renew_fold.py").read_bytes(),
            "Check the Fold recovery download.",
        )
    with ZipFile(BytesIO(files["downloads/offerwatch-sift-skill.zip"])) as skill:
        require(
            skill.testzip() is None
            and sorted(skill.namelist())
            == ["offerwatch-sift/OfferWatch-Sift.zip", "offerwatch-sift/SKILL.md"]
            and skill.read("offerwatch-sift/OfferWatch-Sift.zip")
            == files["downloads/OfferWatch-Sift.zip"],
            "Check the OpenClaw Sift replay skill.",
        )
    return files


def local(publish):
    require(
        git("symbolic-ref", "--short", "HEAD").strip() == b"main",
        "Check out main first.",
    )
    check_origin()
    sha = git("rev-parse", "--verify", "HEAD").decode().strip()
    require(
        re.fullmatch("[0-9a-f]{40}", sha), "Expected a GitHub-compatible commit SHA."
    )
    dirty = bool(git("status", "--porcelain", "--untracked-files=normal"))
    if dirty and publish:
        raise PublishError("Review and commit all changes before publishing.")
    files = documents()
    if dirty:
        print("Preview only. Uncommitted files prevent publication.")
    else:
        tree = git("ls-tree", "-r", "-z", sha)
        names = set()
        for entry in tree.split(b"\0"):
            if not entry:
                continue
            meta, _, path = entry.partition(b"\t")
            require(
                meta.startswith(b"100")
                and not path.startswith((b"private/", b"artifacts/")),
                "Review tracked private files, links or submodules.",
            )
            names.add(path)
        require(b"docs/.nojekyll" in names, "Track docs/.nojekyll.")
        for rel, expected in files.items():
            require(
                git("show", sha + ":docs/" + rel) == expected,
                "Local site differs from committed files.",
            )
    return sha, files


def public_repo():
    repo = api(API)
    require(
        isinstance(repo, dict)
        and repo.get("full_name") == REPO
        and repo.get("private") is False
        and repo.get("visibility") == "public"
        and repo.get("default_branch") == "main"
        and type(repo.get("has_pages")) is bool
        and not any(repo.get(k) for k in ("fork", "archived", "disabled")),
        "Expected the existing public repository on main. Visibility will not be changed.",
    )
    return repo


def remote_tip():
    head = api(MAIN)
    obj = head.get("object")
    require(
        head.get("ref") == "refs/heads/main"
        and isinstance(obj, dict)
        and obj.get("type") == "commit"
        and isinstance(obj.get("sha"), str)
        and re.fullmatch("[a-f0-9]{40}", obj["sha"]),
        "Cannot verify remote main. Push the reviewed commit separately.",
    )
    return obj["sha"]


def verify_site(site):
    require(
        isinstance(site, dict)
        and site.get("source") == SOURCE
        and not site.get("cname")
        and site.get("build_type") in (None, "legacy")
        and site.get("public") is True
        and site.get("html_url") in (SITE, SITE.rstrip("/")),
        "Unexpected Pages configuration. Existing settings will not be overwritten.",
    )


def visible(sha, files):
    for rel, expected in files.items():
        url = f"/{NAME}/" + ("" if rel == "index.html" else rel) + "?revision=" + sha
        connection = HTTPSConnection(HOST, timeout=12)
        try:
            connection.request(
                "GET",
                url,
                headers={"Cache-Control": "no-cache", "Accept-Encoding": "identity"},
            )
            response = connection.getresponse()
            if response.status != 200 or response.read(len(expected) + 1) != expected:
                return False
        except (OSError, HTTPException):
            return False
        finally:
            connection.close()
    return True


def wait_for_site(sha, files, attempts=41):
    for index in range(attempts):
        if index:
            time.sleep(15)
        try:
            build = api(PAGES + "/builds/latest", missing=True)
            if not build or build.get("commit") != sha:
                continue
            require(
                build.get("status") != "errored",
                "Pages build failed. Inspect the build log.",
            )
            if build.get("status") != "built":
                continue
            site = api(PAGES, missing=True)
            if not site:
                continue
            verify_site(site)
            if site.get("status") != "built":
                continue
            if not visible(sha, files):
                continue
        except Temporary:
            continue
        require(public_repo()["has_pages"], "Pages disabled during publication.")
        require(remote_tip() == sha, "Remote main changed during publication.")
        return
    raise PublishError("Pages not verified yet. Check the build, then rerun --publish.")


def publish(sha, files):
    account = api("user")
    require(account.get("login") == OWNER, "Unexpected gh account. No changes made.")
    repo = public_repo()
    require(
        remote_tip() == sha,
        "Remote main differs from HEAD. Push the reviewed commit separately.",
    )
    print(f"Verified https://github.com/{REPO}/commit/{sha}", flush=True)
    if repo["has_pages"]:
        verify_site(api(PAGES))
    else:
        # Only the Pages endpoint is writable. No repository, visibility or Git writes.
        verify_site(api(PAGES, CONFIG))
    wait_for_site(sha, files)
    print(f"Verified {SITE} at {sha} including the 0.2 kit and {len(files)} files.")


def main(args=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--check", action="store_true", help="offline local checks only (default)"
    )
    group.add_argument(
        "--publish",
        action="store_true",
        help=f"enable Pages on the existing public repository {REPO}",
    )
    options = parser.parse_args(args)
    try:
        sha, files = local(options.publish)
        if options.publish:
            publish(sha, files)
        else:
            print(f"Local check only. Target {REPO} main /docs. HEAD {sha}")
        return 0
    except (OSError, ValueError, PublishError, BadZipFile) as exc:
        print(
            str(exc)
            if isinstance(exc, PublishError)
            else "Check local files and archive format.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
