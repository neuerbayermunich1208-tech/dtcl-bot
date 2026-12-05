"""Tool calibrate: chụp màn hình, vẽ vùng (ROI), chọn điểm bấm, cắt template.

Chạy:
    python -m tftbot calibrate --image screenshot.png
    python -m tftbot calibrate --instance 0

Phím tắt trong cửa sổ ảnh:
    r  vẽ vùng (ROI) rồi đặt tên, ví dụ  ocr_regions.gold
    p  bấm chọn một điểm rồi đặt tên, ví dụ  buttons.accept
    t  vẽ vùng để cắt template, đặt tên file (ví dụ buttons/accept) và khóa layout (tùy chọn)
    n  chụp ảnh mới từ thiết bị (khi chạy với --instance)
    o  lưu ảnh đang xem vào screenshots/
    u  hủy thay đổi gần nhất chưa lưu
    s  lưu các thay đổi vào file layout
    h  in lại hướng dẫn
    q  thoát (Esc cũng được)
"""

from __future__ import annotations

import argparse
import copy
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np

from tftbot.tools.layout_editor import (
    BASE_SIZE,
    draw_layout,
    expand_ratio_rect,
    save_layout_updates,
    save_template,
    to_base_resolution,
)
from tftbot.utils.config_loader import load_yaml, resolve_path
from tftbot.vision.layout import pixel_point_to_ratio, pixel_rect_to_ratio, set_path

log = logging.getLogger(__name__)

WINDOW = "calibrate - h: tro giup, q: thoat"
TEMPLATE_ROOT = "assets/templates"
TEMPLATE_SEARCH_MARGIN = 0.5


