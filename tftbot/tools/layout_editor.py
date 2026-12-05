"""Phần logic của tool calibrate không cần cửa sổ: lưu layout, vẽ chồng, cắt template.

Tách khỏi `calibrate.py` để unit test được.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from tftbot.vision.layout import is_point, is_rect

log = logging.getLogger(__name__)

BASE_SIZE = (1280, 720)


def to_base_resolution(image: np.ndarray, base: tuple[int, int] = BASE_SIZE) -> np.ndarray:
    """Đưa ảnh về độ phân giải gốc để mọi template được cắt cùng cỡ."""
    h, w = image.shape[:2]
    if (w, h) == base:
        return image
    return cv2.resize(image, base, interpolation=cv2.INTER_AREA)


def expand_ratio_rect(rect: list[float], margin: float) -> list[float]:
    """Nới vùng tỉ lệ ra mỗi phía `margin` lần kích thước, kẹp trong 0–1.

    Dùng làm vùng tìm kiếm quanh template để chịu được lệch vài pixel.
    """
    x, y, w, h = rect
    nx = max(0.0, x - w * margin)
    ny = max(0.0, y - h * margin)
    nx2 = min(1.0, x + w * (1 + margin))
    ny2 = min(1.0, y + h * (1 + margin))
    return [round(nx, 4), round(ny, 4), round(nx2 - nx, 4), round(ny2 - ny, 4)]


def normalize_template_name(name: str) -> str:
    """Chuẩn hóa tên template: dùng '/', bỏ đuôi, chặn thoát khỏi thư mục."""
    clean = name.strip().replace("\\", "/").strip("/")
    if clean.lower().endswith(".png"):
        clean = clean[:-4]
    parts = [p for p in clean.split("/") if p not in ("", ".", "..")]
    if not parts:
        raise ValueError("Tên template rỗng")
    return "/".join(parts) + ".png"


def save_template(image: np.ndarray, rect_px: tuple[int, int, int, int], name: str, root: Path) -> Path:
    """Cắt vùng pixel từ ảnh gốc 1280x720 và lưu PNG vào `root/<name>.png`."""
    x, y, w, h = rect_px
    if w <= 0 or h <= 0:
        raise ValueError("Vùng cắt rỗng")
    rel = normalize_template_name(name)
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), image[y : y + h, x : x + w])
    return path


def _flow(values: list[float]) -> CommentedSeq:
    seq = CommentedSeq(values)
    seq.fa.set_flow_style()
    return seq


def _to_yaml_node(value: Any) -> Any:
    if isinstance(value, list):
        return _flow(value)
    if isinstance(value, dict):
        m = CommentedMap()
        for k, v in value.items():
            m[k] = _to_yaml_node(v)
        m.fa.set_flow_style()
        return m
    return value


def save_layout_updates(path: Path, updates: dict[str, Any]) -> None:
    """Ghi các giá trị mới vào file layout theo đường dẫn chấm, giữ nguyên comment."""
    yaml = YAML()
    yaml.preserve_quotes = True
    yaml.width = 120
    if path.exists():
        with path.open(encoding="utf-8") as f:
            data = yaml.load(f) or CommentedMap()
    else:
        data = CommentedMap()
        data["base_resolution"] = _flow(list(BASE_SIZE))
    for dotted, value in updates.items():
        keys = dotted.split(".")
        node = data
        for key in keys[:-1]:
            if key not in node or not isinstance(node[key], dict):
                node[key] = CommentedMap()
            node = node[key]
        node[keys[-1]] = _to_yaml_node(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        yaml.dump(data, f)
    log.info("Đã ghi %d mục vào %s", len(updates), path)


def iter_shapes(data: Any, prefix: str = ""):  # type: ignore[no-untyped-def]
    """Duyệt mọi vùng/điểm trong layout: trả về (tên, 'rect' | 'point', giá trị)."""
    if isinstance(data, dict):
        for k, v in data.items():
            if k in ("base_resolution", "match_threshold"):
                continue
            yield from iter_shapes(v, f"{prefix}{k}.")
    elif isinstance(data, list):
        name = prefix.rstrip(".")
        if is_rect(data):
            yield name, "rect", list(data)
        elif is_point(data):
            yield name, "point", list(data)
        else:
            for i, v in enumerate(data):
                yield from iter_shapes(v, f"{prefix}{i}.")


def draw_layout(image: np.ndarray, data: dict) -> np.ndarray:
    """Vẽ chồng mọi vùng (xanh lá) và điểm (đỏ) của layout lên bản sao ảnh."""
    out = image.copy()
    h, w = out.shape[:2]
    for name, kind, v in iter_shapes(data):
        if kind == "rect":
            p1 = (round(v[0] * w), round(v[1] * h))
            p2 = (round((v[0] + v[2]) * w), round((v[1] + v[3]) * h))
            cv2.rectangle(out, p1, p2, (0, 200, 0), 1)
            cv2.putText(out, name, (p1[0], max(10, p1[1] - 3)), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (0, 255, 0), 1)
        else:
            c = (round(v[0] * w), round(v[1] * h))
            cv2.drawMarker(out, c, (0, 0, 255), cv2.MARKER_CROSS, 12, 2)
            cv2.putText(out, name, (c[0] + 6, c[1] - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (0, 0, 255), 1)
    return out
