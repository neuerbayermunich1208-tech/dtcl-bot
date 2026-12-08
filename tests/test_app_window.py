"""App bot trong cửa sổ riêng: mở cửa sổ kiểu app, tắt hết khi cửa sổ đóng, biểu tượng Desktop."""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

from tftbot.ui.app import app_window_command, free_port, make_icon, run_app, shortcut_script
from tftbot.ui.panel import BotProcess
from tftbot.utils.config_loader import load_bot_config


def test_window_command_is_a_separate_app_window(tmp_path: Path) -> None:
    cmd = app_window_command("msedge.exe", "http://127.0.0.1:8765/", tmp_path)
    assert cmd[0] == "msedge.exe" and "--app=http://127.0.0.1:8765/" in cmd
    assert f"--user-data-dir={tmp_path}" in cmd           # hồ sơ riêng: đóng cửa sổ thì tiến trình kết thúc


def test_window_close_stops_page_and_bot(tmp_path: Path) -> None:
    """"Cửa sổ" giả: tải trang một lần rồi đóng. App phải phục vụ được trang và trả về, bot dừng theo."""
    fake = tmp_path / "window.py"
    out = tmp_path / "page.html"
    fake.write_text(
        "import sys, urllib.request\n"
        "url = next(a for a in sys.argv if a.startswith('--app=')).split('=', 1)[1]\n"
        f"open(r'{out}', 'wb').write(urllib.request.urlopen(url, timeout=5).read())\n"
    )
    bot = BotProcess(command=[sys.executable, "-c", "import time; time.sleep(30)"])
    bot.start()
    assert bot.running
    import tftbot.ui.app as app

    real = app.app_window_command
    app.app_window_command = lambda exe, url, profile: [sys.executable, str(fake), f"--app={url}"]  # type: ignore[assignment]
    try:
        run_app(load_bot_config(), free_port(8765), bot, browser="fake")
    finally:
        app.app_window_command = real  # type: ignore[assignment]
    assert "Bot ĐTCL" in out.read_text(encoding="utf-8")
    assert not bot.running                                 # đóng cửa sổ là bot dừng


def test_page_needs_no_internet() -> None:
    page = Path("tftbot/ui/panel.html").read_text(encoding="utf-8")
    assert "http://" not in page and "https://" not in page and "//cdn" not in page


def test_icon_is_a_valid_ico(tmp_path: Path) -> None:
    data = make_icon(tmp_path / "x.ico").read_bytes()
    assert data[:6] == b"\x00\x00\x01\x00\x01\x00" and data[22:26] == b"\x89PNG"
    img = cv2.imdecode(np.frombuffer(data[22:], np.uint8), cv2.IMREAD_UNCHANGED)
    assert img.shape == (256, 256, 4)


def test_shortcut_script_quotes_paths() -> None:
    s = shortcut_script(r"D:\dtcl-bot\.venv\Scripts\pythonw.exe", r"D:\it's bot", r"D:\dtcl-bot\assets\app\bot_dtcl.ico")
    assert "'D:\\it''s bot'" in s and "-m tftbot app" in s and "'Bot DTCL.lnk'" in s
