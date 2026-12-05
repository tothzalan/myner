"""Consumes the agent-wake queue.

Local:  `python -m myner.worker` long-polls SQS on the AWS Emulator (or the memory queue).
Cloud:  `lambda_handler` is the SQS-triggered Lambda; failed records are reported back so SQS
        redelivers only those (ReportBatchItemFailures).
"""

from __future__ import annotations

import logging
import signal
import threading

from myner.container import Container, get_container
from myner.core.wake import WakeBusy, WakeHandler
from myner.models import parse_wake

log = logging.getLogger("myner.worker")


def poll_forever(c: Container, stop: threading.Event | None = None) -> None:
    stop = stop or threading.Event()
    handler = WakeHandler(c)
    log.info("worker polling %s (env=%s)", c.settings.wake_queue, c.settings.env)
    while not stop.is_set():
        for received in c.queue.receive(max_messages=1, wait_s=5):
            msg = received.message
            try:
                outcome = handler.handle(msg)
                log.info("wake %s (%s/%s): %s %s", msg.id, msg.kind, msg.reason, outcome.status, outcome.detail)
                c.queue.ack(received.receipt)
            except WakeBusy:
                log.info("wake %s busy elsewhere; leaving it for redelivery", msg.id)
            except Exception:
                log.exception("wake %s failed; it will be redelivered", msg.id)


def tick_forever(c: Container, stop: threading.Event, every_s: float = 30.0) -> None:
    """Memory env only: fire due schedules (watchers, recaps, the agent's own wake-ups), as EventBridge
    Scheduler does in the cloud. Without it nothing scheduled would ever run in `make dev`."""
    from myner.devclock import fire

    while not stop.wait(every_s):
        try:
            fired = fire(c, due_only=True)
            if fired:
                log.info("dev clock fired %s", fired)
        except Exception:
            log.exception("dev clock tick failed")


def start_background(c: Container) -> threading.Event:
    """In-process worker thread (MYNER_ENV=memory: the API and worker share the memory adapters)."""
    stop = threading.Event()
    threading.Thread(target=poll_forever, args=(c, stop), daemon=True, name="myner-worker").start()
    threading.Thread(target=tick_forever, args=(c, stop), daemon=True, name="myner-clock").start()
    return stop


def lambda_handler(event: dict, context: object) -> dict:
    c = get_container()
    handler = WakeHandler(c)
    failures = []
    for record in event.get("Records", []):
        try:
            outcome = handler.handle(parse_wake(record["body"]))
            log.info("wake %s: %s %s", record["messageId"], outcome.status, outcome.detail)
        except Exception:
            log.exception("wake %s failed", record.get("messageId"))
            failures.append({"itemIdentifier": record["messageId"]})
    return {"batchItemFailures": failures}


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    stop = threading.Event()

    def on_signal(*_: object) -> None:
        if stop.is_set():  # second signal: stop now, mid-poll or mid-wake (SQS redelivers it)
            raise SystemExit(130)
        log.info("stopping after the current poll/wake (signal again to force)")
        stop.set()

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)
    poll_forever(get_container(), stop)


if __name__ == "__main__":
    main()
