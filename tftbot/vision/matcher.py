"""Khớp ảnh mẫu (template matching) đa tỉ lệ bằng OpenCV.

Ảnh mẫu được cắt ở độ phân giải gốc của layout (1280x720). Khi màn hình thật lớn hơn
(vd. 1920x1080), ảnh mẫu được phóng theo `layout.scale` và thử thêm vài tỉ lệ lân cận
để chịu sai lệch nhỏ của giao diện.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from tftbot.utils.config_loader import resolve_path
from tftbot.vision.layout import Rect

log = logging.getLogger(__name__)

TEMPLATE_ROOT = "assets/templates"
DEFAULT_SCALE_STEPS = (0.95, 1.0, 1.05)


@dataclass(frozen=True)
class Match:
    """Kết quả khớp: điểm (0–1) và vị trí pixel trên ảnh đầy đủ."""

    score: float
    rect: Rect

    @property
    def center(self) -> tuple[int, int]:
        """Tâm vùng khớp."""
        return self.rect.center


class TemplateMatcher:
    """Nạp và cache ảnh mẫu, khớp trong một vùng của ảnh màn hình."""

    def __init__(self, root: str | Path = TEMPLATE_ROOT, scale_steps: tuple[float, ...] = DEFAULT_SCALE_STEPS) -> None:
        self.root = resolve_path(root)
        self.scale_steps = scale_steps
        self._raw: dict[str, np.ndarray] = {}
        self._scaled: dict[tuple[str, float], np.ndarray] = {}

    def load(self, name: str) -> np.ndarray:
        """Đọc ảnh mẫu theo đường dẫn tương đối trong thư mục template (xám)."""
        if name not in self._raw:
            path = self.root / name
            img = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
            if img is None:
                raise FileNotFoundError(f"Không đọc được ảnh mẫu {path}")
            self._raw[name] = img
        return self._raw[name]

    def _template_at(self, name: str, scale: float) -> np.ndarray:
        key = (name, round(scale, 3))
        if key not in self._scaled:
            raw = self.load(name)
            if abs(scale - 1.0) < 1e-3:
                self._scaled[key] = raw
            else:
                h, w = raw.shape[:2]
                size = (max(1, round(w * scale)), max(1, round(h * scale)))
                interp = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
                self._scaled[key] = cv2.resize(raw, size, interpolation=interp)
        return self._scaled[key]

    def match(self, screen: np.ndarray, name: str, roi: Rect | None = None, base_scale: float = 1.0) -> Match | None:
        """Tìm ảnh mẫu `name` trong `roi` của `screen`; trả về kết quả tốt nhất qua các tỉ lệ."""
        region = roi.crop(screen) if roi else screen
        if region.ndim == 3:
            region = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
        ox, oy = (roi.x, roi.y) if roi else (0, 0)
        best: Match | None = None
        for step in self.scale_steps:
            tpl = self._template_at(name, base_scale * step)
            th, tw = tpl.shape[:2]
            if th > region.shape[0] or tw > region.shape[1]:
                continue
            res = cv2.matchTemplate(region, tpl, cv2.TM_CCOEFF_NORMED)
            _, score, _, loc = cv2.minMaxLoc(res)
            if not np.isfinite(score):
                continue
            if best is None or score > best.score:
                best = Match(float(score), Rect(ox + loc[0], oy + loc[1], tw, th))
        return best

    def find(
        self, screen: np.ndarray, name: str, roi: Rect | None, threshold: float, base_scale: float = 1.0
    ) -> Match | None:
        """Như `match` nhưng chỉ trả về khi điểm đạt ngưỡng."""
        m = self.match(screen, name, roi, base_scale)
        if m and m.score >= threshold:
            return m
        return None
