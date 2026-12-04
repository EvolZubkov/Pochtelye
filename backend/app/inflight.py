"""Письма, с которыми прямо сейчас работает сервер: их нет в «Исходящих», но они не пропали.

Пока письмо уходит в Exchange или заменяется новым, параллельная сверка (другая вкладка) не
должна объявить его отменённым. Список живёт в памяти процесса: контейнер на платформе один.
"""

import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager

#: Сверка могла прочитать «Исходящие» раньше, чем письмо туда легло, а дойти до записи позже.
SETTLE_SECONDS = 60.0


class InFlight:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._busy: Counter[str] = Counter()
        self._released: dict[str, float] = {}

    @contextmanager
    def hold(self, key: str | None) -> Iterator[None]:
        if key is None:
            yield
            return
        with self._lock:
            self._busy[key] += 1
        try:
            yield
        finally:
            with self._lock:
                self._busy[key] -= 1
                self._busy = +self._busy  # без нулевых записей
                self._released[key] = self._clock()

    def __contains__(self, key: str) -> bool:
        with self._lock:
            cutoff = self._clock() - SETTLE_SECONDS
            self._released = {k: at for k, at in self._released.items() if at > cutoff}
            return key in self._busy or key in self._released


#: Идентификаторы записей об отправке уникальны, поэтому список общий на процесс.
letters_in_flight = InFlight()
