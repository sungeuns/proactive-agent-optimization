"""Static discovery and local link checks. No network requests."""

import argparse
import hashlib
import json
import posixpath
import re
import zipfile
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from tools.pilot_archive import current_pilot

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "results/launch-paths-before.json"
ENTRIES = ("docs/index.html", "README.md", "README.ko.md", "START.ko.md")
LINK = re.compile(r"\[[^\]\n]*\]\(([^)\n]+)\)")
PATH = re.compile(
    r"(?<![\w/.-])(?:docs/[a-zA-Z0-9._/-]+\.html(?:#[a-zA-Z0-9_-]+)?|pilot/[a-zA-Z0-9._/-]+\.md|research/[a-zA-Z0-9._/-]+\.md|[Oo]ffer[Ww]atch[-a-zA-Z0-9._]*\.zip)"
)


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.ids = Counter()
        self.folded = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids[a["id"]] += 1
        if tag == "details":
            self.folded.append("open" not in a)
        if tag == "a" and a.get("href"):
            self.rows.append([a["href"], self.getpos()[0], sum(self.folded)])

    def handle_endtag(self, tag):
        if tag == "details" and self.folded:
            self.folded.pop()


def refs(name, body):
    text = body.decode()
    if name.endswith(".html"):
        links = Links()
        links.feed(text)
        return links.rows
    rows = []
    code = False
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith(("```", "~~~")):
            code = not code
        if code:
            continue
        matches = [(r.start(), r[1], 0) for r in LINK.finditer(line)]
        if name == "START.ko.md":
            matches.extend(
                (m.start(), m[0], -1)
                for m in PATH.finditer(LINK.sub(lambda x: " " * len(x[0]), line))
            )
        rows.extend([url, number, hidden] for _, url, hidden in sorted(matches))
    return rows


def source_snapshot():
    with zipfile.ZipFile(current_pilot(ROOT)) as z:
        start = z.read("OfferWatch-Pilot/START.ko.md")
    files = {
        n: start if n == "START.ko.md" else (ROOT / n).read_bytes() for n in ENTRIES
    }
    return {
        name: {"sha256": hashlib.sha256(body).hexdigest(), "refs": refs(name, body)}
        for name, body in files.items()
    }


WEB, EN, KO, START = ENTRIES
NEXT = "docs/next.ko.html"
LAUNCH = "docs/launch.ko.html"
OLD = {
    "merchant": "docs/start-card.ko.html",
    "shop": "docs/lead.ko.html",
    "agent": NEXT + "#agenda",
    "personal": "docs/pin.ko.html",
}
NEW = {role: LAUNCH + "#" + role for role in OLD}
ALTS = {
    "watch": WEB + "#watch",
    "skill": "docs/agent.ko.html",
    "woo_dates": "docs/woo.ko.html",
    "merchant_file": "pilot/sale-times.ko.md",
    "agenda_demo": "OfferWatch-Agenda.zip",
    "agenda_guide": "pilot/agenda.ko.md",
    "pin_guide": "pilot/pin.ko.md",
}
RESULT = ROOT / "results/launch-paths.json"
PREFIX = "OfferWatch-Pilot/"


def targets(source, url):
    ref = urlsplit(url)
    if ref.netloc or ref.scheme:
        return None
    dest = (
        posixpath.normpath(posixpath.join(posixpath.dirname(source), unquote(ref.path)))
        if ref.path
        else source
    )
    return dest + ("#" + unquote(ref.fragment) if ref.fragment else "")


def status(dest, read):
    if dest is None:
        return "external"
    path, _, fragment = dest.partition("#")
    if path.startswith(("/", "../")) or path == "..":
        return "outside"
    data = read(path)
    if data is None:
        return "missing"
    if not fragment:
        return "local"
    text = data.decode()
    if path.endswith(".html"):
        parser = Links()
        parser.feed(text)
        if parser.ids[fragment]:
            return "id" if parser.ids[fragment] == 1 else "ambiguous"
        if re.search(
            r'location\.hash\s*={2,3}\s*["\']#' + re.escape(fragment) + r'["\']', text
        ):
            return "script"
    if path.endswith(".md"):
        for heading in re.findall(r"^#+\s+(.+)", text, flags=re.MULTILINE):
            slug = re.sub(r"[^\w -]", "", heading.lower()).replace(" ", "-")
            if fragment == slug:
                return "heading"
    return "no_target"


