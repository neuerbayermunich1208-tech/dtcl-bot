"""Dò các instance LDPlayer qua `ldconsole list2` và tìm serial ADB tương ứng.

`Instance` và `resolve_serial` dùng chung cho mọi trình giả lập (xem thêm `mumu.py`).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from tftbot.device.runner import CommandError, Runner, decode_text, subprocess_runner

log = logging.getLogger(__name__)

# LDPlayer đánh cổng ADB theo chỉ số instance: 5554, 5556, 5558...
_BASE_EMULATOR_PORT = 5554


@dataclass(frozen=True)
class Instance:
    """Một instance LDPlayer."""

    index: int
    name: str
    running: bool
    pid: int
    width: int | None = None
    height: int | None = None
    dpi: int | None = None
    # Serial ADB do trình giả lập báo sẵn (MuMu); None = suy ra theo quy ước LDPlayer.
    serial_hint: str | None = None

    @property
    def emulator_serial(self) -> str:
        """Serial dạng `emulator-5554` mà adb thường thấy."""
        return f"emulator-{_BASE_EMULATOR_PORT + 2 * self.index}"

    @property
    def tcp_serial(self) -> str:
        """Serial dạng `127.0.0.1:5555` dùng khi phải `adb connect`."""
        return f"127.0.0.1:{_BASE_EMULATOR_PORT + 1 + 2 * self.index}"


def _int_or_none(value: str) -> int | None:
    try:
        return int(value)
    except ValueError:
        return None


def parse_list2(output: str) -> list[Instance]:
    """Phân tích output của `ldconsole list2`.

    Mỗi dòng: index,tên,hwnd_trên,hwnd_gắn,đang_chạy,pid,pid_vbox[,rộng,cao,dpi].
    Tên có thể chứa dấu phẩy nên đọc 5 cột đầu/cuối theo vị trí.
    """
    instances: list[Instance] = []
    for raw in output.splitlines():
        line = raw.strip()
        if not line:
            continue
        parts = line.split(",")
        if len(parts) < 7 or not parts[0].isdigit():
            log.debug("Bỏ qua dòng list2 không hợp lệ: %r", line)
            continue
        # Số cột cố định sau tên: 5 (bản cũ) hoặc 8 (LDPlayer 9 có rộng, cao, dpi).
        tail = 8 if len(parts) >= 10 and all(p.strip().lstrip("-").isdigit() for p in parts[-8:]) else 5
        name = ",".join(parts[1 : len(parts) - tail])
        rest = parts[len(parts) - tail :]
        running = rest[2].strip() == "1"
        pid = _int_or_none(rest[3]) or -1
        width = height = dpi = None
        if tail == 8:
            width, height, dpi = (_int_or_none(x) for x in rest[5:8])
        instances.append(
            Instance(int(parts[0]), name, running, pid, width, height, dpi)
        )
    return instances


class LDConsole:
    """Gọi `ldconsole.exe` để liệt kê instance."""

    def __init__(self, exe: Path, runner: Runner = subprocess_runner, timeout: float = 10) -> None:
        self.exe = exe
        self._run = runner
        self.timeout = timeout

    def list_instances(self) -> list[Instance]:
        """Trả về mọi instance (cả đang tắt)."""
        out = self._run([str(self.exe), "list2"], self.timeout)
        found = parse_list2(decode_text(out))
        log.info("Tìm thấy %d instance LDPlayer", len(found))
        return found


def parse_adb_devices(output: str) -> dict[str, str]:
    """Phân tích `adb devices` thành {serial: trạng thái}."""
    devices: dict[str, str] = {}
    for line in output.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2:
            devices[parts[0]] = parts[1]
    return devices


def resolve_serial(
    instance: Instance, adb_exe: Path, runner: Runner = subprocess_runner, timeout: float = 10
) -> str:
    """Tìm serial ADB đang online của instance; nếu chưa có thì thử `adb connect`."""
    devices = parse_adb_devices(decode_text(runner([str(adb_exe), "devices"], timeout)))
    if instance.serial_hint:
        candidates: tuple[str, ...] = (instance.serial_hint,)
        tcp = instance.serial_hint
    else:
        candidates = (instance.emulator_serial, instance.tcp_serial)
        tcp = instance.tcp_serial
    for serial in candidates:
        if devices.get(serial) == "device":
            return serial
    out = decode_text(runner([str(adb_exe), "connect", tcp], timeout))
    if "connected" in out and "cannot" not in out:
        return tcp
    raise CommandError(
        f"Không kết nối được ADB tới instance {instance.index} ({instance.name}). "
        "LDPlayer: bật 'Gỡ lỗi ADB' trong Cài đặt > Khác. "
        "MuMu: kiểm tra máy Android đã khởi động xong."
    )
