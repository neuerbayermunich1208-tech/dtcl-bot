"""State machine điều hướng: Sảnh → Tìm trận → Chấp nhận → Trong trận → Hết trận → Chơi lại.

Mỗi nhịp, `GameFlow.step(ảnh)` nhận diện màn hình rồi quyết định một thao tác. Ở mỗi màn hình
có thời gian chờ tối đa; quá hạn thì bấm lại (retry), quá số lần thì chạy chuỗi thoát kẹt
(đóng popup → Back). Thoát kẹt quá nhiều lần thì ném `StuckError` để vòng lặp ngoài dừng và
lưu ảnh lỗi.

Từ M3, các màn hình trong trận (chuẩn bị, chọn lõi...) sẽ chuyển cho bộ não chiến thuật qua
`in_game_handler`.
"""

from __future__ import annotations

import difflib
import logging
import re
import time
import unicodedata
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


class ModeRefused(RuntimeError):
    """Trận không phải chế độ Thường (Normal): bot không tìm trận, không chấp nhận trận, không chơi lại."""


# Màn hình có chữ chế độ chơi ở góc trên trái: chỉ bấm tiếp khi đọc ra NORMAL.
MODE_GUARDED = {Screen.MODE_SELECT, Screen.QUEUE, Screen.ACCEPT, Screen.POST_GAME}
MODE_UNKNOWN_LIMIT = 6  # đọc không ra chế độ bấy nhiêu nhịp liền thì dừng hẳn (không đoán)
MODE_PROBE_S = 1.0      # màn chưa nhận ra (ngoài trận): cứ bấy nhiêu giây đọc thử chữ chế độ một lần


