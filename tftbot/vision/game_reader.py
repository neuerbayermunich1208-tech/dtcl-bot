"""Đọc chỉ số trong trận từ ảnh chụp: vàng, cấp, kinh nghiệm, vòng đấu, máu, tướng trong shop,
số tướng trên bàn cờ và hàng chờ.

Vùng đọc lấy từ layout (`ocr_regions`, `shop.names`, `bench`, `board`). Vùng nào thiếu thì
chỉ số tương ứng là None, bot vẫn chạy tiếp.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, TypeVar

import numpy as np

from tftbot.utils.config_loader import load_yaml
from tftbot.vision.layout import Layout
from tftbot.vision.objects import green_bars, red_bars
from tftbot.vision.ocr import OcrEngine, match_name, parse_int, parse_round, parse_xp, prepare_crop

log = logging.getLogger(__name__)
T = TypeVar("T")


@dataclass(frozen=True)
class Champion:
    """Tướng trong dữ liệu mùa: tên và giá."""

    name: str
    cost: int


def load_champions(path: str | Path = "data/champions.yaml") -> dict[str, Champion]:
    """Nạp danh sách tướng {tên: Champion} từ file dữ liệu mùa."""
    data = load_yaml(path)
    out: dict[str, Champion] = {}
    for cost, names in (data.get("champions") or {}).items():
        for n in names:
            out[str(n)] = Champion(str(n), int(cost))
    return out


@dataclass
class GameState:
    """Ảnh chụp nhanh các chỉ số đọc được trong một khung hình."""

    gold: int | None = None
    level: int | None = None
    xp: tuple[int, int] | None = None
    round: tuple[int, int] | None = None
    hp: int | None = None
    shop: list[str | None] = field(default_factory=lambda: [None] * 5)
    shop_open: bool = False
    bench: list[bool] = field(default_factory=list)  # True = ô hàng chờ có tướng
    board_units: int = 0
    enemies: int = 0  # số thanh máu đỏ trên bàn cờ: > 0 nghĩa là đang giao tranh hoặc có quái

    @property
    def round_text(self) -> str:
        """Vòng đấu dạng '3-2' (hoặc '?')."""
        return f"{self.round[0]}-{self.round[1]}" if self.round else "?"

    def summary(self) -> str:
        """Một dòng tóm tắt để ghi log."""
        shop = ", ".join(n or "-" for n in self.shop) if self.shop_open else "đóng"
        bench = sum(self.bench)
        return (
            f"vòng {self.round_text} | vàng {self.gold} | cấp {self.level} | xp {self.xp} | máu {self.hp} | "
            f"bàn {self.board_units} | địch {self.enemies} | chờ {bench}/{len(self.bench)} | shop: {shop}"
        )


class GameReader:
    """Đọc `GameState` từ ảnh màn hình."""

    def __init__(self, layout: Layout, ocr: OcrEngine, champions: dict[str, Champion]) -> None:
        self.layout = layout
        self.ocr = ocr
        self.champions = champions
        self._missing: set[str] = set()

    def _crop(self, image: np.ndarray, key: str) -> np.ndarray | None:
        try:
            rect = self.layout.rect(key)
        except KeyError:
            if key not in self._missing:
                log.info("Layout chưa có '%s', bỏ qua chỉ số này", key)
                self._missing.add(key)
            return None
        return prepare_crop(rect.crop(image))

    def _value(self, image: np.ndarray, key: str, parse: Callable[[list[str]], T | None]) -> T | None:
        """Đọc nhanh kiểu một dòng; không ra kết quả hợp lệ thì đọc lại kỹ (có dò vùng chữ)."""
        crop = self._crop(image, key)
        if crop is None:
            return None
        value = parse([t.text for t in self.ocr.read_line(crop)])
        if value is None:
            value = parse([t.text for t in self.ocr.read(crop)])
        return value

    def read_shop(self, image: np.ndarray) -> list[str | None]:
        """Tên tướng ở 5 ô shop (None = ô trống hoặc không đọc được)."""
        crops = [self._crop(image, f"shop.names.{i}") for i in range(5)]
        names = [self._name([t.text for t in self.ocr.read_line(c)]) if c is not None else None for c in crops]
        if not any(names):
            return names  # shop đóng: không đọc kỹ lại cho đỡ tốn thời gian
        for i, c in enumerate(crops):
            if names[i] is None and c is not None:
                names[i] = self._name([t.text for t in self.ocr.read(c)])
        return names

    def _name(self, texts: list[str]) -> str | None:
        for t in texts:
            found = match_name(t, self.champions)
            if found:
                return found
        return None

    def read_bench(self, image: np.ndarray) -> list[bool]:
        """Ô nào ở hàng chờ đang có tướng (dựa vào thanh máu xanh phía trên)."""
        try:
            band = self.layout.rect("bench.bar_band")
            slots = [self.layout.ratio_to_point(p) for p in self.layout.raw("bench.slots")]
        except KeyError:
            return []
        bars = green_bars(image, band, min_width=round(25 * self.layout.scale))
        half = (slots[1][0] - slots[0][0]) / 2 if len(slots) > 1 else 40
        return [any(abs(bx - sx) <= half for bx, _ in bars) for sx, _ in slots]

    def count_board(self, image: np.ndarray) -> tuple[int, int]:
        """(Số tướng phe mình, số quân địch/quái) trên bàn cờ, đếm qua thanh máu."""
        try:
            band = self.layout.rect("board.bar_band")
        except KeyError:
            return 0, 0
        s = self.layout.scale
        return len(green_bars(image, band, round(25 * s))), len(red_bars(image, band, round(12 * s)))

    def read(self, image: np.ndarray, with_shop: bool = True) -> GameState:
        """Đọc mọi chỉ số có vùng trong layout."""
        st = GameState()
        st.gold = self._value(image, "ocr_regions.gold", lambda t: parse_int(t, 0, 999))
        st.level = self._value(image, "ocr_regions.level", lambda t: parse_int(t, 1, 11))
        st.xp = self._value(image, "ocr_regions.xp", parse_xp)
        st.round = self._value(image, "ocr_regions.round", parse_round)
        if with_shop:
            st.shop = self.read_shop(image)
            st.shop_open = any(st.shop)
        st.bench = self.read_bench(image)
        st.board_units, st.enemies = self.count_board(image)
        # Ô máu của mình chỉ cố định khi đang giao tranh và shop đóng; lúc khác chỗ đó là dòng
        # của người chơi khác trong bảng xếp hạng, đọc vào sẽ sai.
        if st.enemies > 0 and not st.shop_open:
            st.hp = self._value(image, "ocr_regions.hp", lambda t: parse_int(t, 0, 100))
        return st
