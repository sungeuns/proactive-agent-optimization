"""One trusted public resource for one host. No watch database or cart crosses this boundary."""

from . import offerwatch_renew_firstecho_public as public


class Resource:
    """Bind once to a single seller, SKU, delivery profile and document format."""

    def __init__(self, fetch, style="json"):
        public.need(style in public.MEDIA and callable(fetch))
        self.fetch = fetch
        self.style = style
        self.last = None
        self.hint = None
        self.version = 0

    def refresh(self):
        """Run once per scheduler round. Failed reads invalidate earlier callbacks."""
        self.version += 1
        version = self.version
        match = self.last["etag"] if self.last else None
        response = self.fetch(self.style, match)
        full, hint = public.checked(response, self.style, self.last)
        old = self.hint
        if old:
            a, b = old["now"], hint["now"]
            public.need(hint == old or (b[0] > a[0] and b[1] >= a[1]))
        public.need(version == self.version)
        full = full.copy()
        self.last = full.copy()
        self.hint = hint

        def deliver(style, match=None):
            public.need(style == self.style and self.version == version)
            if match == full["etag"]:
                return full | {"status": 304, "body": ""}
            return full.copy()

        return deliver
