"""Đọc bệ đồ bên trái (M5): ô nào trống, ô nào có đồ thành phần gì."""

from __future__ import annotations

import logging
from collections.abc import Mapping

import cv2
import numpy as np

from tftbot.vision.layout import Layout
from tftbot.vision.objects import MultiMatcher

log = logging.getLogger(__name__)

UNKNOWN_ITEM = "?"  # có đồ nhưng không khớp ảnh mẫu nào (đồ hoàn chỉnh, ấn, đe, hoặc thiếu ảnh mẫu)
EMPTY_STD = 25.0     # ô trống là nền bàn cờ, ít chi tiết


class ItemBenchReader:
    """So từng ô bệ đồ với ảnh mẫu đồ thành phần."""

    def __init__(
        self,
        layout: Layout,
        templates: Mapping[str, str],
        matcher: MultiMatcher | None = None,
        threshold: float = 0.7,
        skip_top: Mapping[str, int] | None = None,
    ) -> None:
        self.layout = layout
        self.skip_top = dict(skip_top or {})  # bỏ phần trên ảnh mẫu (ô số đếm thay đổi)
        self.matcher = matcher or MultiMatcher()
        self.threshold = threshold
        self.templates = {k: t for k, t in templates.items() if t and self.matcher.available(t)}
        missing = sorted(set(templates) - set(self.templates))
        if missing:
            log.info("Bệ đồ: chưa có ảnh mẫu cho %s (bot sẽ bỏ qua các món này)", ", ".join(missing))

    def slots(self) -> list[tuple[int, int]]:
        """Tâm các ô bệ đồ theo pixel (rỗng nếu layout chưa có)."""
        try:
            return [self.layout.ratio_to_point(p) for p in self.layout.raw("item_bench.slots")]
        except KeyError:
            return []

    def _half(self) -> int:
        return max(4, round(float(self.layout.raw("item_bench.size")) * self.layout.size[0] / 2))

    def _crop(self, image: np.ndarray, center: tuple[int, int], pad: int = 0) -> np.ndarray:
        half = self._half() + pad
        x, y = center
        return image[max(0, y - half): y + half, max(0, x - half): x + half]

    def framed(self, image: np.ndarray, center: tuple[int, int]) -> bool:
        """Ô có đồ thì có khung: một vạch đen rồi vạch vàng đồng ở mép trái (~32 px từ tâm ở 1280 rộng)."""
        k = self.layout.size[0] / 1280
        x, y = center
        y0, y1 = max(0, y - round(20 * k)), y + round(20 * k)

        def col(dx: int) -> np.ndarray:
            xx = x + round(dx * k)
            if xx < 0 or xx >= image.shape[1]:
                return np.zeros(3)
            return image[y0:y1, xx].astype(float).mean(axis=0)

        dark = min(float(col(dx).max()) for dx in (-33, -32, -31))
        gold = max(float(col(dx)[2] - col(dx)[0]) for dx in (-31, -30, -29, -28))
        return dark < 30 and gold >= 35

    def read(self, image: np.ndarray) -> list[str | None]:
        """Mỗi ô: tên đồ thành phần (khóa trong items.yaml), '?' nếu có đồ lạ, None nếu trống."""
        out: list[str | None] = []
        side = 2 * self._half()
        pad = max(2, side // 8)  # cho phép lệch vài pixel so với tâm ô đo được
        for c in self.slots():
            crop = self._crop(image, c)
            if crop.size == 0 or float(crop.std()) < EMPTY_STD or not self.framed(image, c):
                out.append(None)
                continue
            wide = self._crop(image, c, pad)
            best, best_score = UNKNOWN_ITEM, self.threshold
            for key, name in self.templates.items():
                tpl = cv2.resize(self.matcher._load(name), (side, side), interpolation=cv2.INTER_AREA)
                if (top := self.skip_top.get(key)):
                    tpl = tpl[round(top * side / 48):]
                if tpl.shape[0] > wide.shape[0] or tpl.shape[1] > wide.shape[1]:
                    continue
                score = float(cv2.matchTemplate(wide, tpl, cv2.TM_CCOEFF_NORMED).max())
                if score >= best_score:
                    best, best_score = key, score
            out.append(best)
        return out
