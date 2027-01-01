"""Wait for a local public price after the alarm is due. No automatic display.

Pass a fresh Listen instance and an optional dedicated, one-shot read descriptor.
The host commits revocation first, then wakes its local waiter. Never put user
data on this channel. The caller owns and closes the descriptor and Source.
"""

from select import select


def wait_for_offer(job, wake_fd=None):
    from tools import offerwatch_renew_reopen as app

    state = app.due(job.path)
    if state["status"] != "due" or job.last is not None or job.done:
        return {"status": "recheck"}
    until = state["until"]
    source = job.source
    while True:
        decision = job.poll()
        if decision is not None:
            return decision
        delay = min(250, max(0, until - app.w.now())) / 1000
        if source.changed():
            continue
        inputs = [source.child.stdout]
        if wake_fd is not None:
            inputs.append(wake_fd)
        signaled, _, _ = select(inputs, [], [], delay)
        if wake_fd is not None and wake_fd in signaled:
            # A wake-up is never evidence of a user decision by itself.
            return {
                "status": "revoked"
                if app.due(job.path)["status"] == "revoked"
                else "hold"
            }