def local_read(path):
    obj = ROOT / path
    if not obj.resolve().is_relative_to(ROOT) or not obj.is_file():
        return None
    return obj.read_bytes()


def navigation(files):
    rows = {}
    for name, data in files.items():
        entries = data["refs"]
        rows[name] = {}
        for n, (url, line, depth) in enumerate(entries, 1):
            dest = targets(name, url)
            if dest:
                rows[name].setdefault(dest, [n, line, depth])
    return rows


def trail(routes, goal):
    """First exact public href, or an href to the same page followed by its anchor."""
    first = routes[WEB]
    if goal in first:
        hops = [first[goal]]
    else:
        page, _, fragment = goal.partition("#")
        if not fragment or page not in first or goal not in routes.get(page, {}):
            return None
        hops = [first[page], routes[page][goal]]
    return {
        "ranks": [row[0] for row in hops],
        "items": sum(row[0] for row in hops),
        "selections": len(hops),
        "open_details": sum(row[2] for row in hops),
        "actions": len(hops) + sum(row[2] for row in hops),
    }


def summarize(files, new):
    routes = navigation(files)

    def collect(ends):
        return {role: trail(routes, path) for role, path in ends.items()}

    order = {}
    for key in ENTRIES:
        hits = routes[key]
        orig = {role: hits.get(name) for role, name in OLD.items()}
        if key == START:
            orig["agent"] = hits.get("OfferWatch-Agenda.zip")
        order[key] = {
            "old": orig,
            "alternatives": {role: hits.get(name) for role, name in ALTS.items()},
            "first_page": {
                role: next(
                    (
                        row
                        for link, row in hits.items()
                        if link.partition("#")[0] == name.partition("#")[0]
                    ),
                    None,
                )
                for role, name in OLD.items()
            },
        }
        if new:
            order[key]["hub"] = hits.get(LAUNCH)
            order[key]["launch"] = {role: hits.get(name) for role, name in NEW.items()}
    result = {"old": collect(OLD), "alternatives": collect(ALTS), "order": order}
    if new:
        result["launch"] = collect(NEW)
        if LAUNCH in routes:
            result["local_pin"] = routes[LAUNCH].get(OLD["personal"])
    return result


def capture(new=False):
    files = source_snapshot()
    for name in [NEXT, LAUNCH] if new else [NEXT]:
        body = (ROOT / name).read_bytes()
        files[name] = {
            "sha256": hashlib.sha256(body).hexdigest(),
            "refs": refs(name, body),
        }
    pilot = current_pilot(ROOT)
    with zipfile.ZipFile(pilot) as z:
        names = set(z.namelist())

        def pilot_read(path):
            return z.read(PREFIX + path) if PREFIX + path in names else None

        for name, obj in files.items():
            checks = Counter()
            errors = []
            for i, (url, _, _) in enumerate(obj["refs"], 1):
                result = status(
                    targets(name, url), pilot_read if name == START else local_read
                )
                checks[result] += 1
                if result not in ("local", "id", "script", "heading", "external"):
                    errors.append([i, result])
            obj["checks"] = dict(checks)
            obj["errors"] = errors
    return {
        "sources": files,
        "pilot": hashlib.sha256(pilot.read_bytes()).hexdigest(),
        "matches_source": files[START]["sha256"]
        == hashlib.sha256((ROOT / "pilot/START.ko.md").read_bytes()).hexdigest(),
        "paths": summarize(files, new),
    }


PRIOR_SHA = "b744518e82a980d07c63ec480984da418691f4c0486f5b82a584ad13ac768e68"


def require(ok):
    if not ok:
        raise ValueError("Inconsistent path audit")


def baseline():
    raw = BASE.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PRIOR_SHA)
    prior = json.loads(raw)
    require(prior["paths"] == summarize(prior["sources"], False))
    for obj in prior["sources"].values():
        require(sum(obj["checks"].values()) == len(obj["refs"]))
    return prior


