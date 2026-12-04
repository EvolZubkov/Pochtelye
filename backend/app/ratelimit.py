import threading
import time
from collections import Counter, defaultdict, deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from enum import StrEnum

#: Сколько запрос ждёт свободной попытки и сколько запросов по ключу ждут разом. Запросы идут
#: в общем пуле потоков: без этих пределов один человек занял бы его целиком.
WAIT_SECONDS = 10.0
MAX_WAITERS = 3


class Attempt(StrEnum):
    ALLOWED = "allowed"
    BLOCKED = "blocked"  # слишком много неудач
    BUSY = "busy"  # предыдущие попытки ещё идут


class FailureLimiter:
    """Ограничивает число неудачных попыток на ключ в скользящем окне (в памяти процесса).

    Достаточно для одного контейнера платформы; при нескольких репликах вынести в общее хранилище.
    """

    def __init__(
        self,
        max_failures: int = 5,
        window_seconds: float = 900.0,
        clock: Callable[[], float] = time.monotonic,
        max_keys: int = 10_000,
        wait_seconds: float = WAIT_SECONDS,
    ) -> None:
        self._wait_seconds = wait_seconds
        self._waiting: Counter[str] = Counter()
        self._max_keys = max_keys
        self._max_failures = max_failures
        self._window = window_seconds
        self._clock = clock
        self._failures: dict[str, deque[float]] = defaultdict(deque)
        self._running: Counter[str] = Counter()
        self._changed = threading.Condition(threading.RLock())

    def _recent(self, key: str) -> deque[float]:
        failures = self._failures[key]
        cutoff = self._clock() - self._window
        while failures and failures[0] <= cutoff:
            failures.popleft()
        if not failures:
            self._failures.pop(key, None)
        return failures

    @contextmanager
    def attempt(self, *keys: tuple[str, int | None]) -> Iterator[Attempt]:
        """Разрешение на попытку по ключам (ключ, свой предел).

        Одновременно идёт не больше попыток, чем осталось неудач до блокировки: параллельные
        запросы не обгоняют счётчик, а долгая операция не держит остальные. Лишние запросы
        недолго ждут и получают BUSY. Неудачу надо записать до выхода из блока.
        """
        limits = {key: limit or self._max_failures for key, limit in keys}
        verdict = self._enter(limits)
        try:
            yield verdict
        finally:
            if verdict == Attempt.ALLOWED:
                with self._changed:
                    self._running.subtract(limits.keys())
                    self._running = +self._running  # без нулевых записей
                    self._changed.notify_all()

    def _enter(self, limits: dict[str, int]) -> Attempt:
        deadline = time.monotonic() + self._wait_seconds
        queued = False
        with self._changed:
            try:
                while True:
                    failures = {key: len(self._recent(key)) for key in limits}
                    if any(failures[key] >= limit for key, limit in limits.items()):
                        return Attempt.BLOCKED
                    if all(failures[k] + self._running[k] < n for k, n in limits.items()):
                        self._running.update(limits.keys())
                        return Attempt.ALLOWED
                    if not queued:
                        if any(self._waiting[key] >= MAX_WAITERS for key in limits):
                            return Attempt.BUSY
                        self._waiting.update(limits.keys())
                        queued = True
                    left = deadline - time.monotonic()
                    if left <= 0:
                        return Attempt.BUSY
                    self._changed.wait(left)
            finally:
                if queued:
                    self._waiting.subtract(limits.keys())
                    self._waiting = +self._waiting

    def is_blocked(self, key: str) -> bool:
        with self._changed:
            return len(self._recent(key)) >= self._max_failures

    def record_failure(self, key: str) -> None:
        with self._changed:
            self._recent(key)
            self._failures[key].append(self._clock())
            # Ключи приходят из непроверенного JWT: без потолка случайные sub раздули бы память.
            while len(self._failures) > self._max_keys:
                self._failures.pop(next(iter(self._failures)))

    def reset(self, key: str) -> None:
        with self._changed:
            self._failures.pop(key, None)
