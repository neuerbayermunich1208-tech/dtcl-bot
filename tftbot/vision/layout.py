"""Layout màn hình khai báo theo tỉ lệ % và đổi sang pixel theo độ phân giải thật.

Quy ước trong file layout:
- vùng (rect): `[x, y, w, h]`, mỗi số trong khoảng 0–1 theo chiều rộng/cao màn hình;
- điểm (point): `[x, y]`, mỗi số trong khoảng 0–1;
- khóa lồng nhau truy cập bằng đường dẫn chấm, ví dụ `buttons.accept`.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tftbot.utils.config_loader import ConfigError, load_yaml, resolve_path

log = logging.getLogger(__name__)

LAYOUT_DIR = "config/layouts"
DEFAULT_LAYOUT = "layout_1280x720.yaml"


@dataclass(frozen=True)
class Rect:
    """Hình chữ nhật pixel: góc trên trái (x, y), rộng w, cao h."""

    x: int
    y: int
    w: int
    h: int

    @property
    def center(self) -> tuple[int, int]:
        """Tâm hình chữ nhật."""
        return self.x + self.w // 2, self.y + self.h // 2

    def crop(self, image):  # type: ignore[no-untyped-def]
        """Cắt vùng này từ ảnh numpy (cao x rộng x kênh)."""
        return image[self.y : self.y + self.h, self.x : self.x + self.w]


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def is_rect(value: Any) -> bool:
    """Giá trị có phải vùng `[x, y, w, h]` không."""
    return isinstance(value, list) and len(value) == 4 and all(_is_number(v) for v in value)


def is_point(value: Any) -> bool:
    """Giá trị có phải điểm `[x, y]` không."""
    return isinstance(value, list) and len(value) == 2 and all(_is_number(v) for v in value)


def get_path(data: dict, path: str) -> Any:
    """Lấy giá trị theo đường dẫn chấm, ví dụ `shop.slots`."""
    node: Any = data
    for key in path.split("."):
        if isinstance(node, dict) and key in node:
            node = node[key]
        elif isinstance(node, list) and key.isdigit() and int(key) < len(node):
            node = node[int(key)]
        else:
            raise KeyError(f"Layout không có khóa '{path}' (thiếu '{key}')")
    return node


def set_path(data: dict, path: str, value: Any) -> None:
    """Gán giá trị theo đường dẫn chấm, tự tạo bảng con còn thiếu."""
    keys = path.split(".")
    node = data
    for key in keys[:-1]:
        if key not in node or not isinstance(node[key], dict):
            node[key] = {}
        node = node[key]
    node[keys[-1]] = value


def pixel_rect_to_ratio(x: int, y: int, w: int, h: int, size: tuple[int, int]) -> list[float]:
    """Đổi vùng pixel sang tỉ lệ, làm tròn 4 chữ số."""
    sw, sh = size
    return [round(x / sw, 4), round(y / sh, 4), round(w / sw, 4), round(h / sh, 4)]


def pixel_point_to_ratio(x: int, y: int, size: tuple[int, int]) -> list[float]:
    """Đổi điểm pixel sang tỉ lệ, làm tròn 4 chữ số."""
    sw, sh = size
    return [round(x / sw, 4), round(y / sh, 4)]


def validate_ratios(data: Any, prefix: str = "") -> list[str]:
    """Liệt kê mọi vùng/điểm có số nằm ngoài 0–1 hoặc vượt mép màn hình."""
    errors: list[str] = []
    if isinstance(data, dict):
        for k, v in data.items():
            if k == "base_resolution":
                continue
            errors += validate_ratios(v, f"{prefix}{k}.")
    elif isinstance(data, list):
        if is_rect(data) or is_point(data):
            name = prefix.rstrip(".")
            if any(v < 0 or v > 1 for v in data):
                errors.append(f"{name}: giá trị phải trong 0–1, đang là {data}")
            elif is_rect(data) and (data[0] + data[2] > 1.0001 or data[1] + data[3] > 1.0001):
                errors.append(f"{name}: vùng vượt mép màn hình {data}")
        else:
            for i, v in enumerate(data):
                errors += validate_ratios(v, f"{prefix}{i}.")
    return errors


class Layout:
    """Layout đã nạp, đổi tỉ lệ sang pixel cho một kích thước màn hình."""

    def __init__(self, data: dict, size: tuple[int, int], source: str = "<memory>") -> None:
        errors = validate_ratios(data)
        if errors:
            raise ConfigError(f"Layout {source} sai:\n  - " + "\n  - ".join(errors))
        self.data = data
        self.size = size
        self.source = source
        base = data.get("base_resolution", [1280, 720])
        base_ratio = base[0] / base[1]
        real_ratio = size[0] / size[1]
        if abs(base_ratio - real_ratio) / base_ratio > 0.01:
            log.warning(
                "Tỉ lệ màn hình %dx%d khác layout gốc %dx%d; vị trí có thể lệch, "
                "nên tạo layout riêng bằng calibrate.",
                *size,
                *base,
            )

    def raw(self, path: str) -> Any:
        """Giá trị gốc (chưa đổi) theo đường dẫn chấm."""
        return get_path(self.data, path)

    def rect(self, path: str) -> Rect:
        """Vùng pixel theo đường dẫn chấm."""
        v = self.raw(path)
        if isinstance(v, dict) and "roi" in v:
            v = v["roi"]
        if not is_rect(v):
            raise ConfigError(f"'{path}' trong {self.source} không phải vùng [x, y, w, h]: {v}")
        return self.ratio_to_rect(v)

    def point(self, path: str) -> tuple[int, int]:
        """Điểm pixel theo đường dẫn chấm. Nếu là vùng thì lấy tâm."""
        v = self.raw(path)
        if is_rect(v):
            return self.ratio_to_rect(v).center
        if not is_point(v):
            raise ConfigError(f"'{path}' trong {self.source} không phải điểm [x, y]: {v}")
        return self.ratio_to_point(v)

    def ratio_to_rect(self, v: list[float]) -> Rect:
        """Đổi `[x, y, w, h]` tỉ lệ sang `Rect` pixel."""
        sw, sh = self.size
        return Rect(round(v[0] * sw), round(v[1] * sh), max(1, round(v[2] * sw)), max(1, round(v[3] * sh)))

    def ratio_to_point(self, v: list[float]) -> tuple[int, int]:
        """Đổi `[x, y]` tỉ lệ sang pixel."""
        sw, sh = self.size
        return round(v[0] * sw), round(v[1] * sh)

    @property
    def scale(self) -> float:
        """Hệ số scale so với độ phân giải gốc (dùng để co giãn ảnh mẫu)."""
        base = self.data.get("base_resolution", [1280, 720])
        return self.size[0] / base[0]


def layout_file_for(size: tuple[int, int], setting: str = "auto") -> Path:
    """Chọn file layout: theo cấu hình, hoặc file khớp độ phân giải, hoặc mặc định."""
    if setting != "auto":
        return resolve_path(setting)
    exact = resolve_path(LAYOUT_DIR) / f"layout_{size[0]}x{size[1]}.yaml"
    if exact.exists():
        return exact
    return resolve_path(LAYOUT_DIR) / DEFAULT_LAYOUT


def load_layout(size: tuple[int, int], setting: str = "auto") -> Layout:
    """Nạp layout phù hợp cho kích thước màn hình."""
    path = layout_file_for(size, setting)
    log.info("Dùng layout %s cho màn hình %dx%d", path.name, *size)
    return Layout(load_yaml(path), size, str(path))
