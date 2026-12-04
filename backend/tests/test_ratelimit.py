import threading

from app.ratelimit import FailureLimiter


def test_a_long_attempt_does_not_hold_others_while_failures_are_far():
    limiter = FailureLimiter(max_failures=3)

    with limiter.attempt(("a", None)) as first, limiter.attempt(("a", None)) as second:
        assert first and second


def test_only_as_many_attempts_run_as_there_are_failures_left():
    limiter = FailureLimiter(max_failures=2)
    limiter.record_failure("a")
    entered = threading.Event()
    answers = []

    def second():
        with limiter.attempt(("a", None)) as allowed:
            answers.append(allowed)
            entered.set()

    with limiter.attempt(("a", None)):
        thread = threading.Thread(target=second)
        thread.start()
        assert not entered.wait(0.2)
        limiter.record_failure("a")
    thread.join(5)

    assert answers == [False]


def test_the_stricter_of_two_keys_decides():
    limiter = FailureLimiter(max_failures=5)
    limiter.record_failure("person")

    with limiter.attempt(("account", None), ("person", 1)) as allowed:
        assert not allowed
