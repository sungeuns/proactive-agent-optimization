"""Single renewal host. Trusted preselected local regional public file only."""

from tools import offerwatch_renew_reopen as app
from tools.offerwatch_renew_sentry_client import Source

w, need = app.w, app.need


class Listen:
    """One due job, one local client. Caller owns deadlines and the display."""

    def __init__(self, path, source: Source):
        self.path = path
        self.source = source
        self.last = None
        self.done = False

    def poll(self):
        if self.done:
            return None
        try:
            current = app.due(self.path)
            if current["status"] == "wait":
                return None
            if current["status"] != "due":
                self.done = True
                return current
            if self.last is not None and not self.source.changed():
                return None
            body = self.source.read()
            need(type(body) is dict and set(body) == {"scope", "price"})
            scope, row = body["scope"], body["price"]
            return self.accept(scope, row)
        except app.r.ERRORS + (OverflowError, AttributeError):
            self.done = True
            return app.r.HOLD

    def accept(self, scope, row):
        """Only forward a newer public observation to the private job."""
        need(not self.done)
        app.p.scope(scope)
        app.p.validate([row])
        with w.local(self.path, readonly=True) as d:
            need(d["active"] and d["scope"] == scope and "reopen" in d)
            base = d["reopen"]["base"]
            need(d["rows"][-1][0] == base and row[0] >= base)
            if row[0] == base:
                need(row == d["rows"][-1])
        self.last = row
        if row[0] == base:
            return None
        self.done = True
        return app.refresh(self.path, app.page(scope, [row], "html"))
