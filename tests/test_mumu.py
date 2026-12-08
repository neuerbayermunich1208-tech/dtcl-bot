"""Test dò máy MuMu và cấu hình chọn trình giả lập."""

import json
from pathlib import Path

import pytest

from tests.conftest import FakeRunner
from tftbot.device.connect import make_console
from tftbot.device.ldplayer import LDConsole, resolve_serial
from tftbot.device.mumu import MuMuManager, default_serial, find_executable, parse_info
from tftbot.device.runner import CommandError
from tftbot.utils.config_loader import BotConfig

ONE = {"index": "0", "name": "Android Device", "is_android_started": True,
       "adb_host_ip": "127.0.0.1", "adb_port": 16384, "pid": 1234}
MANY = {
    "0": ONE,
    "1": {"index": "1", "name": "Acc phu", "is_android_started": False, "is_process_started": False},
}


def test_parse_single_instance():
    [inst] = parse_info(json.dumps(ONE))
    assert inst.index == 0 and inst.running and inst.pid == 1234
    assert inst.serial_hint == "127.0.0.1:16384"


def test_parse_many_and_default_port():
    found = parse_info(json.dumps(MANY))
    assert [i.index for i in found] == [0, 1]
    assert found[1].running is False
    assert found[1].serial_hint == default_serial(1) == "127.0.0.1:16416"


def test_parse_garbage():
    with pytest.raises(CommandError):
        parse_info("khong phai json")


def test_manager_command():
    runner = FakeRunner(lambda a: json.dumps(ONE).encode())
    found = MuMuManager(Path("MuMuManager.exe"), runner).list_instances()
    assert runner.calls[0] == ["MuMuManager.exe", "info", "-v", "all"]
    assert found[0].name == "Android Device"


def test_resolve_serial_uses_hint():
    [inst] = parse_info(json.dumps(ONE))

    def respond(args):
        if args[1] == "devices":
            return b"List of devices attached\n"
        return b"connected to 127.0.0.1:16384\n"

    runner = FakeRunner(respond)
    assert resolve_serial(inst, Path("adb"), runner) == "127.0.0.1:16384"
    assert runner.calls[-1] == ["adb", "connect", "127.0.0.1:16384"]


def test_find_executable_prefers_existing(tmp_path: Path):
    (tmp_path / "shell").mkdir()
    (tmp_path / "shell" / "adb.exe").write_bytes(b"")
    assert find_executable(tmp_path, ("nx_main/adb.exe", "shell/adb.exe")) == tmp_path / "shell" / "adb.exe"
    assert find_executable(tmp_path, ("nx_main/x.exe",)) == tmp_path / "nx_main" / "x.exe"


def test_config_picks_emulator():
    mumu = BotConfig(emulator="mumu", mumu_dir="D:/MuMu")
    assert isinstance(make_console(mumu), MuMuManager)
    assert mumu.adb_exe.parent.name in ("nx_main", "shell")
    ld = BotConfig(emulator="ldplayer")
    assert isinstance(make_console(ld), LDConsole)
    assert ld.adb_exe.name == "adb.exe"
