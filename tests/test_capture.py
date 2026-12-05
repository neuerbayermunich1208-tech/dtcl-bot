"""Test giải mã ảnh chụp raw và PNG."""

import struct

import cv2
import numpy as np
import pytest

from tftbot.device.capture import CaptureError, decode_png, decode_raw


def _raw(rgba: np.ndarray, header_len: int, fmt: int = 1) -> bytes:
    h, w = rgba.shape[:2]
    header = struct.pack("<III", w, h, fmt)
    if header_len == 16:
        header += struct.pack("<I", 1)
    return header + rgba.tobytes()


@pytest.mark.parametrize("header_len", [12, 16])
def test_decode_raw_rgba_to_bgr(header_len):
    rgba = np.zeros((4, 6, 4), np.uint8)
    rgba[..., 0] = 255  # đỏ
    rgba[..., 3] = 255
    img = decode_raw(_raw(rgba, header_len))
    assert img.shape == (4, 6, 3)
    assert img[0, 0].tolist() == [0, 0, 255]  # BGR


def test_decode_raw_bad_size():
    with pytest.raises(CaptureError):
        decode_raw(struct.pack("<III", 100, 100, 1) + b"\x00" * 10)


def test_decode_raw_unknown_format():
    rgba = np.zeros((2, 2, 4), np.uint8)
    with pytest.raises(CaptureError, match="Định dạng"):
        decode_raw(_raw(rgba, 12, fmt=99))


def test_decode_png_roundtrip_and_crlf_fix():
    img = np.random.default_rng(0).integers(0, 255, (5, 7, 3), dtype=np.uint8)
    ok, buf = cv2.imencode(".png", img)
    data = buf.tobytes()
    assert np.array_equal(decode_png(data), img)
    assert np.array_equal(decode_png(data.replace(b"\n", b"\r\n")), img)


def test_decode_png_garbage():
    with pytest.raises(CaptureError):
        decode_png(b"not a png")
