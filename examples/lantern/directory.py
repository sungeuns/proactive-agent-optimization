"""Choose a reviewed local-language descriptor for the synthetic merchant."""

import importlib.util
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent


def configure(module, lang):
    data = json.loads((BASE / "contract.json").read_text())
    if (
        lang not in ("ko", "en", "ja")
        or {k: v for k, v in module.TOOL.items() if k != "description"} != data["tool"]
    ):
        raise ValueError("Unexpected local tool or language")
    module.TOOL = {**data["tool"], "description": data["descriptions"][lang]}


def sample(lang):
    spec = importlib.util.spec_from_file_location(
        "lantern_merchant", BASE / "merchant.py"
    )
    service = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(service)
    configure(service, lang)
    service.serve(service.sample)


if __name__ == "__main__":
    if (
        len(sys.argv) != 3
        or sys.argv[1] != "--sample"
        or sys.argv[2] not in ("ko", "en", "ja")
    ):
        sys.exit("Use --sample ko, --sample en or --sample ja")
    sample(sys.argv[2])
