"""Phím tắt toàn cục: F8 tạm dừng/chạy tiếp, F9 dừng hẳn (kill switch)."""

from __future__ import annotations

import logging
import threading

log = logging.getLogger(__name__)


class Controls:
    """Cờ tạm dừng/dừng dùng chung giữa luồng bot và hotkey."""

    def __init__(self) -> None:
        self.stop_event = threading.Event()
        self.running_event = threading.Event()
        self.running_event.set()
        self._hooks: list = []

    @property
    def stopped(self) -> bool:
        """Đã yêu cầu dừng hẳn chưa."""
        return self.stop_event.is_set()

    @property
    def paused(self) -> bool:
        """Đang tạm dừng không."""
        return not self.running_event.is_set()

    def toggle_pause(self) -> None:
        """Đổi giữa tạm dừng và chạy tiếp."""
        if self.paused:
            self.running_event.set()
            log.warning("Chạy tiếp")
        else:
            self.running_event.clear()
            log.warning("Tạm dừng (bấm lại để chạy tiếp)")

    def stop(self) -> None:
        """Dừng hẳn."""
        log.warning("Đã yêu cầu dừng bot")
        self.stop_event.set()
        self.running_event.set()

    def wait_if_paused(self, timeout: float | None = None) -> None:
        """Chặn lại khi đang tạm dừng, cho tới khi chạy tiếp hoặc dừng hẳn."""
        self.running_event.wait(timeout)

    def sleep(self, seconds: float) -> bool:
        """Ngủ nhưng thức dậy ngay khi bị dừng. Trả về True nếu bị dừng."""
        return self.stop_event.wait(seconds)

    def install_hotkeys(self, pause_key: str = "F8", stop_key: str = "F9") -> bool:
        """Đăng ký phím tắt toàn cục bằng thư viện `keyboard`. Trả về False nếu không dùng được."""
        try:
            import keyboard  # type: ignore[import-not-found]
        except ImportError:
            log.warning("Chưa cài thư viện 'keyboard' nên %s/%s không dùng được; dùng Ctrl+C để dừng.", pause_key, stop_key)
            return False
        try:
            self._hooks.append(keyboard.add_hotkey(pause_key.lower(), self.toggle_pause))
            self._hooks.append(keyboard.add_hotkey(stop_key.lower(), self.stop))
        except Exception as exc:  # noqa: BLE001 - thư viện ném nhiều kiểu lỗi tùy hệ điều hành
            log.warning("Không đăng ký được phím tắt: %s", exc)
            return False
        log.info("Phím tắt: %s tạm dừng/chạy tiếp, %s dừng hẳn", pause_key, stop_key)
        return True

    def remove_hotkeys(self) -> None:
        """Gỡ phím tắt đã đăng ký."""
        if not self._hooks:
            return
        try:
            import keyboard  # type: ignore[import-not-found]

            for h in self._hooks:
                keyboard.remove_hotkey(h)
        except Exception:  # noqa: BLE001
            pass
        self._hooks.clear()
