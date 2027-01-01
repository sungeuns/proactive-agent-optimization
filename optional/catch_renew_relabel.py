"""Change only the sale start assigned to the three continuing discounts."""

from unittest.mock import patch

from . import catch_renew_wake_live as trial

prepare = trial.prepare


def reassign(temp):
    prepare(temp)
    fixture = temp / "wake.php"
    anchor = "$op==='again' && $target ? time()-1"
    src = fixture.read_text()
    trial.need(src.count(anchor) == 1)
    fixture.write_text(src.replace(anchor, "$op==='again' ? time()-1"))


if __name__ == "__main__":
    out = trial.HERE.parent / "artifacts/renew-wake/relabel.json"
    trial.need(not out.exists())
    with patch.object(trial, "prepare", reassign):
        result = trial.measure(4)
    with out.open("xb") as fp:
        fp.write(trial.wire.encode(result))
    print(result["guests"], result["requests"], result["after"])
