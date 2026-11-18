"""Shared, polite HTTP behaviour for all fetchers (ADR-001 §3.4)."""

import time
from collections.abc import Callable

import httpx

from jobping.fetchers.base import FetchError

# Honest identity: site owners can see who we are (ADR-001, Q-A).
USER_AGENT = "JobPing/0.1 (+https://github.com/Yuval-Yacobi/JobPing)"
TIMEOUT_SECONDS = 20

# Answers that mean "try again later" rather than "you did something wrong".
RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_ATTEMPTS = 3
BASE_DELAY_SECONDS = 2.0       # server errors: waits grow 2s, 4s (exponential back-off)
MAX_RETRY_AFTER_SECONDS = 60   # never wait longer than this, whatever the site asks

# 429 = "too many requests": the site wants us to SLOW DOWN, so a 2-second retry
# just makes it worse. Wait much longer, and retry only once, so a run where a whole
# platform is blocking us still finishes in reasonable time (learned 2026-11-18).
RATE_LIMIT_WAIT_SECONDS = 30
RATE_LIMIT_MAX_ATTEMPTS = 2


def make_client() -> httpx.Client:
    """One shared HTTP client with our User-Agent and a timeout on every request."""
    return httpx.Client(
        headers={"User-Agent": USER_AGENT},
        timeout=TIMEOUT_SECONDS,
        follow_redirects=True,
    )


def request_with_retry(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    sleep: Callable[[float], None] = time.sleep,
    **kwargs,
) -> httpx.Response:
    """Send a request. On temporary errors, wait and try again (up to MAX_ATTEMPTS).

    `sleep` can be replaced in tests, so tests don't really wait.
    """
    for attempt in range(1, MAX_ATTEMPTS + 1):
        backoff = BASE_DELAY_SECONDS * 2 ** (attempt - 1)
        is_last = attempt == MAX_ATTEMPTS

        try:
            response = client.request(method, url, **kwargs)
        except httpx.TransportError as error:  # no answer: network down, timeout...
            if is_last:
                raise FetchError(f"{method} {url} failed: {error}") from error
            sleep(backoff)
            continue

        if response.status_code == 429:
            if attempt < RATE_LIMIT_MAX_ATTEMPTS:
                sleep(_retry_after(response) or RATE_LIMIT_WAIT_SECONDS)
                continue
        elif response.status_code in RETRY_STATUSES and not is_last:
            sleep(_retry_after(response) or backoff)
            continue

        if response.is_error:
            raise FetchError(f"{method} {url} returned HTTP {response.status_code}")
        return response

    raise AssertionError("unreachable")  # the loop always returns or raises


def _retry_after(response: httpx.Response) -> float | None:
    """Read the site's 'Retry-After: <seconds>' header, if it sent one."""
    value = response.headers.get("Retry-After", "")
    if value.isdigit():
        return min(float(value), MAX_RETRY_AFTER_SECONDS)
    return None
