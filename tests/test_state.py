"""Test state machine điều hướng bằng nhận diện giả và đồng hồ giả."""

import numpy as np
import pytest

from tftbot.core.executor import DryRunExecutor
from tftbot.core.state import GameFlow, StuckError
from tftbot.utils.config_loader import FlowConfig
from tftbot.vision.layout import Layout
from tftbot.vision.screen_detector import Detection, Screen

IMG = np.zeros((720, 1280, 3), np.uint8)
LAYOUT = Layout(
    {
        "buttons": {
            "play": [0.9, 0.9],
            "normal_mode": [0.4, 0.3],
            "find_match": [0.8, 0.9],
            "accept": [0.5, 0.7],
            "exit_game": [0.5, 0.85],
            "play_again": [0.45, 0.88],
            "close_popup": [0.95, 0.05],
            "augment_middle": [0.5, 0.5],
        }
    },
    (1280, 720),
)


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def _flow(layout=LAYOUT, **cfg):
    clock = Clock()
    ex = DryRunExecutor()
    finished = []
    flow = GameFlow(
        detector=None,  # type: ignore[arg-type]
        layout=layout,
        executor=ex,
        cfg=FlowConfig(**cfg),
        on_game_finished=lambda: finished.append(1),
        clock=clock,
    )
    return flow, ex, clock, finished


def step(flow, screen):
    return flow.step(IMG, Detection(screen, 0.95))


def test_full_game_cycle():
    flow, ex, clock, finished = _flow()
    seq = [
        Screen.LOBBY, Screen.MODE_PICK, Screen.MODE_SELECT, Screen.QUEUE, Screen.ACCEPT, Screen.LOADING,
        Screen.CAROUSEL, Screen.PLANNING, Screen.COMBAT, Screen.AUGMENT, Screen.GAME_OVER, Screen.POST_GAME,
    ]
    for s in seq:
        step(flow, s)
        clock.t += 1
    labels = [a[1] for a in ex.actions]
    assert labels == [
        "buttons.play", "buttons.normal_mode", "buttons.find_match", "buttons.accept", "chọn lõi giữa",
        "buttons.exit_game", "buttons.play_again",
    ]
    assert finished == [1]
    assert ex.actions[0][2:] == (1152, 648)


def test_waits_between_retries_then_escapes():
    flow, ex, clock, _ = _flow(timeouts_s={"accept": 20}, max_retries=3, max_escapes=1)
    step(flow, Screen.ACCEPT)
    assert len(ex.actions) == 1
    clock.t += 2
    step(flow, Screen.ACCEPT)
    assert len(ex.actions) == 1  # chưa tới lúc bấm lại
    for _ in range(3):
        clock.t += 5
        step(flow, Screen.ACCEPT)
    assert len(ex.actions) == 4  # 1 lần đầu + 3 lần thử lại
    clock.t += 5
    ev = step(flow, Screen.ACCEPT)
    assert ev.action.startswith("escape")
    # Sau lần thoát kẹt, màn hình vẫn không đổi: lại thử 3 lần rồi dừng hẳn.
    with pytest.raises(StuckError):
        for _ in range(10):
            clock.t += 5
            step(flow, Screen.ACCEPT)
    assert len(ex.actions) == 8


def test_unknown_escape_sequence():
    flow, ex, clock, _ = _flow(unknown_timeout_s=10, max_escapes=2)
    step(flow, Screen.UNKNOWN)
    clock.t += 11
    assert step(flow, Screen.UNKNOWN).action == "escape:close_popup"
    clock.t += 11
    assert step(flow, Screen.UNKNOWN).action == "escape:back"
    clock.t += 11
    with pytest.raises(StuckError):
        step(flow, Screen.UNKNOWN)


def test_escape_counter_resets_on_known_screen():
    flow, ex, clock, _ = _flow(unknown_timeout_s=10, max_escapes=1)
    step(flow, Screen.UNKNOWN)
    clock.t += 11
    step(flow, Screen.UNKNOWN)
    step(flow, Screen.LOBBY)
    assert flow.escapes == 0


