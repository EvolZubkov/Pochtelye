import threading

from app.ratelimit import MAX_WAITERS, Attempt, FailureLimiter


def test_a_long_attempt_does_not_hold_others_while_failures_are_far():
    limiter = FailureLimiter(max_failures=3)

    with limiter.attempt(("a", None)) as first, limiter.attempt(("a", None)) as second:
        assert (first, second) == (Attempt.ALLOWED, Attempt.ALLOWED)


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

    assert answers == [Attempt.BLOCKED]


def test_the_stricter_of_two_keys_decides():
    limiter = FailureLimiter(max_failures=5)
    limiter.record_failure("person")

    with limiter.attempt(("account", None), ("person", 1)) as allowed:
        assert allowed == Attempt.BLOCKED


def test_a_waiting_request_gives_up_instead_of_holding_a_thread():
    limiter = FailureLimiter(max_failures=1, wait_seconds=0.05)

    with limiter.attempt(("a", None)), limiter.attempt(("a", None)) as second:
        assert second == Attempt.BUSY


def test_only_a_few_requests_wait_and_the_rest_are_refused_at_once():
    limiter = FailureLimiter(max_failures=1, wait_seconds=30)
    answers: list[Attempt] = []

    def another():
        with limiter.attempt(("a", None)) as verdict:
            answers.append(verdict)

    threads = [threading.Thread(target=another) for _ in range(MAX_WAITERS + 4)]
    with limiter.attempt(("a", None)):
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(0.1)
        refused_while_busy = list(answers)
    for thread in threads:
        thread.join(5)

    assert refused_while_busy == [Attempt.BUSY] * 4
    assert answers.count(Attempt.ALLOWED) == MAX_WAITERS
