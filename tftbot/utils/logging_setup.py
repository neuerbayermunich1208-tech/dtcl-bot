"""Cấu hình logging: in ra console và ghi file theo từng instance."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

import numpy as np

from tftbot.utils.config_loader import resolve_path

_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"


def setup_logging(level: str = "INFO", log_dir: str = "logs", instance: str = "main") -> Path:
    """Bật log ra console và file `logs/<instance>/<ngày>.log`.

    Trả về thư mục log của instance để lưu ảnh lỗi.
    """
    folder = resolve_path(log_dir) / instance
    folder.mkdir(parents=True, exist_ok=True)
    logfile = folder / f"{datetime.now():%Y-%m-%d}.log"

    root = logging.getLogger()
    root.setLevel(level)
    for h in list(root.handlers):
        root.removeHandler(h)
    console = logging.StreamHandler()
    # có mili giây: bảng chấm đo khoảng cách giữa hai thao tác (roll -> mua) từ log màn hình lưu lại
    console.setFormatter(logging.Formatter(_FORMAT.replace("%(asctime)s", "%(asctime)s.%(msecs)03d"), "%H:%M:%S"))
    root.addHandler(console)
    filehandler = logging.FileHandler(logfile, encoding="utf-8")
    filehandler.setFormatter(logging.Formatter(_FORMAT))
    root.addHandler(filehandler)
    # Nhật ký giải thích (M5): vì sao bot chọn bài, mua, roll, lên cấp. Đọc lại sau trận để học.
    explain = logging.getLogger("tftbot.explain")
    for h in list(explain.handlers):
        explain.removeHandler(h)
    explainfile = logging.FileHandler(folder / f"{datetime.now():%Y-%m-%d}_giai_thich.log", encoding="utf-8")
    explainfile.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))
    explain.addHandler(explainfile)
    return folder


def save_error_screenshot(image: np.ndarray, folder: Path, reason: str) -> Path:
    """Lưu ảnh chụp màn hình lúc lỗi, tên file gồm thời gian và lý do."""
    import cv2

    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in reason)[:40]
    path = folder / f"error_{datetime.now():%Y%m%d_%H%M%S}_{safe}.png"
    cv2.imwrite(str(path), image)
    logging.getLogger(__name__).warning("Đã lưu ảnh lỗi: %s", path)
    return path
