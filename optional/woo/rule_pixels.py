"""Sample only the eight private trial displays outside the mail interpreter."""

import mmap
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from threading import Event
from types import SimpleNamespace

from optional.native_display import Screen
from pao.core import require

from .basket import TimedSession


def collect(spec, keys, origin, duration):
    with ExitStack() as contexts:
        screens = []
        for folder, templates in spec:
            root = Path(folder)
            require(
                root.parent == Path("/tmp") and root.name.startswith("offer-screen-")
            )
            f = contexts.enter_context((root / "Xvfb_screen0").open("rb"))
            frame = contexts.enter_context(
                mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
            )
            screen = Screen({}, frame, None, None, ())
            screen.templates = templates
            screens.append(screen)
        data = SimpleNamespace(
            keys=keys,
            origin=origin,
            coverage_ms=duration,
            stop=Event(),
            screens=screens,
            traces=[[] for s in screens],
            error=None,
        )
        TimedSession.watch(data)
        if data.error:
            raise data.error
        return data.traces, data.errors


class Separate(TimedSession):
    def __init__(self, stack):
        super().__init__(stack)
        self.observer = stack.enter_context(
            ProcessPoolExecutor(
                max_workers=1, mp_context=multiprocessing.get_context("spawn")
            )
        )

    def watch(self):
        try:
            for screen in self.screens:
                screen.check()
            spec = [(s.env["HOME"], s.templates) for s in self.screens]
            task = self.observer.submit(
                collect, spec, self.keys, self.origin, self.coverage_ms
            )
            self.traces, self.errors = task.result(timeout=12)
            for screen in self.screens:
                screen.check()
        except Exception as exc:  # noqa: BLE001 - Session.finish re-raises in main
            self.error = exc