def inventory(packet):
    result = {}
    for name, obj in packet["sources"].items():
        refs = obj["refs"]
        result[name] = {
            "sha256": obj["sha256"],
            "references": len(refs),
            "unique": len({row[0] for row in refs}),
            "in_details": sum(row[2] > 0 for row in refs),
            "plain_paths": sum(row[2] < 0 for row in refs),
            "checks": obj["checks"],
            "issues": obj["errors"],
        }
    return result


def totals(paths):
    if any(p is None for p in paths.values()):
        return None
    return {key: sum(p[key] for p in paths.values()) for key in ("items", "actions")}


def source_order(prior):
    """Source navigation only. No assumption that a release has been packaged."""
    files = {}
    for name in (*ENTRIES, NEXT):
        body = (ROOT / ("pilot/" + START if name == START else name)).read_bytes()
        files[name] = {
            "sha256": hashlib.sha256(body).hexdigest(),
            "refs": refs(name, body),
        }
    paths = summarize(files, True)
    return {
        "scope": "entry source order only, no destination or release verification",
        "inventory": {
            name: {
                "sha256": obj["sha256"],
                "references": len(obj["refs"]),
                "in_details": sum(row[2] > 0 for row in obj["refs"]),
            }
            for name, obj in files.items()
        },
        "old_before": prior["paths"]["old"],
        "old_after": paths["old"],
        "new_after": paths["launch"],
        "hub_rank": {key: paths["order"][key]["hub"] for key in (EN, KO, START)},
        "old_sum": totals(prior["paths"]["old"]),
        "new_sum": totals(paths["launch"]),
    }


def describe(packet, family):
    out = {
        "inventory": inventory(packet),
        "pilot": packet["pilot"],
        "matches_source": packet["matches_source"],
        "paths": packet["paths"],
        "sum": totals(packet["paths"][family]),
    }
    if family == "launch":
        launch = packet["sources"][LAUNCH]
        out["role_links"] = {
            key: next(
                (i for i, row in enumerate(launch["refs"], 1) if row[0] == "#" + key),
                None,
            )
            for key in OLD
        }
    return out


def compare(prior, current):
    """Compare the preselected four entry tasks. Markdown positions never become clicks."""
    old = describe(prior, "old")
    new = describe(current, "launch")
    delta = {}
    for role in OLD:
        before = old["paths"]["old"][role]
        after = new["paths"]["launch"][role]
        delta[role] = (
            {k: after[k] - before[k] for k in ("items", "actions")}
            if before and after
            else None
        )
    return {"before": old, "after": new, "delta": delta}


def complete(data):
    now = data["after"]
    if (
        not now["matches_source"]
        or not now["sum"]
        or not all(now["role_links"].values())
    ):
        return False
    if any(obj["issues"] for obj in now["inventory"].values()):
        return False
    for k in (EN, KO, START):
        row = now["paths"]["order"][k]
        if row["hub"] is None and not all(row["launch"].values()):
            return False
    return True


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    group = cli.add_mutually_exclusive_group()
    group.add_argument(
        "--order",
        action="store_true",
        help="Read entry source positions without assuming a finished Pilot ZIP.",
    )
    group.add_argument(
        "--compare",
        action="store_true",
        help="Inspect the new entry points with the built Pilot ZIP.",
    )
    group.add_argument(
        "--record",
        action="store_true",
        help="Write a complete comparison from the current public files.",
    )
    group.add_argument(
        "--check",
        action="store_true",
        help="Check current public files against the recorded comparison.",
    )
    args = cli.parse_args()
    prior = baseline()
    if args.order:
        print(json.dumps(source_order(prior), indent=2))
        return
    if not (args.compare or args.record or args.check):
        print(json.dumps(describe(prior, "old"), indent=2))
        return
    data = compare(prior, capture(True))
    if args.compare:
        print(json.dumps(data, indent=2))
        return
    if not complete(data):
        cli.exit(
            1,
            "Resolve missing local targets or rebuild the Pilot ZIP first. Inspect --compare.\n",
        )
    if args.record:
        RESULT.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    elif data != json.loads(RESULT.read_bytes()):
        cli.exit(
            1, "Public files differ from the recorded release. Inspect --compare.\n"
        )
    print("verified", data["before"]["sum"], "->", data["after"]["sum"])


if __name__ == "__main__":
    main()
