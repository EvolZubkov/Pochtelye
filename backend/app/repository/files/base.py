from functools import wraps


def locked(method):
    """Операции хранилища выполняются по одной: записи выстраиваются в очередь."""

    @wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)

    return wrapper


def alive(record: dict) -> bool:
    return record["deleted_at"] is None
