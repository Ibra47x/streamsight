"""Alarm engine: hold-on / hold-off timing, so short blips never raise an alarm."""
import analysis
from analysis import AlarmEngine


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def engine(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(analysis.time, "time", clock)
    events = []
    return AlarmEngine(lambda aid, on, info: events.append((aid, on))), clock, events


def test_alarm_waits_for_hold_on(monkeypatch):
    eng, clock, events = engine(monkeypatch)
    eng.set("silence", True, hold_on=10)
    clock.t += 9
    eng.set("silence", True, hold_on=10)
    assert events == []
    clock.t += 1.5
    eng.set("silence", True, hold_on=10)
    assert events == [("silence", True)]


def test_short_blip_never_alarms(monkeypatch):
    eng, clock, events = engine(monkeypatch)
    eng.set("silence", True, hold_on=10)
    clock.t += 5
    eng.set("silence", False)
    clock.t += 6
    eng.set("silence", True, hold_on=10)
    assert events == []


def test_alarm_clears_after_hold_off(monkeypatch):
    eng, clock, events = engine(monkeypatch)
    eng.set("clip", True, hold_on=0)
    eng.set("clip", False, hold_off=3)
    clock.t += 2
    eng.set("clip", False, hold_off=3)
    assert eng.snapshot()[0]["id"] == "clip"
    clock.t += 1.5
    eng.set("clip", False, hold_off=3)
    assert events == [("clip", True), ("clip", False)]
    assert eng.snapshot() == []
