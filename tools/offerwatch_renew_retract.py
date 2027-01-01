"""Experimental trusted seller-change notice for one local Runner ledger.

The caller authenticates a strictly increasing, immutable seller revision and
its exact scope independently of the untrusted body. Never forward arbitrary
document bytes as a notice. Display closure remains the host's responsibility.
"""

import sqlite3
from contextlib import closing

from tools import offerwatch_renew_runner as runner

w, need = runner.w, runner.need

# Unmodified Runner workers also write via INSERT OR REPLACE. Abort a stale
# grant inside their transaction, before it can be committed and reported.
_GUARD = """CREATE TRIGGER IF NOT EXISTS retract_v1 BEFORE INSERT ON watch
WHEN json_extract(NEW.data, '$.active') = 1
AND json_extract(NEW.data, '$.rows[#-1][0]') < json_extract(NEW.data, '$.min_revision')
AND (json_extract(NEW.data, '$.pending') IS NOT NULL
     OR json_extract(NEW.data, '$.ready') IS NOT NULL)
BEGIN
  SELECT RAISE(ABORT, 'obsolete seller revision');
END"""


def _install(path):
    with w.local(path, readonly=True):
        pass
    with closing(
        sqlite3.connect(w.safe_path(path).as_uri() + "?mode=rw", uri=True)
    ) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        need(db.execute("SELECT json_extract('[1]', '$[#-1]')").fetchone() == (1,))
        db.execute(_GUARD)
        db.commit()


def change(path, scope, revision):
    """Commit the new lower bound immediately. Requires a trusted notice."""
    w.p.scope(scope)
    need(w.p.number(revision, 2**53, 1))
    _install(path)
    with w.local(path) as d:
        if not d["active"]:
            return {"status": "revoked"}
        need(scope == d["scope"])
        if revision <= max(d["rows"][-1][0], d.get("min_revision", 0)):
            return {"status": "ignored"}
        d["min_revision"] = revision
        d["ready"] = d["pending"] = None
        d.pop("display", None)
        return {"status": "retracted", "revision": revision}


def apply(path, scope, revision, docs):
    """Take a trusted version separately from its body. Ignore older deliveries.

    Commit first even if the body fails. Read the bound again under the writer
    lock so a concurrent later notification wins before we accept this body.
    """
    change(path, scope, revision)
    with w.local(path) as d:
        if not d["active"]:
            return {"status": "revoked"}
        need(scope == d["scope"])
        if revision < max(d["rows"][-1][0], d.get("min_revision", 0)):
            return {"status": "ignored"}
        try:
            rows = runner.decode(scope, docs)
            runner.verify_rows(rows)
            need(rows[-1][0] == revision)
            merged = w.merge(d["rows"], rows, d["anchor"])
            return w.consider(d, merged, w.now())
        except runner.ERRORS + (AttributeError, OverflowError):
            d["ready"] = d["pending"] = None
            return runner.HOLD
