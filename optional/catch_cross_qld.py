"""Monthly changes published by Queensland Treasury. Only --fetch contacts the portal."""

import argparse
import hashlib
import json
import os
import tempfile
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = ROOT / "artifacts" / "cross-market"
DATASET = "https://www.data.qld.gov.au/dataset/fuel-price-reporting-2025"
FIELDS = DATASET + "/resource/5dcf2be7-ae56-4f17-8d45-b229e872db87"
CREDIT = (
    "Queensland Treasury, Fuel price reporting 2025, State of Queensland, CC BY 4.0"
)
LICENSE = "https://creativecommons.org/licenses/by/4.0/"
BASE = (
    "https://www.data.qld.gov.au/dataset/7c07fdce-a5f0-4de0-8213-b8a31575a26d/resource"
)

# January to December. Pinned against the portal's monthly CSV resources.
_RESOURCES = (
    (
        "3d3676f9-9ead-46cb-878b-e5c26f4b14d2",
        7_778_763,
        "4f50fa6d403e7764f307123d3333528346c5fb30639ad008ec5c2b86cb6522c9",
    ),
    (
        "7d7c353b-9fa9-4fd1-ba31-9b72bbe2262a",
        3_130_110,
        "afea106791a5bbefb2574353634c2cb17efe6b38f250a5d0508ee48d771d621c",
    ),
    (
        "f728d38c-8cc9-4ba8-851d-058d31a7affd",
        4_130_491,
        "f121525e6c51f2f779b80e1de8d97d17cac835e361a4ee58bc96564af6ec93ab",
    ),
    (
        "3acacd9c-aae8-4fef-ac5d-1e6381082776",
        4_148_289,
        "9c89387715e7a011ea27639990668567744993f94d974120abeddaae54d6693d",
    ),
    (
        "ac56a336-3fd9-4a52-bc94-696199c7c4d9",
        3_908_959,
        "662e9a38ed02b9618e0738a64e6680725cf4e2e529a2ad18d7d7e818e9fa21b1",
    ),
    (
        "4626f9b8-2864-41a4-b976-1b2b331fe7fc",
        6_324_805,
        "afa3424812440d6fbf073334788eeb94f8bf26b84a28c14da28ca57f7b798b6c",
    ),
    (
        "f2241890-2300-4edb-a982-274d77e9a542",
        7_766_318,
        "9d163c54ef2860c1e98682676d3ad39036a0e64bf4459206d3dd80b5b1de2f06",
    ),
    (
        "250ea960-842e-4649-8898-5e0b05a5860e",
        6_757_960,
        "1486814f50db4193767c1feeac43c5916625cd1275e05a286ad88f0562256b84",
    ),
    (
        "5656aa0d-9c48-4dc5-88c8-248676006a94",
        6_782_831,
        "925d1d510682801f5fdbd3def8c8c0088284c39c0b0c912a6e7ab628819c8b25",
    ),
    (
        "aca0be6a-7ad6-4bc4-a996-29ed4d4962e5",
        8_785_891,
        "d6c1b4e90687561a9d29582ce96b3ccbe1f21f9069f4c7ecfa71adccbef9f1a6",
    ),
    (
        "6c0f494f-ebd0-431c-8d38-f99316d1ec1f",
        9_821_079,
        "7b40bea4b676fdc14fd975148ef495f303ee8e695a9e5f4465a062fc5f3eb5b0",
    ),
    (
        "efba6a59-325b-44d5-8d73-06f5d10060f5",
        9_826_314,
        "a6bd8f6e3da5e44359f21c12e96ea0d52c261238056f6501f011ce162e937f9c",
    ),
)
FILES = tuple(
    (
        f"{BASE}/{resource}/download/fuel-prices-2025-{month:02d}-changes-only.csv",
        size,
        digest,
    )
    for month, (resource, size, digest) in enumerate(_RESOURCES, 1)
)
MANIFEST_SHA256 = "901d3711e8a8bea863fc5e2529d5a4fc20b5fd7db15c1969adab4f87d4fbe66c"


def sources():
    raw = json.dumps(FILES, separators=(",", ":")).encode("ascii")
    if len(FILES) != 12 or hashlib.sha256(raw).hexdigest() != MANIFEST_SHA256:
        raise ValueError("Queensland 2025 source manifest changed")
    return {
        "dataset": DATASET,
        "fields": FIELDS,
        "license": LICENSE,
        "credit": CREDIT,
        "files": [
            {"url": url, "size": size, "sha256": digest} for url, size, digest in FILES
        ],
    }


def path(month: int) -> Path:
    if type(month) is not int or not 1 <= month <= 12:
        raise ValueError("Expected month 1 to 12")
    return DIRECTORY / f"qld-2025-{month:02d}.csv"


def _check(month, data):
    _, size, digest = FILES[month - 1]
    if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Size or SHA-256 mismatch for {path(month).name}")


def _present():
    sources()
    if DIRECTORY.resolve() != DIRECTORY:
        raise ValueError("Expected a local directory without symlinks")
    found = []
    for month, (_, size, _) in enumerate(FILES, 1):
        target = path(month)
        if target.is_symlink():
            raise ValueError(f"Refusing symlink {target.name}")
        if target.exists():
            if not target.is_file():
                raise ValueError(f"Expected a file for {target.name}")
            with target.open("rb") as stream:
                _check(month, stream.read(size + 1))
            found.append(target)
    return tuple(found)


def verify() -> tuple[Path, ...]:
    """Validate all originals locally, failing on any missing month."""
    found = _present()
    if len(found) != len(FILES):
        raise FileNotFoundError(
            "Missing Queensland CSV. Run python3 -B -m optional.catch_cross_qld --fetch"
        )
    return found


class _Portal(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        dest = urlsplit(newurl)
        if (dest.scheme, dest.netloc) != ("https", "www.data.qld.gov.au"):
            raise ValueError("Unexpected redirect outside Queensland Open Data")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch():
    # Check all existing files before requesting the first missing one.
    existing = _present()
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    client = urllib.request.build_opener(_Portal())
    for month, (url, size, _) in enumerate(FILES, 1):
        target = path(month)
        if target in existing:
            continue
        with client.open(url, timeout=60) as response:
            data = response.read(size + 1)
        _check(month, data)
        # Install a complete, verified file only if the name is still free.
        with tempfile.NamedTemporaryFile(dir=DIRECTORY) as tmp:
            tmp.write(data)
            tmp.flush()
            os.link(tmp.name, target)
    return verify()


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument(
        "--fetch", action="store_true", help="Download missing originals only"
    )
    args = cli.parse_args()
    files = _fetch() if args.fetch else _present()
    print(
        f"Verified 12 monthly URL, size and SHA-256 records and {len(files)}/12 local originals"
    )


if __name__ == "__main__":
    main()
