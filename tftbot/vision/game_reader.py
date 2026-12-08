"""Đọc chỉ số trong trận từ ảnh chụp: vàng, cấp, kinh nghiệm, vòng đấu, máu, tướng trong shop,
số tướng trên bàn cờ và hàng chờ.

Vùng đọc lấy từ layout (`ocr_regions`, `shop.names`, `bench`, `board`). Vùng nào thiếu thì
chỉ số tương ứng là None, bot vẫn chạy tiếp.
"""

from __future__ import annotations

import difflib
import logging
import re
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, TypeVar

import cv2
import numpy as np

from tftbot.utils.config_loader import load_yaml
from tftbot.vision.layout import Layout
from tftbot.vision.objects import UnitBar, green_bars, own_bar_spans, own_units, red_bars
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
    bench_stars: list[int | None] = field(default_factory=list)  # M5: số sao từng ô hàng chờ (None = trống/không rõ)
    board_bars: list[UnitBar] = field(default_factory=list)  # M5: thanh máu + sao của tướng trên bàn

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


# Số XP cần để lên cấp tiếp → cấp hiện tại (đo trên máy thật 2026-12-08: 2/6/10/20/36/60;
# 68 và 68+ của cấp 8, 9 theo luật mùa hiện tại, chưa thấy tận mắt).
XP_NEED_TO_LEVEL: dict[int, int] = {2: 2, 6: 3, 10: 4, 20: 5, 36: 6, 60: 7, 68: 8, 84: 9}


def _norm_player(name: str) -> str:
    """Chuẩn hóa tên người chơi để so: bỏ dấu tiếng Việt, khoảng trắng, ký hiệu (OCR hay rớt dấu)."""
    text = unicodedata.normalize("NFD", name.lower()).replace("đ", "d")
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]", "", text.replace("l", "i"))


CACHE_TTL_S = 3.0  # kết quả OCR đã nhớ của một vùng chỉ dùng lại trong bấy nhiêu giây


def same_crop(a: np.ndarray, b: np.ndarray) -> bool:
    """Hai vùng ảnh coi như giống hệt: cùng kích thước và gần như không điểm ảnh nào lệch đáng kể.
    Ngưỡng chặt (0,2% điểm ảnh) để một chữ số đổi cũng bị coi là khác."""
    if a.shape != b.shape:
        return False
    diff = cv2.absdiff(a, b)
    return int(np.count_nonzero(diff > 24)) <= a.size * 0.002


