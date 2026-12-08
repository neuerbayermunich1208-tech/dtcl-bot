"""Chuỗi thắng/thua suy từ máu, và lên cấp sớm khi chuỗi thắng."""

from __future__ import annotations

import numpy as np

from tftbot.strategy.economy import decide_spend_why, target_level
from tftbot.strategy.streak import StreakTracker, is_pvp, next_round
from tftbot.utils.config_loader import EconomyConfig
from tftbot.vision.game_reader import GameState

ECO = EconomyConfig()


def st(**kw: object) -> GameState:
    base = dict(gold=30, level=5, round=(3, 1), shop=[None] * 5, shop_open=True, bench=[False] * 9, board_units=5)
    base.update(kw)
    return GameState(**base)  # type: ignore[arg-type]


def test_round_helpers() -> None:
    assert next_round((1, 4)) == (2, 1)
    assert next_round((2, 7)) == (3, 1)
    assert next_round((3, 3)) == (3, 4)
    assert is_pvp((2, 1)) and not is_pvp((2, 4)) and not is_pvp((2, 7)) and not is_pvp((1, 2))


def test_streak_from_hp() -> None:
    t = StreakTracker()
    assert t.observe((2, 1), 100) is None
    assert t.observe((2, 2), 100) == "win"
    assert t.observe((2, 3), 100) == "win"
    assert t.observe((2, 3), 50) is None  # mỗi vòng chỉ lấy số máu đầu tiên
    assert t.observe((2, 4), 100) == "win"
    assert t.streak == 3
    assert t.observe((2, 5), 100) is None  # vòng đi chợ 2-4 không tính
    assert t.observe((2, 6), 95) == "loss"
    assert t.streak == -1
    assert t.observe((3, 1), 90) is None  # thiếu số máu của 2-7: không đổi chuỗi
    assert t.observe((3, 2), 82) == "loss"
    assert t.streak == -2
    t.reset()
    assert t.streak == 0 and not t.hp_at


def test_win_streak_levels_one_earlier() -> None:
    assert target_level((3, 1), ECO) == 5
    assert target_level((3, 1), ECO, streak=3) == 6
    assert target_level((3, 1), ECO, streak=2) == 5
    assert target_level((3, 1), ECO, streak=-4) == 5
    assert target_level((3, 5), ECO, streak=5) == 6  # tối đa cấp 6
    assert target_level((4, 2), ECO, streak=5) == 8  # từ giai đoạn 4 theo hồ sơ
    reroll5 = ECO.model_copy(update={"profile": "reroll_5"})
    assert target_level((3, 1), reroll5, streak=5) == 5  # reroll tướng 1 vàng: giữ cấp 5
    reroll7 = ECO.model_copy(update={"profile": "reroll_7"})
    assert target_level((3, 5), reroll7, streak=5) == 7  # không hạ mốc của hồ sơ
    off = ECO.model_copy(update={"win_streak_min": 0})
    assert target_level((3, 1), off, streak=5) == 5


def test_spend_explains_streak_level() -> None:
    kind, why = decide_spend_why(st(), ECO, streak=4)  # type: ignore[misc]
    assert kind == "buy_xp" and "chuỗi thắng" in why
    assert decide_spend_why(st(), ECO, streak=0) is None


def test_brain_records_streak_and_needs_three_reads_for_big_drop() -> None:
    from tests.test_m5 import BLANK, HpReader, brain
    from tftbot.vision.screen_detector import Screen

    s = st(round=(2, 2), shop_open=False, gold=0)
    b = brain(s, [])
    b.own_name = "me"
    reader = HpReader(s, 100)
    b.reader = reader  # type: ignore[assignment]
    t = [0.0]
    b.clock = lambda: t[0]

    def tick(rnd: tuple[int, int], hp: int, screen: Screen = Screen.PLANNING) -> None:
        reader.state = st(round=rnd, shop_open=False, gold=0)
        reader.hp = hp
        t[0] += 30
        b._update_hp(reader.state, BLANK, t[0], planning=screen is Screen.PLANNING)

    tick((2, 2), 100), tick((2, 2), 100)
    assert b.hp == 100
    tick((2, 3), 100), tick((2, 3), 100)
    assert b.streak.streak == 1
    tick((2, 5), 60), tick((2, 5), 60)
    assert b.hp == 100  # tụt 40 máu: hai lần đọc chưa đủ
    tick((2, 5), 60)
    assert b.hp == 60
    assert b.streak.streak == 1  # không có số máu 2-4 nên 2-5 chưa so được
    tick((2, 6), 52, Screen.COMBAT), tick((2, 6), 52, Screen.COMBAT)
    assert b.hp == 52 and (2, 6) not in b.streak.hp_at  # lúc giao tranh không ghi chuỗi
