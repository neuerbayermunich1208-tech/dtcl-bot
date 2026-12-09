"""App bot ĐTCL: bảng điều khiển trong một cửa sổ riêng, mở bằng biểu tượng ngoài Desktop.

Không cần mạng: trang và bot đều chạy ngay trên máy (địa chỉ 127.0.0.1 là chính máy này, không phải Internet), trang
không tải gì từ bên ngoài. Chỉ có game ĐTCL trong MuMu là cần mạng như bình thường.

Cửa sổ dùng trình duyệt Edge (Windows 10/11 nào cũng có) ở chế độ app: không thanh địa chỉ, không tab, có biểu tượng
riêng ở thanh tác vụ. Không có Edge thì thử Chrome; không có cả hai thì mở bằng trình duyệt mặc định. Đóng cửa sổ là
app tắt, bot đang chạy cũng dừng.

Tạo biểu tượng ngoài Desktop: `python -m tftbot shortcut` (chỉ cần chạy một lần).
"""

from __future__ import annotations

import logging
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import ThreadingHTTPServer
from pathlib import Path

import cv2
import numpy as np

from tftbot.ui.panel import BotProcess, Panel, make_handler
from tftbot.utils.config_loader import BotConfig, resolve_path

log = logging.getLogger(__name__)

APP_NAME = "Bot DTCL"
ICON_FILE = "assets/app/bot_dtcl.ico"
WINDOW_SIZE = (1440, 920)


def browser_for_app_window() -> str | None:
    """Đường dẫn Edge hoặc Chrome để mở cửa sổ kiểu app; None nếu không thấy."""
    for name in ("msedge", "chrome", "google-chrome", "chromium", "chromium-browser"):
        if found := shutil.which(name):
            return found
    roots = [os.environ.get(k, "") for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    for root in filter(None, roots):
        for rel in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
            if (p := Path(root) / rel).is_file():
                return str(p)
    return None


def app_window_command(browser: str, url: str, profile: Path) -> list[str]:
    """Lệnh mở `url` thành cửa sổ app. Hồ sơ trình duyệt riêng để cửa sổ là một tiến trình riêng: đóng nó thì
    `wait()` trả về (dùng chung hồ sơ thì lệnh giao cho cửa sổ Edge đang mở rồi thoát ngay)."""
    w, h = WINDOW_SIZE
    return [
        browser, f"--app={url}", f"--user-data-dir={profile}", f"--window-size={w},{h}",
        "--no-first-run", "--no-default-browser-check", "--disable-sync", "--disable-extensions",
    ]


def app_profile(base: Path) -> Path:
    """Hồ sơ trình duyệt mới cho mỗi lần mở app. 09/12: còn tiến trình Edge cũ giữ hồ sơ chung (cửa sổ trước tắt
    không sạch) nên lệnh mở giao cho Edge cũ rồi thoát ngay, app tắt luôn. Hồ sơ cũ xóa được thì xóa (đang bị Edge
    cũ giữ thì để lại, lần sau xóa)."""
    base.mkdir(parents=True, exist_ok=True)
    for old in base.iterdir():
        if old.is_dir():
            shutil.rmtree(old, ignore_errors=True)
    profile = base / f"p{os.getpid()}_{int(time.time())}"
    profile.mkdir(parents=True, exist_ok=True)
    return profile


def free_port(preferred: int) -> int:
    """`preferred` nếu còn trống, không thì một cổng trống bất kỳ."""
    for port in (preferred, 0):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return s.getsockname()[1]
    raise OSError("không tìm được cổng trống")


def run_app(cfg: BotConfig, port: int = 8765, bot: BotProcess | None = None, browser: str | None = "auto") -> None:
    """Mở app; trả về khi cửa sổ đóng (hoặc Ctrl+C nếu không mở được cửa sổ riêng)."""
    panel = Panel(cfg, bot)
    server = ThreadingHTTPServer(("127.0.0.1", free_port(port)), make_handler(panel))
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    exe = browser_for_app_window() if browser == "auto" else browser
    try:
        if exe:
            profile = app_profile(resolve_path("logs/.app_window"))
            window = subprocess.Popen(app_window_command(exe, url, profile))
            window.wait()  # người dùng đóng cửa sổ
            time.sleep(0.3)
        else:
            print(f"Không thấy Edge/Chrome: mở {url} bằng trình duyệt mặc định. Đóng cửa sổ này để tắt bot.")
            webbrowser.open(url)
            while True:
                time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        panel.bot.stop()
        server.shutdown()
        server.server_close()


def make_icon(path: Path) -> Path:
    """Vẽ biểu tượng app (khiên xanh, chữ "TFT" vàng) và lưu thành file .ico (ICO chứa ảnh PNG, Windows Vista trở lên)."""
    size = 256
    img = np.zeros((size, size, 4), np.uint8)
    shield = np.array([[128, 14], [228, 48], [218, 150], [128, 244], [38, 150], [28, 48]], np.int32)
    cv2.fillPoly(img, [shield], (60, 40, 22, 255), cv2.LINE_AA)
    cv2.polylines(img, [shield], True, (76, 201, 242, 255), 12, cv2.LINE_AA)
    font = cv2.FONT_HERSHEY_DUPLEX
    (tw, th), _ = cv2.getTextSize("TFT", font, 2.2, 6)
    cv2.putText(img, "TFT", ((size - tw) // 2, 122 + th // 2), font, 2.2, (76, 201, 242, 255), 6, cv2.LINE_AA)
    cv2.putText(img, "BOT", ((size - 104) // 2, 196), font, 1.3, (255, 169, 90, 255), 3, cv2.LINE_AA)
    ok, png = cv2.imencode(".png", img)
    assert ok
    data = png.tobytes()
    header = (0).to_bytes(2, "little") + (1).to_bytes(2, "little") + (1).to_bytes(2, "little")
    entry = bytes([0, 0, 0, 0]) + (1).to_bytes(2, "little") + (32).to_bytes(2, "little")
    entry += len(data).to_bytes(4, "little") + (6 + 16).to_bytes(4, "little")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + entry + data)
    return path


def windowed_python() -> str:
    """pythonw.exe cạnh python đang chạy (Windows: chạy không hiện cửa sổ đen); không có thì dùng python hiện tại."""
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return str(w) if w.is_file() else str(exe)


def shortcut_script(target: str, workdir: str, icon: str, desktop_name: str = APP_NAME) -> str:
    """Lệnh PowerShell tạo lối tắt `<Desktop>\\<desktop_name>.lnk` chạy `target -m tftbot app`."""
    def q(s: str) -> str:
        return "'" + s.replace("'", "''") + "'"

    return (
        "$d=[Environment]::GetFolderPath('Desktop');"
        f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d {q(desktop_name + '.lnk')}));"
        f"$s.TargetPath={q(target)};$s.Arguments='-m tftbot app';$s.WorkingDirectory={q(workdir)};"
        f"$s.IconLocation={q(icon + ',0')};$s.Description='Bot tu choi DTCL (MuMu)';$s.Save();"
        "Write-Output (Join-Path $d " + q(desktop_name + ".lnk") + ")"
    )


def create_shortcut() -> str:
    """Tạo biểu tượng "Bot DTCL" ngoài Desktop (Windows). Trả về đường dẫn lối tắt."""
    if os.name != "nt":
        raise OSError("Tạo biểu tượng Desktop chỉ làm được trên Windows")
    icon = make_icon(resolve_path(ICON_FILE))
    workdir = str(resolve_path("."))
    script = shortcut_script(windowed_python(), workdir, str(icon))
    out = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                         capture_output=True, text=True, check=True)
    return out.stdout.strip()
