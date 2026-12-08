"""Tìm nhiều vật thể cùng loại trên màn hình: quả cầu đồ rơi, tướng ở vòng đi chợ, thanh máu.

Khác `TemplateMatcher.find` (chỉ lấy một kết quả tốt nhất), ở đây cần mọi vị trí vượt ngưỡng,
nên dùng khớp ảnh mẫu màu + loại bỏ trùng lặp (non-maximum suppression).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from tftbot.utils.config_loader import resolve_path
from tftbot.vision.layout import Layout, Rect

log = logging.getLogger(__name__)

ORB_TEMPLATES = ("orbs/orb_blue.png", "orbs/orb_gray.png", "orbs/orb_gray_2.png")
EYE_TEMPLATE = "carousel/eye.png"
LOW_HALF_EXTRA = 0.04


@dataclass(frozen=True)
class Found:
    """Một vật thể tìm thấy: tên ảnh mẫu, điểm khớp và vùng pixel."""

    name: str
    score: float
    rect: Rect

    @property
    def center(self) -> tuple[int, int]:
        """Tâm vùng."""
        return self.rect.center


def _iou(a: Rect, b: Rect) -> float:
    x1, y1 = max(a.x, b.x), max(a.y, b.y)
    x2, y2 = min(a.x + a.w, b.x + b.w), min(a.y + a.h, b.y + b.h)
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    union = a.w * a.h + b.w * b.h - inter
    return inter / union if union else 0.0


def non_max_suppression(items: list[Found], overlap: float = 0.3) -> list[Found]:
    """Giữ kết quả điểm cao nhất trong mỗi cụm chồng lấn nhau."""
    kept: list[Found] = []
    for it in sorted(items, key=lambda f: f.score, reverse=True):
        if all(_iou(it.rect, k.rect) < overlap for k in kept):
            kept.append(it)
    return kept


class MultiMatcher:
    """Khớp ảnh mẫu màu ở nhiều tỉ lệ và trả về mọi vị trí vượt ngưỡng."""

    def __init__(self, root: str | Path = "assets/templates", scales: tuple[float, ...] = (0.8, 0.9, 1.0, 1.1, 1.25)):
        self.root = resolve_path(root)
        self.scales = scales
        self._cache: dict[str, np.ndarray] = {}

    def available(self, name: str) -> bool:
        """Ảnh mẫu có tồn tại không."""
        return (self.root / name).exists()

    def _load(self, name: str) -> np.ndarray:
        if name not in self._cache:
            img = cv2.imread(str(self.root / name), cv2.IMREAD_COLOR)
            if img is None:
                raise FileNotFoundError(f"Không đọc được ảnh mẫu {self.root / name}")
            self._cache[name] = img
        return self._cache[name]

    def find_all(
        self, screen: np.ndarray, name: str, roi: Rect | None, threshold: float, base_scale: float = 1.0
    ) -> list[Found]:
        """Mọi vị trí khớp `name` trong `roi` với điểm >= threshold (đã lọc trùng)."""
        region = roi.crop(screen) if roi else screen
        ox, oy = (roi.x, roi.y) if roi else (0, 0)
        tpl0 = self._load(name)
        found: list[Found] = []
        for s in self.scales:
            k = base_scale * s
            tpl = cv2.resize(tpl0, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
            th, tw = tpl.shape[:2]
            if th > region.shape[0] or tw > region.shape[1]:
                continue
            res = cv2.matchTemplate(region, tpl, cv2.TM_CCOEFF_NORMED)
            ys, xs = np.where(res >= threshold)
            for y, x in zip(ys, xs):
                found.append(Found(name, float(res[y, x]), Rect(int(ox + x), int(oy + y), tw, th)))
        return non_max_suppression(found)


class OrbFinder:
    """Tìm quả cầu đồ rơi (xanh dương, xám) trên sân."""

    def __init__(self, layout: Layout, matcher: MultiMatcher | None = None, threshold: float = 0.58) -> None:
        self.layout = layout
        self.matcher = matcher or MultiMatcher()
        self.threshold = threshold
        # Mọi ảnh mẫu trong thư mục orbs/ đều được dùng: thêm loại ngọc mới chỉ cần thả ảnh vào đó. Chỉ thêm mẫu
        # cắt từ quả ngọc THẬT và đã thử trên ảnh không có ngọc: hai mẫu "ngọc vàng" của bản 84f3bac cắt nhầm từ dãy
        # vật tròn vàng trên bệ đá mép trái sân nhà (số lượng tăng theo vàng đang giữ, nhiều khả năng là vật báo
        # vàng lãi của sân, không nhặt được) làm bot báo thừa 12 điểm trên 7 ảnh thật.
        folder = Path(self.matcher.root) / "orbs"
        extra = sorted(f"orbs/{p.name}" for p in folder.glob("*.png")) if folder.is_dir() else []
        names = list(dict.fromkeys([*ORB_TEMPLATES, *extra]))
        self.templates = [t for t in names if self.matcher.available(t)]

    def find(self, image: np.ndarray) -> list[Found]:
        """Danh sách quả cầu tìm thấy, đã lọc trùng giữa các loại."""
        try:
            roi = self.layout.rect("orb_roi")
        except KeyError:
            return []
        out: list[Found] = []
        for t in self.templates:
            # mẫu "_low" chỉ là nửa dưới quả cầu (cầu bị khung shop che nửa trên): ít chi tiết hơn nên đòi điểm cao hơn
            th = self.threshold + (LOW_HALF_EXTRA if t.endswith("_low.png") else 0.0)
            out += self.matcher.find_all(image, t, roi, th, self.layout.scale)
        return non_max_suppression(out)


@dataclass(frozen=True)
class CarouselUnit:
    """Một tướng trên vòng đi chợ: vị trí biểu tượng đồ và điểm bấm để chạy tới."""

    item_rect: Rect
    target: tuple[int, int]
    item: str | None = None


class CarouselScanner:
    """Tìm các tướng ở vòng đi chợ qua biểu tượng con mắt phía trên ô đồ của mỗi tướng.

    Bố cục cố định: [con mắt] ở trên, [biểu tượng đồ] ngay dưới, tướng đứng dưới biểu tượng đồ.
    """

    def __init__(self, layout: Layout, matcher: MultiMatcher | None = None, threshold: float = 0.75) -> None:
        self.layout = layout
        self.matcher = matcher or MultiMatcher(scales=(0.9, 1.0, 1.1))
        self.threshold = threshold

    def scan(self, image: np.ndarray) -> list[CarouselUnit]:
        """Danh sách tướng thấy được trên vòng đi chợ."""
        if not self.matcher.available(EYE_TEMPLATE):
            return []
        try:
            roi = self.layout.rect("carousel_roi")
        except KeyError:
            roi = None
        s = self.layout.scale
        units: list[CarouselUnit] = []
        for eye in self.matcher.find_all(image, EYE_TEMPLATE, roi, self.threshold, s):
            size = round(30 * s)
            ix = eye.rect.x + eye.rect.w // 2 - size // 2
            iy = eye.rect.y + eye.rect.h + round(10 * s)
            item = Rect(ix, iy, size, size)
            target = (item.x + size // 2, item.y + size + round(40 * s))
            units.append(CarouselUnit(item, target))
        return units


def _bars(mask: np.ndarray, band: Rect, min_width: int) -> list[tuple[int, int]]:
    n, _, stats, cents = cv2.connectedComponentsWithStats(mask)
    out: list[tuple[int, int]] = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if w >= min_width and h <= 14 and area >= w * 2:
            out.append((int(band.x + cents[i][0]), int(band.y + cents[i][1])))
    return out


def green_bars(image: np.ndarray, band: Rect, min_width: int = 25) -> list[tuple[int, int]]:
    """Tâm các thanh máu xanh lá (tướng phe mình) trong một dải ảnh."""
    hsv = cv2.cvtColor(band.crop(image), cv2.COLOR_BGR2HSV)
    return _bars(cv2.inRange(hsv, (45, 150, 150), (75, 255, 255)), band, min_width)


@dataclass(frozen=True)
class UnitBar:
    """Thanh máu xanh của một tướng phe mình và số sao đọc từ thẻ bên trái thanh."""

    center: tuple[int, int]
    stars: int | None  # 1, 2, 3; None nếu không đọc được thẻ


def star_of_tag(tag: np.ndarray) -> int | None:
    """Số sao từ thẻ "<|" bên trái thanh máu: đồng = 1, bạc = 2, vàng = 3 (đo ở 1280x720, notes_m5.md)."""
    if tag.size == 0:
        return None
    hsv = cv2.cvtColor(tag, cv2.COLOR_BGR2HSV)
    warm = (hsv[..., 1] > 90) & (hsv[..., 2] > 110) & (hsv[..., 0] >= 5) & (hsv[..., 0] <= 35)
    min_px = max(8, tag.shape[0] * tag.shape[1] // 5)
    if int(warm.sum()) >= min_px:
        return 1 if float(np.median(hsv[..., 0][warm])) <= 18 else 3
    bright = (hsv[..., 1] < 90) & (hsv[..., 2] > 150)
    pale = tag[..., 0].astype(int) >= tag[..., 2].astype(int)  # bạc ngả xanh nhạt: B >= R
    return 2 if int((bright & pale).sum()) >= min_px else None


def own_bar_spans(image: np.ndarray, band: Rect, scale: float = 1.0) -> list[tuple[int, int, int]]:
    """Thanh máu xanh của tướng phe mình trong dải: (x trái, x phải, y giữa), tọa độ ảnh gốc.

    Đếm theo thành phần liền nhau thì thiếu (bài kiểm tra đọc màn hình trận 11: 3/9 ảnh đúng): thanh của
    tướng cầm 3 món bị icon đồ cắt thành hai đoạn, thanh ở hàng trên bị khung tỉ lệ ra tướng của shop che còn
    một mẩu ngắn. Ở đây nhận cả đoạn ngắn (từ 12 px) và ghép các đoạn cùng hàng cách nhau dưới 10 px thành
    một thanh (cùng bộ ảnh: 8/9 đúng, ảnh còn lại bị chính thông báo "can't exceed" che). Chấm tròn xanh
    của khung tỉ lệ bị loại vì cao hơn 6 px.
    """
    hsv = cv2.cvtColor(band.crop(image), cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (45, 150, 150), (75, 255, 255))
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    segs = sorted(
        (int(x), int(y), int(w), int(h)) for x, y, w, h, area in stats[1:]
        if w >= round(12 * scale) and h <= max(6, round(6 * scale)) and area >= w * 2
    )
    bars: list[list[int]] = []  # [x0, x1, y trên, cao]
    gap = round(10 * scale)
    for x, y, w, h in segs:
        for bar in bars:
            if abs(bar[2] - y) <= 2 and x - bar[1] <= gap and x >= bar[0]:
                bar[1] = max(bar[1], x + w)
                break
        else:
            bars.append([x, x + w, y, h])
    return [(band.x + b[0], band.x + b[1], band.y + b[2] + b[3] // 2) for b in bars]


def own_units(image: np.ndarray, band: Rect, scale: float = 1.0) -> list[UnitBar]:
    """Mọi thanh máu xanh trong dải, kèm số sao. Thẻ sao nằm ngay trái mép thanh, hơi lệch xuống."""
    out: list[UnitBar] = []
    for left, right, cy in own_bar_spans(image, band, scale):
        tag = image[
            max(0, cy - round(2 * scale)): cy + round(11 * scale),
            max(0, left - round(17 * scale)): max(0, left - round(1 * scale)),
        ]
        out.append(UnitBar(((left + right) // 2, cy), star_of_tag(tag)))
    return out


def red_bars(image: np.ndarray, band: Rect, min_width: int = 12) -> list[tuple[int, int]]:
    """Tâm các thanh máu đỏ (quân địch hoặc quái) trong một dải ảnh.

    Thanh máu thật là dải mảnh, đặc, có viền tối trên và dưới. Vết sơn đỏ trên nền bàn cờ
    và màu đỏ trong ảnh thẻ shop bị loại vì loang lổ (độ đặc thấp) hoặc không có viền tối.
    """
    crop = band.crop(image)
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (0, 180, 90), (8, 255, 255)) | cv2.inRange(hsv, (172, 180, 90), (180, 255, 255))
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    n, _, stats, cents = cv2.connectedComponentsWithStats(mask)
    out: list[tuple[int, int]] = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if w < min_width or h > 9 or area < 0.75 * w * h:
            continue
        top, bottom = y - 2, y + h + 1
        if top < 0 or bottom >= gray.shape[0]:
            continue
        if gray[top, x:x + w].mean() > 60 or gray[bottom, x:x + w].mean() > 60:
            continue
        out.append((int(band.x + cents[i][0]), int(band.y + cents[i][1])))
    return out
