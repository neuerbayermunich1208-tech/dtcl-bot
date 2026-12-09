"""Hành vi giống người: lệch tọa độ và độ trễ ngẫu nhiên."""

from __future__ import annotations

import random
import time
from typing import Callable

from tftbot.utils.config_loader import HumanConfig


class Humanizer:
    """Sinh độ lệch và độ trễ ngẫu nhiên theo cấu hình.

    `scale` là hệ số màn hình so với 1280x720 để độ lệch tính theo pixel gốc.
    `sleep` có thể thay bằng hàm giả khi test.
    """

    def __init__(
        self,
        cfg: HumanConfig,
        scale: float = 1.0,
        rng: random.Random | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.cfg = cfg
        self.scale = scale
        self.rng = rng or random.Random()
        self.sleep = sleep

    def jitter(self, x: float, y: float) -> tuple[float, float]:
        """Lệch điểm chạm ngẫu nhiên trong bán kính `tap_jitter_px`."""
        r = self.cfg.tap_jitter_px * self.scale
        if r <= 0:
            return x, y
        return x + self.rng.uniform(-r, r), y + self.rng.uniform(-r, r)

    def _pause(self, bounds: tuple[int, int]) -> float:
        lo, hi = sorted(bounds)
        seconds = self.rng.uniform(lo, hi) / 1000
        self.sleep(seconds)
        return seconds

    def after_action(self) -> float:
        """Nghỉ sau mỗi thao tác."""
        return self._pause(self.cfg.action_delay_ms)

    def quick(self) -> float:
        """Nghỉ ngắn giữa các lần bấm liền nhau (mua nhiều ô shop một lượt)."""
        return self._pause(self.cfg.quick_delay_ms)

    def think(self) -> float:
        """Nghỉ "suy nghĩ" trước thao tác quan trọng."""
        return self._pause(self.cfg.think_delay_ms)