def classify_mode(text: str) -> str:
    """'normal', 'ranked' hoặc 'unknown' từ chữ chế độ đọc được (tiếng Anh hoặc tiếng Việt)."""
    t = unicodedata.normalize("NFD", text.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn").replace("đ", "d")
    letters = re.sub(r"[^a-z ]", "", t)
    if "rank" in letters or "xep hang" in letters or "xephang" in letters.replace(" ", ""):
        return "ranked"
    words = letters.split() or [letters]
    if any(difflib.SequenceMatcher(None, w, "normal").ratio() >= 0.8 for w in words) or "thuong" in letters:
        return "normal"
    return "unknown"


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
    # Đọc chữ chế độ chơi trên ảnh (NORMAL/RANKED). Có thì bot chỉ tìm/chấp nhận/chơi lại trận Thường.
    mode_reader: Callable[[np.ndarray], str] | None = None
    clock: Callable[[], float] = time.monotonic

    current: Screen = Screen.UNKNOWN
    entered_at: float = 0.0
    last_action_at: float = 0.0
    retries: int = 0
    escapes: int = 0
    in_game: bool = False
    history: list[FlowEvent] = field(default_factory=list)
    _missing_logged: set[str] = field(default_factory=set)
    _mode_unknown: int = 0
    mode_confirmed: bool = False  # đã đọc ra NORMAL ở màn chờ/chấp nhận của trận này
    _last_known: Screen = Screen.UNKNOWN  # màn nhận ra gần nhất (màn "không rõ" ngay sau màn tải coi như trong trận)
    _mode_probe_at: float = -1e9
    _mode_probe_text: str | None = None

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
        # Trong trận, nút Back mở bảng Cài đặt có nút ĐẦU HÀNG, nên chỉ bấm X đóng popup (màn tải cũng vậy).
        if self.in_game or Screen.LOADING in (screen, self._last_known):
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

    def _mode_ok(self, screen: Screen, image: np.ndarray) -> bool:
        """Chỉ chơi chế độ Thường. Xếp hạng thì dừng hẳn: bot không được làm hỏng trận xếp hạng của người thật."""
        assert self.mode_reader is not None
        text = self.mode_reader(image)
        mode = classify_mode(text)
        if mode == "normal":
            self._mode_unknown = 0
            self.mode_confirmed = True
            return True
        if mode == "ranked":
            raise ModeRefused(
                f"Game đang ở chế độ Xếp hạng ('{text}', màn hình {screen.value}): bot chỉ chơi Normal nên đã dừng, "
                "không bấm tìm trận/chấp nhận/chơi lại. Đổi sang Normal ở sảnh rồi bấm Bắt đầu lại."
            )
        self._mode_unknown += 1
        if self._mode_unknown >= MODE_UNKNOWN_LIMIT:
            raise ModeRefused(
                f"Không đọc được chế độ chơi ở màn hình {screen.value} (đọc ra '{text}'): bot dừng cho chắc. "
                "Kiểm tra sảnh đang ở Normal rồi bấm Bắt đầu lại."
            )
        return False

    def _probe_mode(self, image: np.ndarray, now: float) -> None:
        """Màn ngoài trận mà bot chưa nhận ra (giao diện sảnh/hàng chờ đổi theo bản game): vẫn đọc thử chữ chế độ
        ở góc trên trái. Ra NORMAL thì ghi nhận là trận Normal; ra Xếp hạng thì dừng như ở màn chờ. Lần 11:45
        ngày 09/12: màn "không rõ" 17 giây rồi vào trận, bot chưa từng đọc chữ chế độ nên từ chối nhầm."""
        if self.mode_reader is None or self.in_game or now - self._mode_probe_at < MODE_PROBE_S:
            return
        self._mode_probe_at = now
        text = self.mode_reader(image)
        if text != self._mode_probe_text:
            log.info("Màn chưa nhận ra: chữ ở ô chế độ chơi đọc ra '%s'", text)
            self._mode_probe_text = text
        mode = classify_mode(text)
        if mode == "ranked":
            raise ModeRefused(
                f"Game đang ở chế độ Xếp hạng ('{text}'): bot chỉ chơi Normal nên đã dừng, "
                "không bấm tìm trận/chấp nhận/chơi lại. Đổi sang Normal ở sảnh rồi bấm Bắt đầu lại."
            )
        if mode == "normal" and not self.mode_confirmed:
            log.info("Đọc ra chế độ Normal ('%s') ở màn chưa nhận ra", text)
            self.mode_confirmed = True

    # ---- vòng chính ---------------------------------------------------------

    def _enter(self, screen: Screen) -> None:
        if screen is not self.current:
            log.info("Màn hình: %s -> %s", self.current.value, screen.value)
            if screen is not Screen.UNKNOWN:
                self.escapes = 0
                self._last_known = screen
            if screen in IN_GAME and screen is not Screen.LOADING:
                # màn tải chưa chắc là trận: thanh tải lúc mở game trông y hệt (09/12 11:45)
                self.in_game = True
            if self.in_game and screen in (Screen.GAME_OVER, Screen.POST_GAME, Screen.LOBBY):
                self.in_game = False
                log.info("Kết thúc một trận")
                self.mode_confirmed = False  # trận sau phải đọc lại chế độ ở màn chờ/chấp nhận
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
            self._probe_mode(image, now)
            if stayed >= self._timeout(screen):
                return self._escape(screen, f"không nhận ra màn hình {stayed:.0f}s")
            return self._event(screen, "wait")

        if screen is Screen.LOADING and self.mode_reader is not None and not self.mode_confirmed:
            # Thanh tải lúc mở game giống hệt thanh tải vào trận (09/12 11:45: MuMu vừa mở, game khởi động ở 41%,
            # bot tưởng đã vào trận nên từ chối nhầm). Ở màn tải thì chờ: nếu là trận thật, màn kế (đi chợ/chuẩn
            # bị) vẫn bị từ chối như cũ; nếu là game khởi động thì sau đó tới sảnh và đọc chế độ ở đó.
            return self._event(screen, "wait", "màn tải: chưa đọc ra chế độ chơi")
        if screen in IN_GAME and self.mode_reader is not None and not self.mode_confirmed:
            # Bật bot khi trận đã bắt đầu (hoặc chấp nhận trận bằng tay sau khi bot dừng vì Xếp hạng): không biết
            # trận này là Normal hay Xếp hạng nên không chơi. Trận thử 17: bot dừng ở màn chấp nhận RANKED, được
            # bật lại và trận được chấp nhận bằng tay.
            log.info("Vào trận khi chưa đọc ra Normal (chữ ô chế độ lần cuối: %r)", self._mode_probe_text)
            raise ModeRefused(
                "Bot được bật khi trận đã bắt đầu nên không xác nhận được đây là trận Normal: bot không chơi trận này. "
                "Bật bot từ sảnh (chế độ Normal) để bot tự đọc chế độ trước khi vào trận."
            )
        if screen in MODE_GUARDED and self.mode_reader is not None and not self._mode_ok(screen, image):
            return self._event(screen, "wait", "chưa đọc ra chế độ chơi")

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
