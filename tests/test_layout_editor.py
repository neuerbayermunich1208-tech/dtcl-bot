"""Test phần logic của tool calibrate."""

from pathlib import Path

import cv2
import numpy as np
import pytest

from tftbot.tools.layout_editor import (
    draw_layout,
    expand_ratio_rect,
    iter_shapes,
    normalize_template_name,
    save_layout_updates,
    save_template,
    to_base_resolution,
)
from tftbot.utils.config_loader import load_yaml


def test_to_base_resolution():
    assert to_base_resolution(np.zeros((1080, 1920, 3), np.uint8)).shape == (720, 1280, 3)


def test_expand_ratio_rect_clamps():
    assert expand_ratio_rect([0.4, 0.4, 0.2, 0.2], 0.5) == [0.3, 0.3, 0.4, 0.4]
    assert expand_ratio_rect([0.0, 0.9, 0.2, 0.1], 0.5) == [0.0, 0.85, 0.3, 0.15]


@pytest.mark.parametrize(
    "raw,expected",
    [("buttons/accept", "buttons/accept.png"), ("\\screens\\lobby.PNG", "screens/lobby.png"), ("../../x", "x.png")],
)
def test_normalize_template_name(raw, expected):
    assert normalize_template_name(raw) == expected


def test_save_template(tmp_path: Path):
    img = np.zeros((720, 1280, 3), np.uint8)
    img[100:150, 200:260] = 255
    path = save_template(img, (200, 100, 60, 50), "buttons/ok", tmp_path)
    saved = cv2.imread(str(path))
    assert saved.shape == (50, 60, 3) and saved.min() == 255


def test_save_layout_updates_keeps_comments(tmp_path: Path):
    p = tmp_path / "layout.yaml"
    p.write_text("# chu thich quan trong\nbase_resolution: [1280, 720]\nbuttons: {}\n", encoding="utf-8")
    save_layout_updates(
        p,
        {"buttons.accept": [0.5, 0.7], "screens.lobby": {"template": "screens/lobby.png", "roi": [0.1, 0.1, 0.2, 0.2]}},
    )
    text = p.read_text(encoding="utf-8")
    assert "# chu thich quan trong" in text
    assert "accept: [0.5, 0.7]" in text
    data = load_yaml(p)
    assert data["screens"]["lobby"]["roi"] == [0.1, 0.1, 0.2, 0.2]


def test_iter_shapes_and_draw():
    data = {"base_resolution": [1280, 720], "a": [0.1, 0.1], "b": {"roi": [0.2, 0.2, 0.1, 0.1], "template": "x.png"}}
    shapes = list(iter_shapes(data))
    assert ("a", "point", [0.1, 0.1]) in shapes
    assert ("b.roi", "rect", [0.2, 0.2, 0.1, 0.1]) in shapes
    img = np.zeros((720, 1280, 3), np.uint8)
    out = draw_layout(img, data)
    assert out.any() and not img.any()
