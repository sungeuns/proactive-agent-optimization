"""Repeat the frozen sampler with equal-total runs and a 16-entry online stack."""

from unittest.mock import patch

from . import catch_renew_firstagain_history_source as source

PLAN = source.ROOT / "research/catch-renew-firstagain-pairs-plan.ko.md"
need = source.need


def unit():
    body = source.translation_unit()
    for old, new in [
        (
            "revisions += !(d[j] == d[j+1]);",
            "revisions += d[j].total() != d[j+1].total();",
        ),
        ("if (v.size() <= 8) continue;", "if (v.size() <= 16) continue;"),
        ("for (int i=1; i<8; ++i)", "for (int i=1; i<16; ++i)"),
    ]:
        need(body.count(old) == 1)
        body = body.replace(old, new)
    return body


def metadata():
    return {
        "source": source.hour.SHA,
        "plan": source.hour.digest(PLAN),
        "unit": digest_text(unit()),
        "columns": source.FIELDS,
        "credit": source.metadata()["credit"],
    }


def digest_text(text):
    from hashlib import sha256

    return sha256(text.encode()).hexdigest()


def rebuild():
    body = unit()
    with patch.object(source, "translation_unit", return_value=body):
        base, extras = source.rebuild()
    return metadata() | {"files": base["files"], "online": extras["files"]}
