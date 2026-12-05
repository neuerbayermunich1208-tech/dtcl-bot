"""Test nạp bot.yaml."""

from pathlib import Path

import pytest

from tftbot.utils.config_loader import ConfigError, load_bot_config


def test_shipped_config_loads():
    cfg = load_bot_config("config/bot.yaml")
    assert cfg.ldconsole_exe.name == "ldconsole.exe"
    assert cfg.adb_exe.name == "adb.exe"


def test_typo_key_is_reported(tmp_path: Path):
    p = tmp_path / "bot.yaml"
    p.write_text("capture:\n  methd: raw\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="capture.methd"):
        load_bot_config(p)


def test_bad_value_is_reported(tmp_path: Path):
    p = tmp_path / "bot.yaml"
    p.write_text("capture:\n  method: minicap\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="capture.method"):
        load_bot_config(p)


def test_custom_adb_path(tmp_path: Path):
    p = tmp_path / "bot.yaml"
    p.write_text('adb_path: "D:/tools/adb.exe"\n', encoding="utf-8")
    assert load_bot_config(p).adb_exe == Path("D:/tools/adb.exe")


def test_missing_file():
    with pytest.raises(ConfigError, match="Không tìm thấy"):
        load_bot_config("config/khong_co.yaml")
