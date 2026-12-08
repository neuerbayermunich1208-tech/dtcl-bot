"""Điều khiển một instance Android qua ADB: chụp màn hình, chạm, vuốt, kéo thả."""

from __future__ import annotations

import logging
import time
from pathlib import Path

import numpy as np

from tftbot.device.capture import CaptureError, decode_png, decode_raw
from tftbot.device.runner import CommandError, Runner, decode_text, subprocess_runner

log = logging.getLogger(__name__)


class AdbClient:
    """Client ADB cho một serial.

    Mọi tọa độ ở đây là pixel thật của màn hình thiết bị. Việc đổi từ % sang pixel
    nằm ở `vision.layout`.
    """

    def __init__(
        self,
        adb_exe: Path,
        serial: str,
        runner: Runner = subprocess_runner,
        timeout: float = 10,
        capture_method: str = "raw",
        fallback_to_png: bool = True,
        drag_method: str = "swipe",
        default_drag_ms: int = 450,
    ) -> None:
        self.adb_exe = adb_exe
        self.serial = serial
        self._run = runner
        self.timeout = timeout
        self.capture_method = capture_method
        self.fallback_to_png = fallback_to_png
        self.drag_method = drag_method
        self.default_drag_ms = default_drag_ms
        self._size: tuple[int, int] | None = None

    # ---- lệnh cơ bản -------------------------------------------------------

    def _adb(self, *args: str, timeout: float | None = None) -> bytes:
        return self._run([str(self.adb_exe), "-s", self.serial, *args], timeout or self.timeout)

    def shell(self, command: str) -> str:
        """Chạy lệnh shell trên thiết bị, trả về output dạng chữ."""
        return decode_text(self._adb("shell", command)).strip()

    def is_online(self) -> bool:
        """Kiểm tra thiết bị còn phản hồi."""
        try:
            return decode_text(self._adb("get-state", timeout=5)).strip() == "device"
        except CommandError:
            return False

    # ---- màn hình ----------------------------------------------------------

    def screen_size(self) -> tuple[int, int]:
        """Kích thước màn hình (rộng, cao) theo hướng đang hiển thị, có cache."""
        if self._size is None:
            img = self.screenshot()
            self._size = (img.shape[1], img.shape[0])
        return self._size

    def screenshot(self) -> np.ndarray:
        """Chụp màn hình, trả về ảnh BGR (cao x rộng x 3)."""
        if self.capture_method == "raw":
            try:
                img = decode_raw(self._adb("exec-out", "screencap"))
                self._size = (img.shape[1], img.shape[0])
                return img
            except (CaptureError, CommandError) as exc:
                if not self.fallback_to_png:
                    raise
                log.warning("Chụp raw lỗi (%s), chuyển sang PNG cho các lần sau", exc)
                self.capture_method = "png"
        img = decode_png(self._adb("exec-out", "screencap", "-p"))
        self._size = (img.shape[1], img.shape[0])
        return img

    # ---- thao tác ----------------------------------------------------------

    @staticmethod
    def _xy(x: float, y: float) -> tuple[str, str]:
        return str(int(round(x))), str(int(round(y)))

    def tap(self, x: float, y: float) -> None:
        """Chạm một điểm (pixel)."""
        log.debug("tap %s,%s", x, y)
        self._adb("shell", "input", "tap", *self._xy(x, y))

    def swipe(self, x1: float, y1: float, x2: float, y2: float, duration_ms: int = 300) -> None:
        """Vuốt từ (x1, y1) tới (x2, y2) trong `duration_ms` mili giây."""
        log.debug("swipe %s,%s -> %s,%s (%dms)", x1, y1, x2, y2, duration_ms)
        self._adb(
            "shell", "input", "swipe", *self._xy(x1, y1), *self._xy(x2, y2), str(int(duration_ms))
        )

    def long_press(self, x: float, y: float, duration_ms: int = 800) -> None:
        """Nhấn giữ một điểm."""
        self.swipe(x, y, x, y, duration_ms)

    def drag(
        self, x1: float, y1: float, x2: float, y2: float, duration_ms: int | None = None
    ) -> None:
        """Kéo thả có giữ (dùng để kéo tướng, kéo đồ).

        `swipe` chậm hoạt động trên mọi bản Android; `draganddrop` (Android 7+) giữ
        lâu hơn ở điểm đầu trước khi kéo, hợp với game cần nhận "nhấc lên".
        """
        ms = int(duration_ms or self.default_drag_ms)
        log.debug("drag %s,%s -> %s,%s (%dms, %s)", x1, y1, x2, y2, ms, self.drag_method)
        if self.drag_method == "draganddrop":
            self._adb(
                "shell", "input", "draganddrop", *self._xy(x1, y1), *self._xy(x2, y2), str(ms)
            )
        else:
            self.swipe(x1, y1, x2, y2, ms)

    def key(self, keycode: str | int) -> None:
        """Gửi phím Android, ví dụ `KEYCODE_BACK` hoặc 4."""
        self._adb("shell", "input", "keyevent", str(keycode))

    def back(self) -> None:
        """Bấm nút Back."""
        self.key("KEYCODE_BACK")

    # ---- tiện ích ----------------------------------------------------------

    def benchmark_capture(self, n: int = 10) -> float:
        """Đo thời gian chụp trung bình (giây) qua `n` lần."""
        start = time.perf_counter()
        for _ in range(n):
            self.screenshot()
        return (time.perf_counter() - start) / n