def test_missing_button_waits():
    flow, ex, clock, _ = _flow(layout=Layout({"buttons": {}}, (1280, 720)))
    ev = step(flow, Screen.LOBBY)
    assert ev.action == "wait" and "buttons.play" in ev.detail
    assert ex.actions == []


def test_queue_only_waits_until_timeout():
    flow, ex, clock, _ = _flow(timeouts_s={"queue": 60})
    step(flow, Screen.QUEUE)
    clock.t += 30
    assert step(flow, Screen.QUEUE).action == "wait"
    clock.t += 31
    assert step(flow, Screen.QUEUE).action.startswith("escape")


def test_no_escape_when_planning_lasts_long():
    """Giao tranh có shop mở cũng nhận thành planning, nên ở lâu không được thoát kẹt."""
    flow, ex, clock, _ = _flow()
    step(flow, Screen.PLANNING)
    clock.t += 1000
    ev = step(flow, Screen.PLANNING)
    assert not ev.action.startswith("escape")
    assert ex.actions == []


def test_never_back_in_game():
    """Trong trận, Back mở bảng Cài đặt có nút đầu hàng: thoát kẹt chỉ được bấm X."""
    layout = Layout({"buttons": {**LAYOUT.data["buttons"], "close_popup_ingame": [0.85, 0.19]}}, (1280, 720))
    flow, ex, clock, _ = _flow(layout=layout)
    step(flow, Screen.LOADING)
    step(flow, Screen.UNKNOWN)
    for _ in range(4):
        clock.t += 1000
        ev = step(flow, Screen.UNKNOWN)
        assert ev.action == "escape:close_popup"
    assert all(a[0] != "back" for a in ex.actions)


# ---- chỉ chơi Normal -------------------------------------------------------------------

def test_classify_mode_text() -> None:
    from tftbot.core.state import classify_mode

    assert classify_mode("NORMAL") == "normal"
    assert classify_mode("NORMAI") == "normal"          # OCR đọc nhầm một chữ
    assert classify_mode("Thường") == "normal"
    assert classify_mode("RANKED") == "ranked"
    assert classify_mode("Xếp Hạng") == "ranked"
    assert classify_mode("") == "unknown"
    assert classify_mode("DOUBLE UP") == "unknown"


def test_ranked_mode_stops_before_find_match_accept_and_play_again() -> None:
    from tftbot.core.state import ModeRefused

    for screen in (Screen.MODE_SELECT, Screen.QUEUE, Screen.ACCEPT, Screen.POST_GAME):
        flow, ex, clock, _ = _flow()
        flow.mode_reader = lambda img: "RANKED"
        with pytest.raises(ModeRefused, match="Xếp hạng"):
            step(flow, screen)
        assert not ex.actions                            # không bấm gì cả


def test_normal_mode_is_played_and_unreadable_mode_stops_after_a_few_tries() -> None:
    from tftbot.core.state import ModeRefused

    flow, ex, clock, _ = _flow()
    flow.mode_reader = lambda img: "NORMAL"
    assert step(flow, Screen.MODE_SELECT).action == "tap:buttons.find_match"
    flow, ex, clock, _ = _flow()
    flow.mode_reader = lambda img: ""
    for _ in range(5):
        assert step(flow, Screen.ACCEPT).action == "wait"
    with pytest.raises(ModeRefused, match="Không đọc được"):
        step(flow, Screen.ACCEPT)
    assert not ex.actions


def test_mode_label_read_on_real_screens() -> None:
    pytest.importorskip("rapidocr")
    import cv2

    from tftbot.core.state import classify_mode
    from tftbot.vision.game_reader import GameReader
    from tftbot.vision.layout import load_layout
    from tftbot.vision.ocr import RapidOcrEngine

    reader = GameReader(load_layout((1280, 720)), RapidOcrEngine(), {})
    for name in ("mode_select_1", "queue_1", "accept_1", "post_game_1"):
        img = cv2.imread(f"tests/fixtures/screens/{name}.png")
        assert classify_mode(reader.read_mode(img)) == "normal", name


