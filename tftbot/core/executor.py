"""Thực thi thao tác: thật qua ADB, hoặc chỉ ghi log ở chế độ --dry-run."""

from __future__ import annotations

import logging
from typing import Protocol

from tftbot.core.humanizer import Humanizer
from tftbot.device.adb_client import AdbClient

log = logging.getLogger(__name__)


class Executor(Protocol):
    """Giao diện chung cho bộ thực thi."""

    def tap(self, x: float, y: float, label: str = "", think: bool = False, quick: bool = False) -> None: ...

    def drag(self, x1: float, y1: float, x2: float, y2: float, label: str = "") -> None: ...

    def back(self) -> None: ...


class AdbExecutor:
    """Gửi thao tác thật tới thiết bị, có lệch tọa độ và độ trễ giống người."""

    def __init__(self, client: AdbClient, human: Humanizer) -> None:
        self.client = client
        self.human = human

    def tap(self, x: float, y: float, label: str = "", think: bool = False, quick: bool = False) -> None:
        """Chạm điểm (pixel) sau khi lệch ngẫu nhiên. `quick`: nghỉ ngắn sau khi chạm (bấm mua liền nhau)."""
        if think:
            self.human.think()
        jx, jy = self.human.jitter(x, y)
        log.info("Chạm %s tại %.0f,%.0f", label or "điểm", jx, jy)
        self.client.tap(jx, jy)
        if quick:
            self.human.quick()
        else:
            self.human.after_action()

    def drag(self, x1: float, y1: float, x2: float, y2: float, label: str = "") -> None:
        """Kéo thả có lệch ngẫu nhiên ở hai đầu."""
        a = self.human.jitter(x1, y1)
        b = self.human.jitter(x2, y2)
        log.info("Kéo %s %.0f,%.0f -> %.0f,%.0f", label, *a, *b)
        self.client.drag(*a, *b)
        self.human.after_action()

    def back(self) -> None:
        """Bấm Back."""
        log.info("Bấm Back")
        self.client.back()
        self.human.after_action()


class DryRunExecutor:
    """Chỉ ghi log và lưu lại thao tác, không bấm gì (chế độ --dry-run và test)."""

    def __init__(self) -> None:
        self.actions: list[tuple] = []

    def tap(self, x: float, y: float, label: str = "", think: bool = False, quick: bool = False) -> None:
        """Ghi lại thao tác chạm."""
        log.info("[dry-run] Chạm %s tại %.0f,%.0f", label or "điểm", x, y)
        self.actions.append(("tap", label, round(x), round(y)))

    def drag(self, x1: float, y1: float, x2: float, y2: float, label: str = "") -> None:
        """Ghi lại thao tác kéo."""
        log.info("[dry-run] Kéo %s %.0f,%.0f -> %.0f,%.0f", label, x1, y1, x2, y2)
        self.actions.append(("drag", label, round(x1), round(y1), round(x2), round(y2)))

    def back(self) -> None:
        """Ghi lại thao tác Back."""
        log.info("[dry-run] Bấm Back")
        self.actions.append(("back",))
