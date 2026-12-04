from app.inflight import SETTLE_SECONDS, InFlight


def test_a_key_is_busy_while_held_and_for_a_while_after():
    now = [0.0]
    flights = InFlight(clock=lambda: now[0])

    with flights.hold("a"):
        now[0] = SETTLE_SECONDS * 10
        assert "a" in flights
    assert "a" in flights
    now[0] += SETTLE_SECONDS + 1

    assert "a" not in flights
    assert "b" not in flights


def test_nested_holds_keep_the_key_until_the_last_one_ends():
    now = [0.0]
    flights = InFlight(clock=lambda: now[0])

    with flights.hold("a"):
        with flights.hold("a"):
            pass
        now[0] = SETTLE_SECONDS + 1
        assert "a" in flights


def test_a_missing_key_is_ignored():
    flights = InFlight()

    with flights.hold(None):
        pass

    assert None not in flights
