"""Giải mã ảnh chụp màn hình từ `screencap` (raw hoặc PNG) thành ảnh BGR của OpenCV."""

from __future__ import annotations

import struct

import cv2
import numpy as np

# Mã định dạng pixel của Android: 1 = RGBA_8888, 2 = RGBX_8888, 5 = BGRA_8888.
_RGBA_FORMATS = {1, 2}
_BGRA_FORMATS = {5}


class CaptureError(RuntimeError):
    """Dữ liệu chụp màn hình không giải mã được."""


def decode_png(data: bytes) -> np.ndarray:
    """Giải mã output của `screencap -p`."""
    # Một số bản adb cũ trên Windows đổi \n thành \r\n.
    if data[:8] != b"\x89PNG\r\n\x1a\n" and data.startswith(b"\x89PNG\r\r\n"):
        data = data.replace(b"\r\n", b"\n")
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise CaptureError(f"Không giải mã được PNG ({len(data)} byte)")
    return img


def decode_raw(data: bytes) -> np.ndarray:
    """Giải mã output của `screencap` không tham số.

    Đầu dữ liệu là 12 byte (rộng, cao, định dạng) hoặc 16 byte (thêm không gian màu),
    sau đó là pixel 4 byte mỗi điểm.
    """
    if len(data) < 16:
        raise CaptureError(f"Dữ liệu raw quá ngắn ({len(data)} byte)")
    width, height, fmt = struct.unpack_from("<III", data, 0)
    pixels = width * height * 4
    header = len(data) - pixels
    if width == 0 or height == 0 or header not in (12, 16):
        raise CaptureError(
            f"Kích thước raw không khớp: {width}x{height}, {len(data)} byte"
        )
    arr = np.frombuffer(data, np.uint8, count=pixels, offset=header).reshape(height, width, 4)
    if fmt in _RGBA_FORMATS:
        return cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR)
    if fmt in _BGRA_FORMATS:
        return cv2.cvtColor(arr, cv2.COLOR_BGRA2BGR)
    raise CaptureError(f"Định dạng pixel chưa hỗ trợ: {fmt}")
