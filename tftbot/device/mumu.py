"""Dò các máy Android của MuMu Player 12 qua `MuMuManager.exe info -v all`."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from tftbot.device.ldplayer import Instance
from tftbot.device.runner import CommandError, Runner, decode_text, subprocess_runner

log = logging.getLogger(__name__)

# MuMu 12 đánh cổng ADB 16384, 16416, 16448... (mỗi máy cách nhau 32).
_BASE_PORT = 16384
_PORT_STEP = 32

# Các vị trí thường gặp của file thực thi, tính từ thư mục cài MuMu.
MANAGER_CANDIDATES = ("nx_main/MuMuManager.exe", "shell/MuMuManager.exe")
ADB_CANDIDATES = ("nx_main/adb.exe", "shell/adb.exe")


def find_executable(root: Path, candidates: tuple[str, ...]) -> Path:
    """Trả về file đầu tiên tồn tại trong `candidates`; không có thì trả về ứng viên đầu."""
    for rel in candidates:
        p = root / rel
        if p.exists():
            return p
    return root / candidates[0]


def default_serial(index: int) -> str:
    """Serial ADB mặc định của máy MuMu thứ `index`."""
    return f"127.0.0.1:{_BASE_PORT + _PORT_STEP * index}"


def _truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes")
    return bool(value)


def _to_instance(key: str | int, info: dict) -> Instance:
    index = int(info.get("index", key))
    ip = info.get("adb_host_ip") or "127.0.0.1"
    port = info.get("adb_port")
    serial = f"{ip}:{port}" if port else default_serial(index)
    pid = info.get("pid") or info.get("headless_pid") or -1
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        pid = -1
    return Instance(
        index=index,
        name=str(info.get("name", f"MuMu-{index}")),
        running=_truthy(info.get("is_android_started", False)),
        pid=pid,
        serial_hint=serial,
    )


def parse_info(output: str) -> list[Instance]:
    """Phân tích JSON của `MuMuManager info -v all`.

    Có một máy: JSON là thông tin của máy đó. Nhiều máy: JSON là bảng {chỉ_số: thông_tin}.
    """
    try:
        data = json.loads(output)
    except json.JSONDecodeError as exc:
        raise CommandError(f"MuMuManager trả về dữ liệu không phải JSON: {output[:200]!r}") from exc
    if not isinstance(data, dict):
        raise CommandError("MuMuManager trả về dữ liệu không đúng dạng")
    if "index" in data or "is_android_started" in data:
        items = [(data.get("index", 0), data)]
    else:
        items = [(k, v) for k, v in data.items() if isinstance(v, dict)]
    return sorted((_to_instance(k, v) for k, v in items), key=lambda i: i.index)


class MuMuManager:
    """Gọi `MuMuManager.exe` để liệt kê máy Android."""

    def __init__(self, exe: Path, runner: Runner = subprocess_runner, timeout: float = 10) -> None:
        self.exe = exe
        self._run = runner
        self.timeout = timeout

    def list_instances(self) -> list[Instance]:
        """Trả về mọi máy (cả đang tắt)."""
        out = self._run([str(self.exe), "info", "-v", "all"], self.timeout)
        found = parse_info(decode_text(out))
        log.info("Tìm thấy %d máy MuMu", len(found))
        return found
