"""Đọc chữ trên màn hình (OCR) và các hàm tách số liệu từ chữ đọc được.

Bộ OCR mặc định là RapidOCR (mô hình PP-OCR chạy bằng onnxruntime trên CPU, không cần cài
Tesseract). Nó chỉ được nạp khi cần, nên các phần khác của bot (và test) vẫn chạy khi chưa cài.

Các hàm `parse_*` và `match_name` không phụ thuộc OCR nên có unit test riêng.
"""

from __future__ import annotations

import difflib
import logging
import re
from dataclasses import dataclass
from typing import Iterable, Protocol

import cv2
import numpy as np

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class OcrText:
    """Một dòng chữ đọc được: nội dung, độ tin cậy (0–1) và tâm (pixel trong ảnh đưa vào)."""

    text: str
    score: float
    center: tuple[int, int] = (0, 0)


class OcrEngine(Protocol):
    """Giao diện bộ OCR: nhận ảnh BGR, trả về các dòng chữ."""

    def read(self, image: np.ndarray) -> list[OcrText]: ...

    def read_line(self, image: np.ndarray) -> list[OcrText]: ...


class RapidOcrEngine:
    """OCR bằng thư viện `rapidocr` (onnxruntime, CPU)."""

    def __init__(self) -> None:
        try:
            from rapidocr import RapidOCR  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - phụ thuộc môi trường
            raise RuntimeError("Chưa cài OCR. Chạy: pip install rapidocr onnxruntime") from exc
        logging.getLogger("RapidOCR").setLevel(logging.WARNING)
        self._ocr = RapidOCR()

    def read(self, image: np.ndarray) -> list[OcrText]:
        """Đọc toàn bộ chữ trong ảnh."""
        res = self._ocr(image, use_det=True, use_cls=False, use_rec=True)
        if res is None or getattr(res, "boxes", None) is None or not res.txts:
            return []
        out: list[OcrText] = []
        for box, txt, score in zip(res.boxes, res.txts, res.scores):
            pts = np.asarray(box)
            cx, cy = pts.mean(axis=0)
            out.append(OcrText(str(txt), float(score), (int(cx), int(cy))))
        return out

    def read_line(self, image: np.ndarray) -> list[OcrText]:
        """Đọc một vùng nhỏ chỉ có một dòng chữ (bỏ bước dò vùng chữ, nhanh hơn ~50 lần)."""
        res = self._ocr(image, use_det=False, use_cls=False, use_rec=True)
        if res is None or not res.txts:
            return []
        h, w = image.shape[:2]
        return [OcrText(str(t), float(s), (w // 2, h // 2)) for t, s in zip(res.txts, res.scores) if t]


def prepare_crop(image: np.ndarray, upscale: float = 2.0, pad: int = 8) -> np.ndarray:
    """Phóng to và thêm viền cho vùng nhỏ để OCR đọc chữ số chính xác hơn."""
    if upscale != 1.0:
        image = cv2.resize(image, None, fx=upscale, fy=upscale, interpolation=cv2.INTER_CUBIC)
    if pad:
        image = cv2.copyMakeBorder(image, pad, pad, pad, pad, cv2.BORDER_REPLICATE)
    return image


# ---- tách số liệu -----------------------------------------------------------------------

# Chữ OCR hay nhầm với chữ số.
_DIGIT_FIX = str.maketrans({"O": "0", "o": "0", "D": "0", "Q": "0", "l": "1", "I": "1", "|": "1", "i": "1",
                            "S": "5", "s": "5", "B": "8", "Z": "2", "z": "2", "g": "9"})


def _digits_only(text: str) -> str:
    return re.sub(r"[^0-9]", "", text.translate(_DIGIT_FIX))


def parse_int(texts: Iterable[str], lo: int = 0, hi: int = 999) -> int | None:
    """Lấy số nguyên đầu tiên hợp lệ (nằm trong [lo, hi]) từ các dòng chữ."""
    for t in texts:
        for chunk in re.findall(r"[0-9OoDQlI|iSsBZzg]+", t):
            digits = _digits_only(chunk)
            if digits and lo <= int(digits) <= hi:
                return int(digits)
    return None


def parse_round(texts: Iterable[str]) -> tuple[int, int] | None:
    """Tách vòng đấu dạng '3-2' (giai đoạn 1–9, vòng 1–7)."""
    for t in texts:
        m = re.search(r"([1-9])\s*[-–—~]\s*([1-7])", t.translate(_DIGIT_FIX))
        if m:
            return int(m.group(1)), int(m.group(2))
    return None


def parse_xp(texts: Iterable[str]) -> tuple[int, int] | None:
    """Tách kinh nghiệm dạng '2/20' thành (hiện có, cần để lên cấp)."""
    for t in texts:
        m = re.search(r"(\d{1,3})\s*/\s*(\d{1,3})", t.translate(_DIGIT_FIX))
        if m:
            cur, need = int(m.group(1)), int(m.group(2))
            if 0 <= cur <= need and need > 0:
                return cur, need
    return None


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower().replace("l", "i"))


def match_name(text: str, names: Iterable[str], cutoff: float = 0.72) -> str | None:
    """Sửa tên đọc sai bằng cách so gần đúng với danh sách tên hợp lệ.

    Chữ 'l' và 'I' bị coi như nhau vì OCR hay đọc lẫn ('lonic' ↔ 'Ionic').
    """
    target = _norm(text)
    if len(target) < 2:
        return None
    table = {_norm(n): n for n in names}
    if target in table:
        return table[target]
    best = difflib.get_close_matches(target, list(table), n=1, cutoff=cutoff)
    return table[best[0]] if best else None
