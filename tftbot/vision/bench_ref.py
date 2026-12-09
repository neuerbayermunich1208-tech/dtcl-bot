"""Nhận ô hàng chờ có tướng bằng cách so với nền ô trống, không dựa vào thanh máu.

Thanh máu ở hàng chờ bị ẩn lúc giao tranh và lúc chuyển cảnh, và có khi bị bảng chú thích che, nên đếm theo
thanh máu hay thiếu. Ở đây mỗi ô có một mẫu nền chụp lúc ô đó chắc chắn trống (đầu trận), sau đó ô nào khác
mẫu nhiều thì có tướng. Đo trên ảnh thật trận thử 11 (18 ảnh sân nhà, cả chuẩn bị lẫn giao tranh): 162/162
ô đúng; ô trống lệch tối đa 0.035, ô có tướng ít nhất 0.182, ngưỡng 0.09.

Chỉ dùng được ở sân nhà: sang sân đối thủ nền khác và hàng chờ lệch nửa ô. Vì vậy mẫu kèm hai dải nền ở hai
đầu hàng chờ; cả hai dải không khớp thì coi như không phải sân nhà và trả None (bên gọi dùng cách khác).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

import numpy as np

from tftbot.vision.layout import Layout

BODY_Y = (0.792, 0.910)       # vùng thân tướng: y 570–655 ở ảnh cao 720 (không lấn lên chỗ thanh máu)
BODY_HALF_W = 22 / 1280       # nửa bề rộng vùng so, theo bề rộng ảnh
DIFF = 60                     # một điểm ảnh "khác nền" khi kênh màu lệch nhiều nhất vượt mức này
FRAC = 0.09                   # ô có tướng khi tỉ lệ điểm khác nền vượt mức này
STABLE_FRAC = 0.05            # hai lần chụp ô trống phải giống nhau tới mức này mới nhận làm mẫu
EDGE_OFFSET = 54 / 1280       # tâm dải nền nằm ngoài ô đầu/cuối bấy nhiêu


def _frac(a: np.ndarray, b: np.ndarray) -> float:
    if a.shape != b.shape or a.size == 0:
        return 1.0
    return float((np.abs(a.astype(np.int16) - b.astype(np.int16)).max(axis=2) > DIFF).mean())


@dataclass
class BenchRef:
    """Mẫu nền ô trống của hàng chờ ở sân nhà, học lại mỗi trận."""

    layout: Layout
    refs: dict[int, np.ndarray] = field(default_factory=dict)
    edges: list[np.ndarray] = field(default_factory=list)       # dải nền trái, phải lúc học
    _cand: dict[int, np.ndarray] = field(default_factory=dict)  # mẫu chờ xác nhận (cần 2 lần chụp giống nhau)

    def reset(self) -> None:
        self.refs.clear()
        self.edges.clear()
        self._cand.clear()

    def _xs(self) -> list[int]:
        return [self.layout.ratio_to_point(p)[0] for p in self.layout.raw("bench.slots")]

    def _patch(self, image: np.ndarray, cx: float) -> np.ndarray:
        h, w = image.shape[:2]
        half = BODY_HALF_W * w
        x0, x1 = max(0, int(round(cx - half))), min(w, int(round(cx + half)))
        return image[int(round(BODY_Y[0] * h)): int(round(BODY_Y[1] * h)), x0:x1].copy()

    def _edges(self, image: np.ndarray) -> list[np.ndarray]:
        xs = self._xs()
        off = EDGE_OFFSET * image.shape[1]
        return [self._patch(image, xs[0] - off), self._patch(image, xs[-1] + off)]

    def learn(self, image: np.ndarray, empty_slots: Iterable[int]) -> None:
        """Học mẫu cho các ô đang trống. Mỗi ô chỉ nhận khi hai lần gọi liền nhau chụp ra giống nhau (ô
        có tướng đang cử động thì hai lần chụp khác nhau), và chỉ học một lần mỗi trận."""
        try:
            xs = self._xs()
        except KeyError:
            return
        empty = set(empty_slots)
        for i in list(self._cand):
            if i not in empty:
                del self._cand[i]
        learned = False
        for i in empty:
            if i in self.refs or not 0 <= i < len(xs):
                continue
            patch = self._patch(image, xs[i])
            prev = self._cand.get(i)
            if prev is not None and _frac(patch, prev) <= STABLE_FRAC:
                self.refs[i] = patch
                del self._cand[i]
                learned = True
            else:
                self._cand[i] = patch
        if learned and not self.edges:
            self.edges = self._edges(image)

    def drop(self, slot: int) -> None:
        """Bỏ mẫu của một ô (khi thấy mẫu sai, vd. thanh máu hiện rõ mà mẫu bảo ô trống)."""
        self.refs.pop(slot, None)
        self._cand.pop(slot, None)

    def at_home(self, image: np.ndarray) -> bool:
        """Ảnh này có phải sân nhà (hai dải nền ở hai đầu hàng chờ khớp với lúc học) không."""
        if not self.edges:
            return False
        # một dải khớp là đủ: linh thú của mình hay đứng che mất một đầu hàng chờ
        return any(_frac(a, b) <= FRAC for a, b in zip(self._edges(image), self.edges))

    def occupied(self, image: np.ndarray) -> list[bool | None] | None:
        """Từng ô: True có tướng, False trống, None chưa có mẫu cho ô đó. Trả None nếu chưa học được gì
        hoặc ảnh không phải sân nhà."""
        if not self.refs or not self.at_home(image):
            return None
        xs = self._xs()
        return [
            (_frac(self._patch(image, x), self.refs[i]) > FRAC) if i in self.refs else None
            for i, x in enumerate(xs)
        ]
