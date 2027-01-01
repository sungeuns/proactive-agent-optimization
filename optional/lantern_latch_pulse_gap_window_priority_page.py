"""Assemble a single offline Korean page with the same code as the CLI."""

import argparse
import io
import json
import subprocess
import zipfile

from tools.sale_times import require

from . import lantern_latch_feed as feed
from . import lantern_latch_pulse_gap_band_kit as band
from . import lantern_latch_pulse_gap_window_overlap_agent as trail
from . import lantern_latch_pulse_gap_window_overlap_batch as timing
from . import lantern_latch_pulse_gap_window_overlap_batch_kit as multi
from . import lantern_latch_pulse_gap_window_overlap_batch_shop as display
from . import lantern_latch_pulse_gap_window_overlap_partial as partial
from . import lantern_latch_pulse_gap_window_overlap_partial_join as enrollment
from . import lantern_latch_pulse_gap_window_overlap_partial_kit as recovery
from . import lantern_latch_pulse_gap_window_overlap_partial_second as replication
from . import lantern_latch_pulse_gap_window_overlap_shop_kit as checkout
from . import lantern_latch_pulse_gap_window_priority as study
from . import lantern_latch_pulse_gap_window_witness as witness

TEMPLATE = study.ENGINE.with_suffix(".html")
PAGE = study.source.ROOT / "docs" / (study.STEM + ".ko.html")


TOOLS = study.ENGINE.parent
WITNESS = TOOLS / witness.STEM.replace("-", "_")
READER = WITNESS.with_suffix(".cjs")
FEED = TOOLS / (WITNESS.name + "_feed.js")
UI = TOOLS / (WITNESS.name + "_ui.js")


def archive(files):
    # Store without compression so the embedded bytes do not depend on zlib.
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, raw in sorted(files.items()):
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            z.writestr(entry, raw)
    return buf.getvalue()


def converter():
    with zipfile.ZipFile(io.BytesIO(band.build())) as z:
        files = {
            n: z.read(n)
            for n in z.namelist()
            if n.startswith("tools/") and n.endswith(".py")
        }
        sample = {
            n.split("/")[1]: z.read(n)
            for n in z.namelist()
            if n.startswith("shop/") and n.endswith(".csv")
        }
    module = "lantern_latch_pulse_gap_window_import"
    files["tools/" + module + ".py"] = (TOOLS / (module + ".py")).read_bytes()
    files["__main__.py"] = f"from tools.{module} import main\nmain()\n".encode()
    return archive({**sample, "Band-to-Priority.pyz": archive(files)})


def examples():
    data = subprocess.check_output(
        [
            "node",
            "-e",
            "process.stdout.write(JSON.stringify(require(process.argv[1]).example()))",
            str(FEED),
        ],
        cwd=TOOLS,
    )
    rows = json.loads(data)
    require(len(rows) == 4)
    return archive({row["name"]: row["text"].encode() for row in rows})


def registration():
    """Keep the second retail denominator separate from the interactive study."""
    data = enrollment.read()
    later = replication.read()
    diagnostic = later["anchor_only"]["enrollment"]
    catalog = diagnostic["windows"]["8"]["catalog"]
    rows = []
    for mode, label in (("catalog", "대상만"), ("continuous", "계속 발행")):
        for length in ("2", "8"):
            pair = data["windows"][length][mode]
            first, wait = pair["opening"], pair["waiting"]
            rows.append(
                f'<tr><th scope="row">{label} · {length}장</th>'
                f"<td>{first['found']:,}건</td><td>{wait['found']:,}건</td>"
                f"<td>+{wait['additional']:,}건</td></tr>"
            )
    values = {
        "__JOIN_ROWS__": "\n".join(rows),
        "__LATER_BLANK__": str(later["coverage"]["blank_hours"]),
        "__LATER_MAX__": str(later["coverage"]["maximum"]),
        "__LATER_WATCHES__": f"{diagnostic['totals']['watches']:,}",
        "__LATER_TARGET__": str(diagnostic["totals"]["target"]),
        "__LATER_OPEN__": str(catalog["opening"]["found"]),
        "__LATER_WAIT__": str(catalog["waiting"]["found"]),
        "__JOIN_WATCHES__": f"{data['totals']['watches']:,}",
        "__JOIN_TARGET__": f"{data['totals']['target']:,}",
    }
    for length in ("2", "8"):
        wait = data["windows"][length]["catalog"]["waiting"]
        values[f"__JOIN_GAP_{length}__"] = (
            f"{wait['enrolled']:,}개 중 {wait['closed']:,}개"
        )
    return values


def render():
    body = TEMPLATE.read_text()
    checks, cases = checkout.build()
    script = study.ENGINE.read_bytes()
    deps = [
        TOOLS / "twin.js",
        TOOLS / "launch.js",
        TOOLS / "lantern_latch_feed.js",
        trail.PUBLISHER,
        READER,
        FEED,
    ]
    facts = {
        k: v["schedules"]["21600"]["95"] for k, v in witness.read()["panels"].items()
    }
    partial_data = partial.display()
    for key, value in (
        ("__WITNESS__", "\n".join(p.read_text() for p in deps)),
        ("__WITNESS_UI__", UI.read_text()),
        ("__FACTS__", json.dumps(facts, separators=(",", ":"))),
        ("__READER__", feed.b64(READER.read_bytes())),
        ("__CONVERT__", feed.b64(converter())),
        ("__TRAIL_KIT__", feed.b64(trail.build())),
        ("__CHECKOUT_KIT__", feed.b64(checks)),
        ("__BATCH_ARCHIVE__", feed.b64(multi.build())),
        ("__PARTIAL_KIT__", feed.b64(recovery.build())),
        ("__PARTIAL_DATA__", json.dumps(partial_data, separators=(",", ":"))),
        ("__JOIN_PRIOR__", f"{partial_data['retail']['2']['target']:,}"),
        *registration().items(),
        (
            "__BATCH_TIME__",
            json.dumps(timing.summarize(timing.read()), separators=(",", ":")),
        ),
        (
            "__BATCH_CART__",
            json.dumps(display.grade(display.read())["cases"], separators=(",", ":")),
        ),
        ("__CHECKOUT__", json.dumps(cases, separators=(",", ":"))),
        ("__SHEETS__", feed.b64(examples())),
        ("__ENGINE__", script.decode().rstrip()),
        ("__TOOL__", feed.b64(script)),
        (
            "__EVIDENCE__",
            json.dumps(
                study.read()["panels"], separators=(",", ":"), ensure_ascii=True
            ),
        ),
    ):
        require(body.count(key) == 1 and "</script" not in value.lower())
        body = body.replace(key, value)
    for html in ("style", "script"):
        require(body.count(f"<{html}>") == 1)
        code = body.split(f"<{html}>")[1].split(f"</{html}>")[0]
        body = body.replace("__" + html.upper() + "__", feed.digest(code))
    return body.encode()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", action="store_true")
    raw = render()
    require(PAGE.resolve() == PAGE)
    if cli.parse_args().write:
        PAGE.write_bytes(raw)
    require(PAGE.read_bytes() == raw)
    print(PAGE.name, len(raw))
