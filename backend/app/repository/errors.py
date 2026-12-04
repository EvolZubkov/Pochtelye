class StaleVersionError(Exception):
    """Запись изменили после того, как её прочитал вызывающий (оптимистичная блокировка)."""


class DuplicateEmailError(Exception):
    """Пользователь с таким email уже существует."""
