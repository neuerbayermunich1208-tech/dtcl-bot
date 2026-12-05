"""Test AdbClient với runner giả: đúng lệnh adb, fallback chụp PNG."""

import struct
from pathlib import Path

import cv2
import numpy as np

from tests.conftest import FakeRunner
from tftbot.device.adb_client import AdbClient


def _client(runner, **kw) -> AdbClient:
    return AdbClient(Path("adb"), "emulator-5554", runner=runner, **kw)


def test_tap_and_swipe_commands(fake_runner):
    c = _client(fake_runner)
    c.tap(10.4, 20.6)
    c.swipe(1, 2, 3, 4, 250)
    assert fake_runner.calls[0] == ["adb", "-s", "emulator-5554", "shell", "input", "tap", "10", "21"]
    assert fake_runner.calls[1][-5:] == ["1", "2", "3", "4", "250"]


def test_drag_methods(fake_runner):
    _client(fake_runner, default_drag_ms=600).drag(1, 2, 3, 4)
    assert fake_runner.calls[-1][4:] == ["input", "swipe", "1", "2", "3", "4", "600"]
    _client(fake_runner, drag_method="draganddrop").drag(1, 2, 3, 4, 300)
    assert fake_runner.calls[-1][4:] == ["input", "draganddrop", "1", "2", "3", "4", "300"]


def test_back_key(fake_runner):
    _client(fake_runner).back()
    assert fake_runner.calls[-1][-2:] == ["keyevent", "KEYCODE_BACK"]


def test_screenshot_raw():
    rgba = np.full((720, 1280, 4), 255, np.uint8)
    data = struct.pack("<III", 1280, 720, 1) + rgba.tobytes()
    c = _client(FakeRunner(lambda a: data))
    img = c.screenshot()
    assert img.shape == (720, 1280, 3)
    assert c.screen_size() == (1280, 720)


def test_screenshot_falls_back_to_png():
    png = cv2.imencode(".png", np.zeros((9, 16, 3), np.uint8))[1].tobytes()

    def respond(args):
        return png if args[-1] == "-p" else b"rac"

    runner = FakeRunner(respond)
    c = _client(runner)
    assert c.screenshot().shape == (9, 16, 3)
    assert c.capture_method == "png"
    c.screenshot()
    assert runner.calls[-1][-1] == "-p"