def test_game_started_without_confirmed_normal_is_not_played() -> None:
    """Trận thử 17: bot dừng ở màn chấp nhận RANKED, được bật lại, trận được chấp nhận bằng tay."""
    from tftbot.core.state import ModeRefused

    flow, ex, clock, _ = _flow()
    flow.mode_reader = lambda img: ""
    assert step(flow, Screen.LOADING).action == "wait"   # có thể là màn tải lúc mở game (09/12 11:45)
    with pytest.raises(ModeRefused, match="Normal"):
        step(flow, Screen.CAROUSEL)
    # đọc ra NORMAL ở màn chấp nhận thì trận đó chơi bình thường; hết trận phải đọc lại
    flow, ex, clock, finished = _flow()
    flow.mode_reader = lambda img: "NORMAL"
    step(flow, Screen.ACCEPT)
    step(flow, Screen.LOADING)
    step(flow, Screen.PLANNING)
    step(flow, Screen.POST_GAME)
    assert finished and flow.mode_confirmed       # màn hết trận NORMAL cũng xác nhận cho trận sau
    flow.mode_reader = lambda img: ""
    flow.mode_confirmed = False
    with pytest.raises(ModeRefused):
        step(flow, Screen.CAROUSEL)


def test_mode_read_on_unrecognised_screen_before_the_game() -> None:
    """09/12 11:45: màn sảnh/hàng chờ không nhận ra 17 giây rồi vào trận; vẫn phải đọc được chữ chế độ."""
    from tftbot.core.state import ModeRefused

    flow, ex, clock, _ = _flow()
    flow.mode_reader = lambda img: "NORMAL"
    assert step(flow, Screen.UNKNOWN).action == "wait"
    assert flow.mode_confirmed
    step(flow, Screen.LOADING)                       # trận Normal: chơi bình thường
    flow, ex, clock, _ = _flow()
    flow.mode_reader = lambda img: "RANKED"
    with pytest.raises(ModeRefused, match="Xếp hạng"):
        step(flow, Screen.UNKNOWN)
    # đã xác nhận Normal rồi đổi sang Xếp hạng ở màn chưa nhận ra: vẫn dừng
    flow, ex, clock, _ = _flow()
    flow.mode_reader = lambda img: "NORMAL"
    step(flow, Screen.UNKNOWN)
    flow.mode_reader = lambda img: "RANKED"
    clock.t += 2
    with pytest.raises(ModeRefused):
        step(flow, Screen.UNKNOWN)
    # đọc không ra thì không xác nhận; vào trận vẫn bị từ chối
    flow, ex, clock, _ = _flow()
    flow.mode_reader = lambda img: ""
    step(flow, Screen.UNKNOWN)
    step(flow, Screen.LOADING)
    with pytest.raises(ModeRefused, match="Normal"):
        step(flow, Screen.PLANNING)
    # trong trận: không đọc thử (màn trong trận không có chữ chế độ)
    flow, ex, clock, _ = _flow()
    flow.mode_reader = lambda img: "NORMAL"
    step(flow, Screen.ACCEPT)
    step(flow, Screen.PLANNING)
    calls = []
    flow.mode_reader = lambda img: calls.append(1) or "RANKED"
    clock.t += 5
    step(flow, Screen.UNKNOWN)
    assert not calls


def test_game_boot_loading_bar_then_normal_lobby_is_played() -> None:
    """09/12 11:45: MuMu vừa mở, thanh tải lúc khởi động game bị nhận là màn tải trận."""
    flow, ex, clock, _ = _flow()
    texts = iter(["", "", "NORMAL"])
    flow.mode_reader = lambda img: next(texts, "NORMAL")
    assert step(flow, Screen.UNKNOWN).action == "wait"
    assert step(flow, Screen.LOADING).action == "wait"
    clock.t += 2
    step(flow, Screen.UNKNOWN)
    assert step(flow, Screen.MODE_SELECT).action == "tap:buttons.find_match"
    step(flow, Screen.ACCEPT)
    step(flow, Screen.LOADING)
    step(flow, Screen.PLANNING)                     # đã đọc ra Normal: chơi
