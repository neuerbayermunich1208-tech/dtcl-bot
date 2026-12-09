"""Test vòng lặp run_bot với thiết bị giả (không bấm gì)."""

import threading
from pathlib import Path

import numpy as np

from tftbot.app import run_bot
from tftbot.core.controls import Controls
from tftbot.utils.config_loader import BotConfig


class FakeClient:
    def __init__(self) -> None:
        self.shots = 0

    def screenshot(self):
        self.shots += 1
        return np.zeros((720, 1280, 3), np.uint8)


def test_run_bot_stops_on_controls(tmp_path: Path, monkeypatch):  # type: ignore[no-untyped-def]
    # màn "không rõ" có đọc thử chữ chế độ (nạp OCR mất ~1 giây): thay bằng hàm đọc giả cho nhanh
    monkeypatch.setattr("tftbot.app.make_mode_reader", lambda layout, brain: (lambda img: ""))
    cfg = BotConfig()
    cfg.game.enabled = False  # không nạp OCR cho nhanh
    cfg.flow.tick_s = 0.01
    client = FakeClient()
    controls = Controls()
    threading.Timer(0.2, controls.stop).start()
    reason = run_bot(cfg, client, controls, tmp_path, dry_run=True)  # type: ignore[arg-type]
    assert reason == "người dùng dừng"
    assert client.shots > 3


def test_run_bot_reports_stuck(tmp_path: Path):
    cfg = BotConfig()
    cfg.game.enabled = False  # không nạp OCR cho nhanh
    cfg.flow.tick_s = 0.001
    cfg.flow.unknown_timeout_s = 0.01
    cfg.flow.max_escapes = 1
    reason = run_bot(cfg, FakeClient(), Controls(), tmp_path, dry_run=True)  # type: ignore[arg-type]
    assert reason.startswith("kẹt")
    assert list(tmp_path.glob("error_*.png"))
