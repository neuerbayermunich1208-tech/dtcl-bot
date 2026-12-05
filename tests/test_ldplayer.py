"""Test phân tích output ldconsole và adb devices."""

from pathlib import Path

import pytest

from tests.conftest import FakeRunner
from tftbot.device.ldplayer import Instance, parse_adb_devices, parse_list2, resolve_serial
from tftbot.device.runner import CommandError

LIST2_LD9 = (
    "0,LDPlayer,198170,264380,1,7212,7344,1280,720,240\r\n"
    "1,LDPlayer-1,0,0,0,-1,-1,1600,900,240\r\n"
    "2,Acc phu, test,330000,330002,1,9100,9200,1920,1080,280\r\n"
)
LIST2_OLD = "0,LDPlayer,198170,264380,1,7212,7344\n"


def test_parse_list2_ld9_columns():
    found = parse_list2(LIST2_LD9)
    assert [i.index for i in found] == [0, 1, 2]
    assert found[0] == Instance(0, "LDPlayer", True, 7212, 1280, 720, 240)
    assert found[1].running is False
    assert found[2].name == "Acc phu, test"
    assert (found[2].width, found[2].height) == (1920, 1080)


def test_parse_list2_old_format_and_garbage():
    found = parse_list2(LIST2_OLD + "\nkhong hop le\n")
    assert len(found) == 1
    assert found[0].width is None and found[0].running


def test_serials_follow_index():
    inst = Instance(2, "x", True, 1)
    assert inst.emulator_serial == "emulator-5558"
    assert inst.tcp_serial == "127.0.0.1:5559"


def test_parse_adb_devices():
    out = "List of devices attached\nemulator-5554\tdevice\n127.0.0.1:5557\toffline\n\n"
    assert parse_adb_devices(out) == {"emulator-5554": "device", "127.0.0.1:5557": "offline"}


def test_resolve_serial_prefers_listed_emulator():
    runner = FakeRunner(lambda a: b"List of devices attached\nemulator-5554\tdevice\n")
    assert resolve_serial(Instance(0, "x", True, 1), Path("adb"), runner) == "emulator-5554"
    assert len(runner.calls) == 1


def test_resolve_serial_connects_over_tcp():
    def respond(args):
        if args[1] == "devices":
            return b"List of devices attached\n"
        return b"connected to 127.0.0.1:5557\n"

    runner = FakeRunner(respond)
    assert resolve_serial(Instance(1, "x", True, 1), Path("adb"), runner) == "127.0.0.1:5557"
    assert runner.calls[-1] == ["adb", "connect", "127.0.0.1:5557"]


def test_resolve_serial_fails_with_hint():
    def respond(args):
        if args[1] == "devices":
            return b"List of devices attached\n"
        return b"cannot connect to 127.0.0.1:5555\n"

    with pytest.raises(CommandError, match="Gỡ lỗi ADB"):
        resolve_serial(Instance(0, "x", True, 1), Path("adb"), FakeRunner(respond))
