"""State machine điều hướng: Sảnh → Tìm trận → Chấp nhận → Trong trận → Hết trận → Chơi lại.

Mỗi nhịp, `GameFlow.step(ảnh)` nhận diện màn hình rồi quyết định một thao tác. Ở mỗi màn hình
có thời gian chờ tối đa; quá hạn thì bấm lại (retry), quá số lần thì chạy chuỗi thoát kẹt
(đóng popup → Back). Thoát kẹt quá nhiều lần thì ném `StuckError` để vòng lặp ngoài dừng và
lưu ảnh lỗi.

Từ M3, các màn hình trong trận (chuẩn bị, chọn lõi...) sẽ chuyển cho bộ não chiến thuật qua
`in_game_handler`.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from tftbot.core.executor import Executor
from tftbot.utils.config_loader import FlowConfig
from tftbot.vision.layout import Layout
from tftbot.vision.screen_detector import Detection, Screen, ScreenDetector

log = logging.getLogger(__name__)

# Màn hình -> nút cần bấm (khóa trong layout `buttons.*`).
NAV_BUTTONS: dict[Screen, str] = {
    Screen.LOBBY: "buttons.play",
    Screen.MODE_PICK: "buttons.normal_mode",
    Screen.MODE_SELECT: "buttons.find_match",
    Screen.ACCEPT: "buttons.accept",
    Screen.GAME_OVER: "buttons.exit_game",
    Screen.POST_GAME: "buttons.play_again",
    Screen.POPUP: "buttons.close_popup",
}
IN_GAME = {Screen.LOADING, Screen.CAROUSEL, Screen.PLANNING, Screen.COMBAT, Screen.AUGMENT, Screen.ITEM_PICK}
SELF_ADVANCING = {Screen.CAROUSEL, Screen.PLANNING, Screen.COMBAT}


class StuckError(RuntimeError):
    """Bot kẹt ở một màn hình không thoát ra được."""


@dataclass
class FlowEvent:
    """Một bước của state machine, để log và test."""

    screen: Screen
    action: str
    detail: str = ""


InGameHandler = Callable[[Screen, np.ndarray, Executor, Layout], str]


def idle_in_game(screen: Screen, image: np.ndarray, executor: Executor, layout: Layout) -> str:
    """Xử lý mặc định trong trận ở M2: chỉ chọn lõi ở giữa, còn lại đứng chờ."""
    if screen is Screen.AUGMENT:
        try:
            x, y = layout.point("buttons.augment_middle")
        except KeyError:
            return "wait"
        executor.tap(x, y, "chọn lõi giữa", think=True)
        return "tap:buttons.augment_middle"
    if screen is Screen.ITEM_PICK:
        try:
            x, y = layout.point("buttons.item_pick_middle")
        except KeyError:
            return "wait"
        executor.tap(x, y, "chọn món đồ giữa", think=True)
        return "tap:buttons.item_pick_middle"
    return "wait"


@dataclass
class GameFlow:
    """Điều hướng giữa các màn hình theo luật cố định."""

    detector: ScreenDetector
    layout: Layout
    executor: Executor
    cfg: FlowConfig
    in_game_handler: InGameHandler = idle_in_game
    on_game_finished: Callable[[], None] | None = None
    clock: Callable[[], float] = time.monotonic

    current: Screen = Screen.UNKNOWN
    entered_at: float = 0.0
    last_action_at: float = 0.0
    retries: int = 0
    escapes: int = 0
    in_game: bool = False
    history: list[FlowEvent] = field(default_factory=list)
    _missing_logged: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.entered_at = self.clock()

    # ---- tiện ích -----------------------------------------------------------

    def _timeout(self, screen: Screen) -> float:
        if screen is Screen.UNKNOWN:
            return self.cfg.unknown_timeout_s
        return float(self.cfg.timeouts_s.get(screen.value, 60))

    def _point(self, key: str) -> tuple[int, int] | None:
        try:
            return self.layout.point(key)
        except KeyError:
            if key not in self._missing_logged:
                log.error("Layout chưa có '%s'; hãy calibrate nút này", key)
                self._missing_logged.add(key)
            return None

    def _event(self, screen: Screen, action: str, detail: str = "") -> FlowEvent:
        ev = FlowEvent(screen, action, detail)
        self.history.append(ev)
        if len(self.history) > 500:
            del self.history[:100]
        return ev

    def _tap_key(self, screen: Screen, key: str) -> FlowEvent:
        pt = self._point(key)
        if pt is None:
            return self._event(screen, "wait", f"thiếu {key}")
        self.executor.tap(*pt, label=key, think=screen in (Screen.ACCEPT, Screen.LOBBY))
        self.last_action_at = self.clock()
        return self._event(screen, f"tap:{key}")

    def _escape(self, screen: Screen, reason: str) -> FlowEvent:
        self.escapes += 1
        log.warning("Thoát kẹt lần %d (%s)", self.escapes, reason)
        if self.escapes > self.cfg.max_escapes:
            raise StuckError(f"Kẹt ở màn hình {screen.value}: {reason}")
        self.entered_at = self.clock()
        self.retries = 0
        # Trong trận, nút Back mở bảng Cài đặt có nút ĐẦU HÀNG, nên chỉ bấm X đóng popup.
        if self.in_game:
            pt = self._point("buttons.close_popup_ingame")
            if pt:
                self.executor.tap(*pt, label="đóng popup trong trận")
            return self._event(screen, "escape:close_popup", reason)
        pt = self._point("buttons.close_popup") if self.escapes % 2 == 1 else None
        if pt:
            self.executor.tap(*pt, label="đóng popup")
            return self._event(screen, "escape:close_popup", reason)
        self.executor.back()
        return self._event(screen, "escape:back", reason)

    # ---- vòng chính ---------------------------------------------------------

    def _enter(self, screen: Screen) -> None:
        if screen is not self.current:
            log.info("Màn hình: %s -> %s", self.current.value, screen.value)
            if screen is not Screen.UNKNOWN:
                self.escapes = 0
            if screen in IN_GAME:
                self.in_game = True
            if self.in_game and screen in (Screen.GAME_OVER, Screen.POST_GAME, Screen.LOBBY):
                self.in_game = False
                log.info("Kết thúc một trận")
                if self.on_game_finished:
                    self.on_game_finished()
            self.current = screen
            self.entered_at = self.clock()
            self.last_action_at = 0.0
            self.retries = 0

    def step(self, image: np.ndarray, detection: Detection | None = None) -> FlowEvent:
        """Xử lý một khung hình: nhận diện, rồi bấm/chờ/thoát kẹt."""
        det = detection or self.detector.detect(image)
        screen = det.screen
        self._enter(screen)
        now = self.clock()
        stayed = now - self.entered_at

        if screen is Screen.UNKNOWN:
            if stayed >= self._timeout(screen):
                return self._escape(screen, f"không nhận ra màn hình {stayed:.0f}s")
            return self._event(screen, "wait")

        if screen in NAV_BUTTONS:
            key = NAV_BUTTONS[screen]
            if screen is Screen.POPUP and self.in_game:
                key = "buttons.close_popup_ingame"  # bảng Cài đặt trong trận có nút X ở chỗ khác
            if self.last_action_at == 0.0:
                return self._tap_key(screen, key)
            retry_after = self._timeout(screen) / (self.cfg.max_retries + 1)
            if now - self.last_action_at >= retry_after:
                if self.retries >= self.cfg.max_retries:
                    return self._escape(screen, f"bấm {key} {self.retries + 1} lần không có tác dụng")
                self.retries += 1
                log.info("Màn hình chưa đổi, bấm lại %s (lần %d)", key, self.retries + 1)
                return self._tap_key(screen, key)
            return self._event(screen, "wait")

        # Chuẩn bị/giao tranh/đi chợ do game tự chuyển, và giao tranh có shop mở cũng nhận thành
        # planning, nên ở lâu là bình thường: không thoát kẹt (bấm X/Back sẽ trúng nút trong trận).
        if stayed >= self._timeout(screen) and screen not in SELF_ADVANCING:
            return self._escape(screen, f"ở {screen.value} quá {stayed:.0f}s")
        if screen in IN_GAME:
            action = self.in_game_handler(screen, image, self.executor, self.layout)
            if action != "wait":
                self.last_action_at = now
            return self._event(screen, action)
        return self._event(screen, "wait")  # QUEUE: chỉ chờ
