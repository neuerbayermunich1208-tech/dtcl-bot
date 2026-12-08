"""Tự chụp màn hình định kỳ trong lúc người chơi chơi tay, để lấy ảnh mẫu.

Chỉ chụp, không bấm gì. Ảnh gần giống ảnh trước (màn hình không đổi) sẽ bị bỏ qua.

Chạy:
    python -m tftbot record --instance 0 --interval 2 --minutes 45
"""

from __future__ import annotations

import logging
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from tftbot.device.adb_client import AdbClient

log = logging.getLogger(__name__)

_THUMB = (160, 90)


def thumbnail(image: np.ndarray) -> np.ndarray:
    """Ảnh xám thu nhỏ để so sánh nhanh."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    return cv2.resize(gray, _THUMB, interpolation=cv2.INTER_AREA)


def frame_changed(prev: np.ndarray | None, cur: np.ndarray, threshold: float = 0.03) -> bool:
    """Ảnh mới có khác ảnh trước đủ nhiều không.

    `prev` và `cur` là thumbnail; `threshold` là độ lệch trung bình (0–1) tối thiểu.
    """
    if prev is None:
        return True
    diff = np.mean(cv2.absdiff(prev, cur)) / 255.0
    return diff >= threshold


def record(
    client: AdbClient,
    out_dir: Path,
    interval_s: float = 2.0,
    minutes: float = 45.0,
    threshold: float = 0.03,
) -> int:
    """Chụp liên tục đến hết thời gian hoặc khi bấm Ctrl+C. Trả về số ảnh đã lưu."""
    out_dir.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + minutes * 60
    prev: np.ndarray | None = None
    saved = 0
    print(f"Đang ghi vào {out_dir}. Bấm Ctrl+C để dừng.")
    try:
        while time.monotonic() < deadline:
            start = time.monotonic()
            try:
                img = client.screenshot()
            except Exception as exc:  # noqa: BLE001 - ghi tiếp dù một lần chụp lỗi
                log.warning("Chụp lỗi: %s", exc)
                time.sleep(interval_s)
                continue
            thumb = thumbnail(img)
            if frame_changed(prev, thumb, threshold):
                path = out_dir / f"{datetime.now():%H%M%S}_{saved:04d}.png"
                cv2.imwrite(str(path), img)
                saved += 1
                prev = thumb
                if saved % 20 == 0:
                    print(f"  đã lưu {saved} ảnh")
            time.sleep(max(0.0, interval_s - (time.monotonic() - start)))
    except KeyboardInterrupt:
        print("Đã dừng.")
    print(f"Tổng cộng {saved} ảnh trong {out_dir}")
    return saved
