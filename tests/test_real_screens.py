"""Nhận diện màn hình trên ảnh chụp thật (tests/fixtures/screens/, MuMu 1280x720, game tiếng Anh).

Tên file cho biết màn hình đúng: `<màn hình>_<số>.png`. Các tên phụ:
- carousel_opening_* (vòng mở đầu 1-1): coi là carousel. Luật carousel có thêm template
  khung nút góc trên trái, chung cho mọi màn trong trận, ưu tiên thấp nhất trong trận.
- loading_exit_* (màn tải lúc thoát trận): coi là loading.
- combat_2/combat_3 là lúc giao tranh nhưng shop vẫn mở: chấp nhận planning hoặc combat,
  vì bot xử lý hai màn này như nhau (cùng là trong trận).

Tên người chơi trong ảnh đã được che bằng ô xám.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import pytest

from tftbot.vision.layout import load_layout
from tftbot.vision.screen_detector import Screen, ScreenDetector

FIXTURES = Path(__file__).parent / "fixtures" / "screens"
ALIASES = {"carousel_opening": Screen.CAROUSEL, "loading_exit": Screen.LOADING}
ALSO_OK = {"combat_2": {Screen.PLANNING}, "combat_3": {Screen.PLANNING}}


def expected(stem: str) -> set[Screen]:
    """Màn hình hợp lệ cho một file fixture, suy từ tên file."""
    prefix = stem.rsplit("_", 1)[0]
    screen = ALIASES.get(prefix) or Screen(prefix)
    return {screen} | ALSO_OK.get(stem, set())


IMAGES = sorted(FIXTURES.glob("*.png"))


@pytest.fixture(scope="module")
def detector() -> ScreenDetector:
    return ScreenDetector(load_layout((1280, 720)))


def test_has_fixtures() -> None:
    assert len(IMAGES) >= 20


@pytest.mark.parametrize("path", IMAGES, ids=[p.stem for p in IMAGES])
def test_detects_real_screen(detector: ScreenDetector, path: Path) -> None:
    img = cv2.imread(str(path))
    assert img is not None
    det = detector.detect(img)
    assert det.screen in expected(path.stem), f"{path.name}: nhận ra {det.screen.value} ({det.score:.2f})"
