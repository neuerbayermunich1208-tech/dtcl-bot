"""Test khớp ảnh mẫu và nhận diện màn hình bằng ảnh tổng hợp."""

from pathlib import Path

import cv2
import numpy as np
import pytest

from tftbot.utils.config_loader import ConfigError
from tftbot.vision.layout import Layout, Rect
from tftbot.vision.matcher import TemplateMatcher
from tftbot.vision.screen_detector import Screen, ScreenDetector, parse_rules


def _pattern(w: int, h: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    small = rng.integers(0, 255, (max(2, h // 6), max(2, w // 6), 3), dtype=np.uint8)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)


def _screen_with(patch: np.ndarray, x: int, y: int, size=(1280, 720)) -> np.ndarray:
    img = np.full((size[1], size[0], 3), 40, np.uint8)
    img[y : y + patch.shape[0], x : x + patch.shape[1]] = patch
    return img


@pytest.fixture
def templates(tmp_path: Path) -> Path:
    (tmp_path / "buttons").mkdir()
    cv2.imwrite(str(tmp_path / "buttons" / "accept.png"), _pattern(120, 48, 1))
    cv2.imwrite(str(tmp_path / "buttons" / "play.png"), _pattern(96, 40, 2))
    return tmp_path


def test_match_exact_location(templates: Path):
    m = TemplateMatcher(templates)
    screen = _screen_with(cv2.imread(str(templates / "buttons/accept.png")), 580, 470)
    res = m.find(screen, "buttons/accept.png", None, 0.9)
    assert res and res.rect == Rect(580, 470, 120, 48) and res.score > 0.99


def test_match_scaled_screen(templates: Path):
    m = TemplateMatcher(templates)
    patch = cv2.imread(str(templates / "buttons/accept.png"))
    big = cv2.resize(patch, (180, 72), interpolation=cv2.INTER_NEAREST)
    screen = _screen_with(big, 870, 705, (1920, 1080))
    res = m.find(screen, "buttons/accept.png", Rect(700, 600, 500, 300), 0.8, base_scale=1.5)
    assert res is not None
    assert abs(res.rect.x - 870) <= 3 and abs(res.rect.y - 705) <= 3


def test_no_match_below_threshold(templates: Path):
    m = TemplateMatcher(templates)
    screen = _screen_with(cv2.imread(str(templates / "buttons/play.png")), 100, 100)
    assert m.find(screen, "buttons/accept.png", None, 0.9) is None


def test_missing_template(templates: Path):
    with pytest.raises(FileNotFoundError):
        TemplateMatcher(templates).load("khong_co.png")


def _layout(size=(1280, 720)) -> Layout:
    return Layout(
        {
            "base_resolution": [1280, 720],
            "match_threshold": 0.85,
            "screens": {
                "accept": {"template": "buttons/accept.png", "roi": [0.4, 0.6, 0.2, 0.15], "priority": 5},
                "lobby": {"template": ["buttons/play.png"], "roi": [0.0, 0.0, 0.3, 0.3]},
            },
        },
        size,
    )


def test_detector_finds_screen(templates: Path):
    det = ScreenDetector(_layout(), TemplateMatcher(templates))
    screen = _screen_with(cv2.imread(str(templates / "buttons/accept.png")), 580, 470)
    d = det.detect(screen)
    assert d.screen is Screen.ACCEPT and d.score > 0.99


def test_detector_priority_wins(templates: Path):
    det = ScreenDetector(_layout(), TemplateMatcher(templates))
    screen = _screen_with(cv2.imread(str(templates / "buttons/play.png")), 50, 50)
    screen[470:518, 580:700] = cv2.imread(str(templates / "buttons/accept.png"))
    assert det.detect(screen).screen is Screen.ACCEPT


def test_detector_unknown(templates: Path):
    det = ScreenDetector(_layout(), TemplateMatcher(templates))
    d = det.detect(np.zeros((720, 1280, 3), np.uint8))
    assert d.screen is Screen.UNKNOWN


def test_parse_rules_validation():
    bad = Layout({"screens": {"lobby": {"template": "x.png"}}}, (1280, 720))
    with pytest.raises(ConfigError):
        parse_rules(bad)
    odd = Layout({"screens": {"khong_biet": {"template": "x.png", "roi": [0, 0, 1, 1]}}}, (1280, 720))
    assert parse_rules(odd) == []


def test_own_bar_spans_merges_cut_bars_and_keeps_short_ones() -> None:
    import cv2
    import numpy as np

    from tftbot.vision.objects import Rect, own_bar_spans

    green = cv2.cvtColor(np.uint8([[[60, 220, 220]]]), cv2.COLOR_HSV2BGR)[0, 0]
    img = np.zeros((720, 1280, 3), np.uint8)
    img[300:304, 400:434] = green   # thanh bị icon đồ cắt đôi: 34 px + 17 px, hở 6 px
    img[300:304, 440:457] = green
    img[288:292, 700:717] = green   # thanh hàng trên bị khung tỉ lệ che, còn 17 px
    img[283:295, 815:828] = green   # chấm tròn xanh của khung tỉ lệ: cao 12 px, không phải thanh máu
    img[400:404, 500:553] = green   # thanh thường
    img[400:404, 590:643] = green   # thanh của tướng bên cạnh, hở 37 px: không ghép
    spans = own_bar_spans(img, Rect(0, 0, 1280, 720), 1.0)
    assert sorted((x0, x1) for x0, x1, _ in spans) == [(400, 457), (500, 553), (590, 643), (700, 717)]
