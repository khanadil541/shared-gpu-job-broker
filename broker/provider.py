"""Seeded fake provider. The broker persists its outage and attempt counters."""

import random

CATALOG = ((1, 100), (4, 450), (8, 850))

BURST_WINDOW_SECONDS = 300
BURST_PROBABILITY = 0.06
OUTAGE_DURATION_SECONDS = (180, 480)
STARTUP_DURATION_SECONDS = (240, 480)
STARTUP_FAILURE_PROBABILITY = 0.03
STARTUP_FAILURE_DELAY_SECONDS = 15 * 60
INITIAL_BACKOFF_SECONDS = 15
MAX_BACKOFF_SECONDS = 300
MAX_BACKOFF_EXPONENT = 5


def launch(
    seed: int, attempt: int, burst: int, now: int, outage_until: int
) -> tuple[int, int | None, bool]:
    """Return outage deadline, startup delay (None on rejection), and failure flag."""
    if now < outage_until:
        return outage_until, None, False

    burst_window = now // BURST_WINDOW_SECONDS
    burst_rng = random.Random(f"{seed}:burst:{burst}:{burst_window}")
    if burst_rng.random() < BURST_PROBABILITY:
        outage_rng = random.Random(f"{seed}:outage:{burst}")
        outage_duration = outage_rng.randint(*OUTAGE_DURATION_SECONDS)
        return now + outage_duration, None, False

    startup_rng = random.Random(f"{seed}:startup:{attempt}")
    if startup_rng.random() < STARTUP_FAILURE_PROBABILITY:
        return outage_until, STARTUP_FAILURE_DELAY_SECONDS, True

    return outage_until, startup_rng.randint(*STARTUP_DURATION_SECONDS), False


def retry_delay(seed: int, failures: int, attempt: int) -> int:
    exponent = min(failures - 1, MAX_BACKOFF_EXPONENT)
    backoff = min(MAX_BACKOFF_SECONDS, INITIAL_BACKOFF_SECONDS * (2 ** exponent))
    retry_rng = random.Random(f"{seed}:retry:{attempt}")
    return retry_rng.randint(backoff // 2, backoff)
