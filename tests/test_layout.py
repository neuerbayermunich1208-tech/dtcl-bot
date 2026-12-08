"""Test đổi tỉ lệ sang pixel và kiểm tra layout."""

import pytest

from tftbot.utils.config_loader import ConfigError, load_yaml
from tftbot.vision.layout import (
    Layout,
    Rect,
    get_path,
    pixel_point_to_ratio,
    pixel_rect_to_ratio,
    set_path,
    validate_ratios,
)

DATA = {
    "base_resolution": [1280, 720],
    "buttons": {"accept": [0.5, 0.7]},
    "ocr_regions": {"gold": [0.47, 0.78, 0.05, 0.04]},
    "screens": {"lobby": {"template": "screens/lobby.png", "roi": [0.8, 0.85, 0.18, 0.12]}},
}


@pytest.mark.parametrize("size", [(1280, 720), (1600, 900), (1920, 1080)])
def test_point_scales_with_resolution(size):
    lay = Layout(DATA, size)
    assert lay.point("buttons.accept") == (round(0.5 * size[0]), round(0.7 * size[1]))


def test_rect_and_template_roi():
    lay = Layout(DATA, (1280, 720))
    assert lay.rect("ocr_regions.gold") == Rect(602, 562, 64, 29)
    assert lay.rect("screens.lobby") == Rect(1024, 612, 230, 86)
    assert lay.point("ocr_regions.gold") == Rect(602, 562, 64, 29).center


def test_scale_factor():
    assert Layout(DATA, (1920, 1080)).scale == 1.5


def test_missing_key_message():
    with pytest.raises(KeyError, match="buttons.play"):
        Layout(DATA, (1280, 720)).point("buttons.play")


def test_validate_catches_out_of_range():
    bad = {"a": [1.2, 0.5], "b": [0.9, 0.1, 0.2, 0.1], "c": [[0.1, 0.1], [0.2, -0.1]]}
    errors = validate_ratios(bad)
    assert len(errors) == 3
    with pytest.raises(ConfigError):
        Layout(bad, (1280, 720))


def test_ratio_roundtrip():
    r = pixel_rect_to_ratio(640, 360, 128, 72, (1280, 720))
    assert r == [0.5, 0.5, 0.1, 0.1]
    assert pixel_point_to_ratio(320, 180, (1280, 720)) == [0.25, 0.25]


def test_get_set_path():
    d: dict = {}
    set_path(d, "a.b.c", 1)
    assert get_path(d, "a.b.c") == 1
    assert get_path({"x": [[0.1, 0.2]]}, "x.0") == [0.1, 0.2]


def test_shipped_layout_is_valid():
    Layout(load_yaml("config/layouts/layout_1280x720.yaml"), (1280, 720))
