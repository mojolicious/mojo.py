"""Helpers shared by tests."""

import time
from collections.abc import Callable


def wait_for(check: Callable[[], object], message: str, timeout: float = 15) -> None:
    """Wait until something happens in another thread or process, like a server starting."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.01)
    raise TimeoutError(f'Timeout waiting for: {message}')
