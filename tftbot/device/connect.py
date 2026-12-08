"""Ghép các bước: đọc cấu hình → dò máy (LDPlayer hoặc MuMu) → tạo AdbClient."""

from __future__ import annotations

import logging

from tftbot.device.adb_client import AdbClient
from tftbot.device.ldplayer import Instance, LDConsole, resolve_serial
from tftbot.device.mumu import MuMuManager
from tftbot.device.runner import CommandError, Runner, subprocess_runner
from tftbot.utils.config_loader import BotConfig

log = logging.getLogger(__name__)


def make_console(cfg: BotConfig, runner: Runner = subprocess_runner) -> LDConsole | MuMuManager:
    """Tạo bộ liệt kê máy theo trình giả lập trong cấu hình."""
    if cfg.emulator == "mumu":
        return MuMuManager(cfg.mumu_manager_exe, runner, cfg.adb.command_timeout_s)
    return LDConsole(cfg.ldconsole_exe, runner, cfg.adb.command_timeout_s)


def pick_instances(all_instances: list[Instance], wanted: list[int]) -> list[Instance]:
    """Lọc instance theo cấu hình. `wanted` rỗng = mọi instance đang chạy."""
    if not wanted:
        return [i for i in all_instances if i.running]
    by_index = {i.index: i for i in all_instances}
    missing = [w for w in wanted if w not in by_index]
    if missing:
        raise CommandError(f"Không có máy số {missing} trong danh sách của trình giả lập")
    return [by_index[w] for w in wanted]


def connect_instance(cfg: BotConfig, instance: Instance, runner: Runner = subprocess_runner) -> AdbClient:
    """Kết nối ADB tới một instance (thử lại vài lần) và trả về client."""
    if not instance.running:
        raise CommandError(f"Instance {instance.index} ({instance.name}) chưa bật")
    last: Exception | None = None
    for attempt in range(1, cfg.adb.connect_retries + 1):
        try:
            serial = resolve_serial(instance, cfg.adb_exe, runner, cfg.adb.command_timeout_s)
            client = AdbClient(
                cfg.adb_exe,
                serial,
                runner=runner,
                timeout=cfg.adb.command_timeout_s,
                capture_method=cfg.capture.method,
                fallback_to_png=cfg.capture.fallback_to_png,
                drag_method=cfg.input.drag_method,
                default_drag_ms=cfg.input.default_drag_ms,
            )
            log.info("Đã kết nối instance %d (%s) qua %s", instance.index, instance.name, serial)
            return client
        except CommandError as exc:
            last = exc
            log.warning("Kết nối lần %d thất bại: %s", attempt, exc)
    raise CommandError(str(last))


def connect_all(cfg: BotConfig, runner: Runner = subprocess_runner) -> list[tuple[Instance, AdbClient]]:
    """Dò và kết nối mọi instance được chọn trong cấu hình."""
    console = make_console(cfg, runner)
    chosen = pick_instances(console.list_instances(), cfg.instances)
    return [(inst, connect_instance(cfg, inst, runner)) for inst in chosen]
