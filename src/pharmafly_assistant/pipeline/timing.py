"""Wall-clock timing for the stages of a job."""
from __future__ import annotations

import time


class Stopwatch:
    def __init__(self) -> None:
        self._t0 = time.perf_counter()

    @property
    def ms(self) -> int:
        return int((time.perf_counter() - self._t0) * 1000)
