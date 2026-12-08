"""Test lọc ảnh trùng khi ghi màn hình."""

import struct
from pathlib import Path

import numpy as np

from tests.conftest import FakeRunner
from tftbot.device.adb_client import AdbClient
from tftbot.tools.recorder import frame_changed, record, thumbnail


def test_frame_changed():
    a = thumbnail(np.zeros((720, 1280, 3), np.uint8))
    b = thumbnail(np.full((720, 1280, 3), 200, np.uint8))
    assert frame_changed(None, a)
    assert not frame_changed(a, a)
    assert frame_changed(a, b)


def test_record_skips_duplicates(tmp_path: Path):
    frames = [0, 0, 0, 255, 255]
    calls = {"n": 0}

    def respond(args):
        v = frames[min(calls["n"], len(frames) - 1)]
        calls["n"] += 1
        rgba = np.full((36, 64, 4), v, np.uint8)
        return struct.pack("<III", 64, 36, 1) + rgba.tobytes()

    client = AdbClient(Path("adb"), "x", runner=FakeRunner(respond))
    saved = record(client, tmp_path, interval_s=0, minutes=0.0005)
    assert saved == 2
    assert len(list(tmp_path.glob("*.png"))) == 2
