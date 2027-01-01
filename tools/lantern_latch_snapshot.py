"""Local seller and device rehearsal. Print a shared price table or one recheck index."""

import argparse
import sys
from io import BytesIO
from pathlib import Path

if __package__:
    from . import lantern_latch_recover as agent
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_latch_recover as agent

f = agent.f
resume = agent.resume


def publish(stream):
    # The ordinary agent does not need a merchant journal, server or cart software.
    if __package__:
        from . import lantern_latch_board as seller
        from . import lantern_sprint as history
    else:
        import lantern_latch_board as seller
        import lantern_sprint as history

    limit = 64 * 1024 * 1024
    raw = stream.read(limit + 1)
    f.need(len(raw) <= limit)
    buf = BytesIO(raw)
    history.counts(buf)
    buf.seek(0)
    doc = None
    for record in buf:
        packet = history.route.tap.peak.decode(record)
        doc = resume.advance(doc, seller.advisory(packet["state"], packet["seq"]))
    return doc


def inspect(document, private):
    f.fields(private, f.HEAD + " expected code cap")
    watched = {k: private[k] for k in f.HEAD.split()}
    known = watched | {"seq": private["expected"]}
    origin = agent.candidate(document, watched, private["code"], private["cap"], known)
    return {
        "result": "recheck" if origin is not None else "no_entry",
        "origin": origin,
        "may_display": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    merchant = commands.add_parser(
        "publish", help="Read a complete single-product Route archive from stdin."
    )
    merchant.add_argument("--html", action="store_true")
    device = commands.add_parser(
        "check", help="Read a public table from stdin. Keep watch settings local."
    )
    device.add_argument("watch", type=Path)
    args = parser.parse_args()
    try:
        if args.mode == "publish":
            doc = publish(sys.stdin.buffer)
            sys.stdout.buffer.write(resume.page(doc) if args.html else f.encode(doc))
        else:
            doc = resume.read(sys.stdin.buffer.read(f.MAX + 1))
            f.need(args.watch.is_file())
            with args.watch.open("rb") as file:
                raw = file.read(2049)
                f.need(len(raw) <= 2048)
                private = f.parse(raw)
            print(f.encode(inspect(doc, private)).decode("ascii"))
    except (
        ValueError,
        AttributeError,
        OSError,
        RecursionError,
        KeyError,
        IndexError,
        TypeError,
        OverflowError,
    ):
        parser.error(
            "Hold. Check the local archive, continuity and trusted item revision."
        )


if __name__ == "__main__":
    main()