class Calibrator:
    """Trạng thái phiên calibrate: ảnh hiện tại, layout đang sửa, các thay đổi chưa lưu."""

    def __init__(
        self,
        image: np.ndarray,
        layout_path: Path,
        grab: Callable[[], np.ndarray] | None = None,
    ) -> None:
        self.image = to_base_resolution(image)
        self.layout_path = layout_path
        self.grab = grab
        self.data: dict = load_yaml(layout_path) if layout_path.exists() else {}
        self.pending: list[tuple[str, Any]] = []
        self.mouse = (0, 0)
        self.clicked: tuple[int, int] | None = None

    # ---- hiển thị -----------------------------------------------------------

    def _preview_data(self) -> dict:
        data = copy.deepcopy(self.data)
        for key, value in self.pending:
            set_path(data, key, value)
        return data

    def render(self) -> np.ndarray:
        """Ảnh có vẽ layout + tọa độ chuột."""
        out = draw_layout(self.image, self._preview_data())
        x, y = self.mouse
        rx, ry = pixel_point_to_ratio(x, y, BASE_SIZE)
        text = f"{x},{y} px | {rx:.4f}, {ry:.4f} | chua luu: {len(self.pending)}"
        cv2.rectangle(out, (0, 0), (430, 20), (0, 0, 0), -1)
        cv2.putText(out, text, (5, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)
        return out

    def on_mouse(self, event: int, x: int, y: int, flags: int, param: Any) -> None:
        """Ghi nhận vị trí chuột và cú bấm."""
        self.mouse = (x, y)
        if event == cv2.EVENT_LBUTTONDOWN:
            self.clicked = (x, y)

    # ---- thao tác -----------------------------------------------------------

    def select_rect(self) -> tuple[int, int, int, int] | None:
        """Cho người dùng kéo chuột vẽ vùng; Enter/Space xác nhận, c hủy."""
        x, y, w, h = cv2.selectROI(WINDOW, self.render(), showCrosshair=True, fromCenter=False)
        cv2.setMouseCallback(WINDOW, self.on_mouse)
        if w == 0 or h == 0:
            print("Đã hủy.")
            return None
        return int(x), int(y), int(w), int(h)

    def add_rect(self) -> None:
        """Phím r: vẽ vùng và đặt tên."""
        rect = self.select_rect()
        if not rect:
            return
        key = input("Tên khóa layout (vd. ocr_regions.gold): ").strip()
        if key:
            self.pending.append((key, pixel_rect_to_ratio(*rect, BASE_SIZE)))
            print(f"  {key} = {self.pending[-1][1]}")

    def add_point(self) -> None:
        """Phím p: bấm một điểm và đặt tên."""
        print("Bấm chuột trái vào điểm cần lấy (Esc để hủy)...")
        self.clicked = None
        while self.clicked is None:
            cv2.imshow(WINDOW, self.render())
            if cv2.waitKey(30) & 0xFF == 27:
                print("Đã hủy.")
                return
        key = input("Tên khóa layout (vd. buttons.accept): ").strip()
        if key:
            self.pending.append((key, pixel_point_to_ratio(*self.clicked, BASE_SIZE)))
            print(f"  {key} = {self.pending[-1][1]}")

    def add_template(self) -> None:
        """Phím t: cắt template, lưu PNG và (tùy chọn) ghi vào layout kèm vùng tìm kiếm."""
        rect = self.select_rect()
        if not rect:
            return
        name = input("Tên file template (vd. buttons/accept): ").strip()
        if not name:
            return
        path = save_template(self.image, rect, name, resolve_path(TEMPLATE_ROOT))
        rel = path.relative_to(resolve_path(TEMPLATE_ROOT)).as_posix()
        print(f"  Đã lưu {path}")
        key = input("Khóa layout để gắn template (vd. screens.accept, Enter để bỏ qua): ").strip()
        if key:
            roi = expand_ratio_rect(pixel_rect_to_ratio(*rect, BASE_SIZE), TEMPLATE_SEARCH_MARGIN)
            self.pending.append((key, {"template": rel, "roi": roi}))
            print(f"  {key} = {self.pending[-1][1]}")

    def new_screenshot(self) -> None:
        """Phím n: chụp lại từ thiết bị."""
        if not self.grab:
            print("Chỉ dùng được khi chạy với --instance.")
            return
        self.image = to_base_resolution(self.grab())
        print("Đã chụp ảnh mới.")

    def save_image(self) -> None:
        """Phím o: lưu ảnh gốc đang xem để làm fixture hoặc gửi đi."""
        folder = resolve_path("screenshots")
        folder.mkdir(exist_ok=True)
        path = folder / f"screen_{datetime.now():%Y%m%d_%H%M%S}.png"
        cv2.imwrite(str(path), self.image)
        print(f"Đã lưu ảnh {path}")

    def undo(self) -> None:
        """Phím u: bỏ thay đổi gần nhất chưa lưu."""
        if self.pending:
            key, _ = self.pending.pop()
            print(f"Đã hủy {key}")

    def save(self) -> None:
        """Phím s: ghi các thay đổi vào file layout."""
        if not self.pending:
            print("Không có gì để lưu.")
            return
        save_layout_updates(self.layout_path, dict(self.pending))
        self.data = load_yaml(self.layout_path)
        print(f"Đã lưu {len(self.pending)} mục vào {self.layout_path}")
        self.pending.clear()

    # ---- vòng lặp -----------------------------------------------------------

    def run(self) -> None:
        """Mở cửa sổ và xử lý phím cho đến khi thoát."""
        cv2.namedWindow(WINDOW, cv2.WINDOW_AUTOSIZE)
        cv2.setMouseCallback(WINDOW, self.on_mouse)
        print(__doc__)
        actions: dict[str, Callable[[], None]] = {
            "r": self.add_rect,
            "p": self.add_point,
            "t": self.add_template,
            "n": self.new_screenshot,
            "o": self.save_image,
            "u": self.undo,
            "s": self.save,
            "h": lambda: print(__doc__),
        }
        while True:
            cv2.imshow(WINDOW, self.render())
            key = cv2.waitKey(30) & 0xFF
            if key in (ord("q"), 27):
                if self.pending and input("Còn thay đổi chưa lưu. Lưu không? (y/n): ").lower().startswith("y"):
                    self.save()
                break
            if key != 255 and chr(key) in actions:
                actions[chr(key)]()
        cv2.destroyAllWindows()


def main(argv: list[str] | None = None) -> None:
    """Điểm vào dòng lệnh của tool calibrate."""
    parser = argparse.ArgumentParser(description="Tool calibrate layout và cắt template")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--image", help="Ảnh chụp màn hình có sẵn")
    src.add_argument("--instance", type=int, help="Chỉ số instance LDPlayer để chụp trực tiếp")
    parser.add_argument("--layout", default="config/layouts/layout_1280x720.yaml", help="File layout cần sửa")
    parser.add_argument("--config", default="config/bot.yaml")
    args = parser.parse_args(argv)

    grab: Callable[[], np.ndarray] | None = None
    if args.image:
        image = cv2.imread(args.image)
        if image is None:
            raise SystemExit(f"Không đọc được ảnh {args.image}")
    else:
        from tftbot.device.connect import connect_instance, pick_instances
        from tftbot.device.ldplayer import LDConsole
        from tftbot.utils.config_loader import load_bot_config

        cfg = load_bot_config(args.config)
        console = LDConsole(cfg.ldconsole_exe, timeout=cfg.adb.command_timeout_s)
        inst = pick_instances(console.list_instances(), [args.instance])[0]
        client = connect_instance(cfg, inst)
        grab = client.screenshot
        image = grab()

    Calibrator(image, resolve_path(args.layout), grab).run()


if __name__ == "__main__":
    main()
