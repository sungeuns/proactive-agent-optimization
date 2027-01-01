"""Build the offline comparison using the same JavaScript as the Node kit."""

import argparse
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAGE = HERE.parent / "docs/still.ko.html"
MODULES = (
    "frontier.js",
    "launch.js",
    "switch.cjs",
    "patrol.cjs",
    "stamp.js",
    "rung.js",
    "still.cjs",
    "still_lab.cjs",
)


def build():
    modules = ",".join(
        f'"./{name}": (module,require)=>{{\n{(HERE / name).read_text()}\n}}'
        for name in MODULES
    )
    js = (
        """const StillLab=(()=>{const modules={"""
        + modules
        + """};
    const cache=new Map();
    function load(k){
      if(!cache.has(k)){
        const m={exports:{}};
        cache.set(k,m);
        modules[k](m,load);
      }
      return cache.get(k).exports;
    }
    return load("./still_lab.cjs");
    })();"""
    )
    page = (HERE / "still_ui.html").read_text()
    for tag, content in (
        ("CSS", (HERE / "still_ui.css").read_text()),
        ("MODULES", js),
        ("JS", (HERE / "still_ui.js").read_text()),
        (
            "DATA",
            (HERE.parent / "examples/still/observations.json").read_text().strip(),
        ),
    ):
        key = "{{" + tag + "}}"
        if (
            page.count(key) != 1
            or "</script" in content.lower()
            or "</style" in content.lower()
        ):
            raise ValueError(tag)
        page = page.replace(key, content)
    return page.encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    data = build()
    if PAGE.resolve() != PAGE:
        parser.exit(1, "Unexpected page location")
    if parser.parse_args().check:
        if PAGE.read_bytes() != data:
            parser.exit(1, "Rebuild with python3 -B -m tools.still_page")
    else:
        PAGE.write_bytes(data)
    print(PAGE.name, len(data), "bytes")