class GameReader:
    """Đọc `GameState` từ ảnh màn hình."""

    def __init__(
        self, layout: Layout, ocr: OcrEngine, champions: dict[str, Champion],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.layout = layout
        self.ocr = ocr
        self.champions = champions
        self.clock = clock
        self._missing: set[str] = set()
        # Đệm theo ảnh: vùng nào (ô tên shop, vàng, cấp, vòng) giống hệt lần đọc trước thì dùng lại kết quả,
        # không OCR lại. Trận thử 14: mỗi nhịp mất 2–3,5 giây, gần hết là OCR lại những vùng không đổi.
        # Kết quả chỉ được dùng lại trong CACHE_TTL_S giây (một lần đọc sai không bám mãi), và bộ não gọi `forget`
        # sau khi mua/roll/mua XP hay khi sang trận mới.
        self._cache: dict[str, tuple[np.ndarray, object, float]] = {}

    def _crop(self, image: np.ndarray, key: str) -> np.ndarray | None:
        try:
            rect = self.layout.rect(key)
        except KeyError:
            if key not in self._missing:
                log.info("Layout chưa có '%s', bỏ qua chỉ số này", key)
                self._missing.add(key)
            return None
        return prepare_crop(rect.crop(image))

    def _cached(self, key: str, crop: np.ndarray, compute: Callable[[], T]) -> T:
        """Kết quả của `compute` cho vùng `key`; vùng ảnh giống hệt lần trước thì trả lại kết quả cũ."""
        now = self.clock()
        hit = self._cache.get(key)
        if hit is not None and now - hit[2] <= CACHE_TTL_S and same_crop(hit[0], crop):
            return hit[1]  # type: ignore[return-value]
        value = compute()
        self._cache[key] = (crop, value, now)
        return value

    def forget(self, *prefixes: str) -> None:
        """Bỏ kết quả đã nhớ của các vùng có khóa bắt đầu bằng một trong `prefixes` (không truyền gì = bỏ hết)."""
        if not prefixes:
            self._cache.clear()
            return
        for key in [k for k in self._cache if k.startswith(prefixes)]:
            del self._cache[key]

    def _value(self, image: np.ndarray, key: str, parse: Callable[[list[str]], T | None]) -> T | None:
        """Đọc nhanh kiểu một dòng; không ra kết quả hợp lệ thì đọc lại kỹ (có dò vùng chữ)."""
        crop = self._crop(image, key)
        if crop is None:
            return None

        def compute() -> T | None:
            value = parse([t.text for t in self.ocr.read_line(crop)])
            if value is None:
                value = parse([t.text for t in self.ocr.read(crop)])
            return value

        return self._cached(key, crop, compute)

    def read_mode(self, image: np.ndarray) -> str:
        """Chữ chế độ chơi ở góc trên trái (NORMAL, RANKED...). Chuỗi rỗng nếu không đọc được."""
        crop = self._crop(image, "ocr_regions.mode_label")
        if crop is None:
            return ""
        texts = [t.text for t in self.ocr.read_line(crop)] or [t.text for t in self.ocr.read(crop)]
        return " ".join(texts).strip()

    def read_shop(self, image: np.ndarray) -> list[str | None]:
        """Tên tướng ở 5 ô shop (None = ô trống hoặc không đọc được).

        Tên nằm ở 5 ô cố định nên chỉ cần nhận chữ một dòng (nhanh, ~20 ms/ô). Bước đọc kỹ có dò vùng chữ
        (~0,7 giây/ô) chỉ dùng khi ô có chữ giống một cái tên mà chưa khớp tướng nào; ô trống (vừa mua xong) thì
        không đọc kỹ. Ô nào ảnh không đổi so với nhịp trước thì dùng lại kết quả."""
        crops = [self._crop(image, f"shop.names.{i}") for i in range(5)]
        quick: list[tuple[str | None, bool]] = []  # (tên, có chữ giống tên mà chưa khớp)
        for i, c in enumerate(crops):
            if c is None:
                quick.append((None, False))
                continue

            def line(c: np.ndarray = c) -> tuple[str | None, bool]:
                texts = [t.text for t in self.ocr.read_line(c)]
                name = self._name(texts)
                wordy = any(sum(ch.isalpha() for ch in t) >= 3 for t in texts)
                return name, name is None and wordy

            quick.append(self._cached(f"shop.line.{i}", c, line))
        names = [q[0] for q in quick]
        if not any(names):
            return names  # shop đóng: không đọc kỹ lại cho đỡ tốn thời gian
        for i, c in enumerate(crops):
            if names[i] is None and c is not None and quick[i][1]:
                names[i] = self._cached(f"shop.full.{i}", c, lambda c=c: self._name([t.text for t in self.ocr.read(c)]))
        return names

    def read_augments(self, image: np.ndarray, known: list[str]) -> list[str | None]:
        """Tên 3 thẻ lõi (M5), sửa theo danh sách tên biết trước; tên lạ giữ nguyên chữ đọc được."""
        out: list[str | None] = []
        for i in range(3):
            crop = self._crop(image, f"augment.titles.{i}")
            if crop is None:
                return []
            texts = [t.text for t in self.ocr.read_line(crop)] or [t.text for t in self.ocr.read(crop)]
            text = " ".join(texts).strip()
            out.append((match_name(text, known, cutoff=0.8) if known else None) or (text or None))
        return out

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

    def read_stars(self, image: np.ndarray) -> tuple[list[int | None], list[UnitBar]]:
        """(Số sao từng ô hàng chờ, các tướng trên bàn kèm sao) qua thẻ màu cạnh thanh máu."""
        try:
            bench_band = self.layout.rect("bench.bar_band")
            board_band = self.layout.rect("board.bar_band")
            slots = [self.layout.ratio_to_point(p) for p in self.layout.raw("bench.slots")]
        except KeyError:
            return [], []
        s = self.layout.scale
        half = (slots[1][0] - slots[0][0]) / 2 if len(slots) > 1 else 40
        bench_units = own_units(image, bench_band, s)
        stars: list[int | None] = []
        for sx, _ in slots:
            near = [u for u in bench_units if abs(u.center[0] - sx) <= half]
            stars.append(near[0].stars if near else None)
        return stars, own_units(image, board_band, s)

    def read_toast(self, image: np.ndarray) -> str:
        """Dòng thông báo giữa màn hình (vd. "You can't exceed the maximum team size"), rỗng nếu không có."""
        try:
            rect = self.layout.rect("toast")
        except KeyError:
            return ""
        return " ".join(t.text for t in self.ocr.read(prepare_crop(rect.crop(image))) if t.score >= 0.6)

    def count_board(self, image: np.ndarray) -> tuple[int, int]:
        """(Số tướng phe mình, số quân địch/quái) trên bàn cờ, đếm qua thanh máu."""
        try:
            band = self.layout.rect("board.bar_band")
        except KeyError:
            return 0, 0
        s = self.layout.scale
        return len(own_bar_spans(image, band, s)), len(red_bars(image, band, round(12 * s)))

    # ---- máu của mình -----------------------------------------------------------------------
    #
    # Máu nằm trong bảng người chơi bên phải, bảng xếp theo máu nên dòng của mình đổi chỗ.
    # Cách làm: (1) học tên mình từ nhãn trên đầu linh thú của mình ở bàn nhà (chữ trắng ngay
    # trên thanh xanh dương nhạt); (2) đọc cả bảng, tìm dòng có tên đó, lấy số ngay bên dưới.

    def find_own_name(self, image: np.ndarray) -> str | None:
        """Đọc tên mình trên đầu linh thú (chỉ dùng lúc chuẩn bị ở bàn nhà).

        Cách chính: OCR một dải cố định bên trái bàn nhà (chỗ linh thú đứng), rồi lấy chữ nào cũng có trong
        bảng người chơi bên phải. Trận thử 10: thanh dưới tên linh thú có lúc xanh lá và tối, bộ lọc màu
        loại mất nên bot mù máu cả trận. Bảng bị che (shop mở) thì dùng cách cũ: tìm thanh màu dưới tên.
        """
        name = self._own_name_by_list(image)
        return name if name is not None else self._own_name_by_bar(image)

    def _own_name_by_list(self, image: np.ndarray) -> str | None:
        h, w = image.shape[:2]
        band = image[int(0.50 * h) : int(0.70 * h), int(0.10 * w) : int(0.45 * w)]
        try:
            rect = self.layout.rect("player_list")
        except KeyError:
            return None
        cands = [
            t.text.strip() for t in self.ocr.read(prepare_crop(band))
            if t.score >= 0.9 and len(re.sub(r"\W", "", t.text)) >= 3 and re.search(r"[^\W\d_]", t.text)
        ]
        if not cands:
            return None
        rows = [_norm_player(t.text) for t in self.ocr.read(prepare_crop(rect.crop(image), 1.5, 4))]
        best: tuple[float, str] | None = None
        for c in cands:
            key = _norm_player(c)
            for r in rows:
                ratio = difflib.SequenceMatcher(None, key, r).ratio()
                if ratio >= 0.8 and (best is None or ratio > best[0]):
                    best = (ratio, c)
        return best[1] if best else None

    def _own_name_by_bar(self, image: np.ndarray) -> str | None:
        s = self.layout.scale
        h = image.shape[0]
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        # Thanh dưới tên linh thú đổi màu trong trận (thấy xanh dương nhạt, vàng, tím trên máy thật),
        # nên nhận mọi màu đậm trừ xanh lá và đỏ (màu thanh máu tướng). Thanh mana xanh của tướng
        # cũng lọt qua nhưng phía trên nó không có chữ, nên bước OCR loại đi.
        sat = cv2.inRange(hsv, (0, 110, 150), (180, 230, 255))
        not_unit = cv2.bitwise_not(cv2.inRange(hsv, (40, 0, 0), (80, 255, 255)) | cv2.inRange(hsv, (0, 0, 0), (10, 255, 255))
                                   | cv2.inRange(hsv, (170, 0, 0), (180, 255, 255)))
        mask = sat & not_unit
        n, _, stats, _ = cv2.connectedComponentsWithStats(mask)
        for i in range(1, n):
            x, y, w, bh, area = stats[i]
            # Thanh linh thú cao ~8 px (thanh mana tướng chỉ 3–4 px) và có ô số cấp tối màu ngay bên trái.
            if not (30 * s <= w <= 120 * s and 6 * s <= bh <= 10 * s and area >= 0.7 * w * bh and y > 0.28 * h):
                continue
            box = image[y : y + bh, max(int(x - 14 * s), 0) : max(int(x - 3 * s), 0)]
            if box.size == 0 or float(box.mean()) > 90:
                continue
            if x > 0.55 * image.shape[1]:
                continue  # linh thú đối thủ (khi đánh sân khách) đứng bên phải
            x0, y0 = max(int(x - 90 * s), 0), max(int(y - 34 * s), 0)
            crop = image[y0 : int(y - 6 * s), x0 : int(x + w + 70 * s)]
            if crop.size == 0:
                continue
            for t in self.ocr.read(prepare_crop(crop)):
                name = t.text.strip()
                if t.score >= 0.9 and len(re.sub(r"\W", "", name)) >= 3 and re.search(r"[^\W\d_]", name):
                    return name
        return None

    def read_hp(self, image: np.ndarray, own_name: str) -> int | None:
        """Máu của mình trong bảng người chơi (None nếu bảng bị shop che hoặc không thấy tên)."""
        try:
            rect = self.layout.rect("player_list")
        except KeyError:
            return None
        texts = self.ocr.read(prepare_crop(rect.crop(image), 1.5, 4))
        target = _norm_player(own_name)
        rows = [t for t in texts if difflib.SequenceMatcher(None, _norm_player(t.text), target).ratio() >= 0.8]
        if not rows:
            return None
        row = max(rows, key=lambda t: difflib.SequenceMatcher(None, _norm_player(t.text), target).ratio())
        gap = 60 * self.layout.scale  # khoảng cách tên → số máu (ảnh đã phóng 1.5 lần: ~31 px)
        below = [t for t in texts if 8 <= t.center[1] - row.center[1] <= gap and t is not row]
        below.sort(key=lambda t: t.center[1] - row.center[1])
        for t in below:
            hp = parse_int([t.text], 0, 100)
            if hp is not None:
                return hp
        return None

    def read(self, image: np.ndarray, with_shop: bool = True) -> GameState:
        """Đọc mọi chỉ số có vùng trong layout."""
        st = GameState()
        st.gold = self._value(image, "ocr_regions.gold", lambda t: parse_int(t, 0, 999))
        st.xp = self._value(image, "ocr_regions.xp", parse_xp)
        if st.xp and st.xp[1] > 100:
            # Bài kiểm tra đọc màn hình: 6/36 đọc thành 6/136 (dấu / dính thành số 1). Không cấp nào cần hơn
            # 100 XP; bỏ chữ số đầu mà ra mốc đã biết thì dùng, không thì bỏ số XP này.
            tail = str(st.xp[1])[1:]
            fixed = int(tail) if tail.isdigit() else 0
            st.xp = (st.xp[0], fixed) if fixed in XP_NEED_TO_LEVEL and st.xp[0] <= fixed else None
        # Số cấp nhỏ, OCR hay đọc nhầm (thấy thật: cấp 7 đọc thành 1). Số XP cần để lên cấp thì
        # rõ hơn và ứng với đúng một cấp, nên ưu tiên suy cấp từ đó; khi đó khỏi đọc ô cấp (ô này nhỏ, hay phải
        # đọc kỹ lại, tốn ~0,7 giây mỗi nhịp).
        if st.xp and st.xp[1] in XP_NEED_TO_LEVEL:
            st.level = XP_NEED_TO_LEVEL[st.xp[1]]
        else:
            st.level = self._value(image, "ocr_regions.level", lambda t: parse_int(t, 1, 11))
        st.round = self._value(image, "ocr_regions.round", parse_round)
        if with_shop:
            st.shop = self.read_shop(image)
            st.shop_open = any(st.shop)
        st.bench = self.read_bench(image)
        st.board_units, st.enemies = self.count_board(image)
        st.bench_stars, st.board_bars = self.read_stars(image)
        return st  # máu đọc riêng bằng read_hp (chậm ~1 giây nên bộ não chỉ đọc thưa)
