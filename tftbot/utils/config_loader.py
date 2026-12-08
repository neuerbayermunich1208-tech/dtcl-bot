"""Nạp và kiểm tra file cấu hình YAML bằng pydantic."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class ConfigError(Exception):
    """Lỗi cấu hình, kèm tên file và vị trí sai để người dùng sửa."""


class _Strict(BaseModel):
    """Model gốc: báo lỗi khi gặp khóa lạ (thường do gõ sai tên)."""

    model_config = ConfigDict(extra="forbid")


class CaptureConfig(_Strict):
    """Cách chụp màn hình."""

    method: Literal["raw", "png"] = "raw"
    fallback_to_png: bool = True


class InputConfig(_Strict):
    """Cách gửi thao tác chạm/kéo."""

    drag_method: Literal["swipe", "draganddrop"] = "swipe"
    default_drag_ms: int = Field(450, ge=50, le=5000)


class AdbConfig(_Strict):
    """Tham số gọi adb."""

    command_timeout_s: float = Field(10, gt=0)
    connect_retries: int = Field(3, ge=1)


class LoggingConfig(_Strict):
    """Tham số ghi log."""

    level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    dir: str = "logs"
    screenshot_on_error: bool = True


class BotConfig(_Strict):
    """Cấu hình chung `config/bot.yaml`."""

    emulator: Literal["ldplayer", "mumu"] = "ldplayer"
    ldplayer_dir: str = "C:/LDPlayer/LDPlayer9"
    mumu_dir: str = "C:/Program Files/Netease/MuMuPlayer"
    adb_path: str | None = None
    instances: list[int] = Field(default_factory=lambda: [0])
    layout: str = "auto"
    capture: CaptureConfig = Field(default_factory=CaptureConfig)
    input: InputConfig = Field(default_factory=InputConfig)
    adb: AdbConfig = Field(default_factory=AdbConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)

    @property
    def ldconsole_exe(self) -> Path:
        """Đường dẫn ldconsole.exe."""
        return Path(self.ldplayer_dir) / "ldconsole.exe"

    @property
    def mumu_manager_exe(self) -> Path:
        """Đường dẫn MuMuManager.exe."""
        from tftbot.device.mumu import MANAGER_CANDIDATES, find_executable

        return find_executable(Path(self.mumu_dir), MANAGER_CANDIDATES)

    @property
    def adb_exe(self) -> Path:
        """Đường dẫn adb.exe (mặc định lấy trong thư mục của trình giả lập)."""
        if self.adb_path:
            return Path(self.adb_path)
        if self.emulator == "mumu":
            from tftbot.device.mumu import ADB_CANDIDATES, find_executable

            return find_executable(Path(self.mumu_dir), ADB_CANDIDATES)
        return Path(self.ldplayer_dir) / "adb.exe"


def resolve_path(path: str | Path) -> Path:
    """Đổi đường dẫn tương đối (tính từ gốc dự án) thành tuyệt đối."""
    p = Path(path)
    return p if p.is_absolute() else PROJECT_ROOT / p


def load_yaml(path: str | Path) -> dict:
    """Đọc một file YAML thành dict; file rỗng trả về dict rỗng."""
    p = resolve_path(path)
    if not p.exists():
        raise ConfigError(f"Không tìm thấy file cấu hình: {p}")
    try:
        with p.open(encoding="utf-8") as f:
            data = yaml.safe_load(f)
    except yaml.YAMLError as exc:
        raise ConfigError(f"File {p} sai cú pháp YAML: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"File {p} phải là một bảng khóa: giá trị (mapping).")
    return data


def load_bot_config(path: str | Path = "config/bot.yaml") -> BotConfig:
    """Nạp `bot.yaml` và kiểm tra kiểu dữ liệu."""
    data = load_yaml(path)
    try:
        return BotConfig.model_validate(data)
    except ValidationError as exc:
        lines = [f"Cấu hình {path} không hợp lệ:"]
        for err in exc.errors():
            loc = ".".join(str(x) for x in err["loc"])
            lines.append(f"  - {loc}: {err['msg']}")
        raise ConfigError("\n".join(lines)) from exc
