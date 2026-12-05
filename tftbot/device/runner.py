"""Chạy lệnh ngoài (adb, ldconsole). Tách riêng để test có thể thay bằng bản giả."""

from __future__ import annotations

import logging
import subprocess
import sys
from typing import Protocol, Sequence

log = logging.getLogger(__name__)


class CommandError(RuntimeError):
    """Lệnh ngoài chạy lỗi hoặc quá thời gian."""


class Runner(Protocol):
    """Kiểu hàm chạy lệnh: nhận danh sách tham số, trả stdout dạng bytes."""

    def __call__(self, args: Sequence[str], timeout: float) -> bytes: ...


def subprocess_runner(args: Sequence[str], timeout: float) -> bytes:
    """Chạy lệnh bằng subprocess, không mở cửa sổ console trên Windows."""
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        proc = subprocess.run(
            list(args),
            capture_output=True,
            timeout=timeout,
            creationflags=flags,
        )
    except FileNotFoundError as exc:
        raise CommandError(f"Không tìm thấy chương trình: {args[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise CommandError(f"Lệnh quá {timeout}s: {' '.join(args)}") from exc
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise CommandError(f"Lệnh lỗi (mã {proc.returncode}): {' '.join(args)}\n{err}")
    return proc.stdout


def decode_text(data: bytes) -> str:
    """Giải mã output văn bản; thử UTF-8 trước, sau đó mã trang của Windows."""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("mbcs" if sys.platform == "win32" else "latin-1", errors="replace")
