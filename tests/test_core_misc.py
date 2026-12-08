"""Test humanizer, session và controls."""

import random

from tftbot.core.controls import Controls
from tftbot.core.humanizer import Humanizer
from tftbot.core.session import Session
from tftbot.utils.config_loader import HumanConfig, SessionConfig


def test_jitter_within_radius_and_scaled():
    h = Humanizer(HumanConfig(tap_jitter_px=4), scale=1.5, rng=random.Random(1), sleep=lambda s: None)
    for _ in range(200):
        x, y = h.jitter(100, 100)
        assert abs(x - 100) <= 6 and abs(y - 100) <= 6


def test_delays_in_range():
    slept = []
    h = Humanizer(HumanConfig(action_delay_ms=(100, 200), think_delay_ms=(500, 600)), rng=random.Random(2), sleep=slept.append)
    h.after_action()
    h.think()
    assert 0.1 <= slept[0] <= 0.2 and 0.5 <= slept[1] <= 0.6


def test_session_limits():
    t = [0.0]
    s = Session(SessionConfig(max_games=2, stop_after_hours=1), clock=lambda: t[0])
    assert s.should_stop() is None
    s.finish_game()
    s.finish_game()
    assert "2 trận" in s.should_stop()
    s2 = Session(SessionConfig(max_games=9, stop_after_hours=1), clock=lambda: t[0])
    t[0] = 3601
    assert "giờ" in s2.should_stop()
    assert 60 <= s.break_seconds() <= 240


def test_controls_pause_and_stop():
    c = Controls()
    assert not c.paused and not c.stopped
    c.toggle_pause()
    assert c.paused
    c.stop()
    assert c.stopped and not c.paused
    assert c.sleep(5) is True
