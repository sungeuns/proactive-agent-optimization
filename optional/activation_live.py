"""Second run with a merchant-controlled live campaign reference in each guest cart."""

import hashlib
import importlib.util

from . import activation


def observe(screens, series, origin):
    # Use a conservative time bound for each complete frame. Preserve each
    # unrecognized image and let the same 100 ms coverage rule grade the trace.
    for screen, samples in zip(screens, series, strict=True):
        before = activation.lab.now()
        frame = screen.pixels()
        after = activation.lab.now()
        state = screen.templates.get(hashlib.sha256(frame).hexdigest(), "unknown")
        stamp = before if state == "blank" else after
        samples.append([stamp - origin, state])


def experiment():
    spec = importlib.util.spec_from_file_location(
        "optional.activation_with_window", activation.__file__
    )
    trial = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(trial)
    trial.STYLES["binding"] = "cue"
    trial.CASES["unpublished_swap"] = [(-1450, {"omit": True, "tag": "another-2"})]
    trial.REPORT = activation.REPORT.with_name("activation-live.json")
    trial.observe = observe
    return trial


if __name__ == "__main__":
    experiment().run()
