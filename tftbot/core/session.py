"""Theo dõi một phiên chạy: số trận, thời gian, nghỉ giữa các trận."""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, field
from typing import Callable

from tftbot.utils.config_loader import SessionConfig


@dataclass
class Session:
    """Đếm trận và quyết định khi nào dừng phiên."""

    cfg: SessionConfig
    clock: Callable[[], float] = time.monotonic
    rng: random.Random = field(default_factory=random.Random)
    games_finished: int = 0
    started_at: float = field(default=-1.0)

    def __post_init__(self) -> None:
        if self.started_at < 0:
            self.started_at = self.clock()

    def finish_game(self) -> None:
        """Ghi nhận một trận đã xong."""
        self.games_finished += 1

    def should_stop(self) -> str | None:
        """Lý do dừng phiên, hoặc None nếu chơi tiếp."""
        if self.games_finished >= self.cfg.max_games:
            return f"đã chơi đủ {self.games_finished} trận"
        hours = (self.clock() - self.started_at) / 3600
        if hours >= self.cfg.stop_after_hours:
            return f"đã chạy {hours:.1f} giờ"
        return None

    def break_seconds(self) -> float:
        """Số giây nghỉ ngẫu nhiên trước trận kế tiếp."""
        lo, hi = sorted(self.cfg.break_between_games_s)
        return self.rng.uniform(lo, hi)
