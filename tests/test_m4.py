"""Test M4: lãi, mốc cấp, roll, giữ vàng khi mua tướng, và bộ não bấm mua XP/roll."""

from __future__ import annotations

import numpy as np
import pytest

from tftbot.core.brain import InGameBrain
from tftbot.core.executor import DryRunExecutor
from tftbot.strategy.economy import decide_spend, interest, keep_gold, roll_floor, target_level
from tftbot.strategy.shop import Roster, plan_buys
from tftbot.utils.config_loader import ConfigError, EconomyConfig, GameConfig, load_bot_config
from tftbot.vision.game_reader import Champion, GameState
from tftbot.vision.layout import load_layout
from tftbot.vision.screen_detector import Screen

CHAMPS = {n: Champion(n, c) for n, c in [("Zoe", 1), ("Jax", 2), ("Syndra", 3)]}
ECO = EconomyConfig()
BLANK = np.zeros((720, 1280, 3), np.uint8)


def st(**kw: object) -> GameState:
    base = dict(gold=20, level=5, round=(3, 1), shop=[None] * 5, shop_open=True, bench=[False] * 9, board_units=5)
    base.update(kw)
    return GameState(**base)  # type: ignore[arg-type]


def test_interest() -> None:
    assert [interest(g) for g in (0, 9, 10, 29, 50, 90)] == [0, 0, 1, 2, 5, 5]


def test_target_level_follows_plan() -> None:
    assert target_level((1, 3), ECO) is None
    assert target_level((2, 1), ECO) == 4
    assert target_level((2, 6), ECO) == 5
    assert target_level((3, 5), ECO) == 6
    assert target_level((4, 2), ECO) == 8
    assert target_level((6, 1), ECO) == 9


def test_roll_floor_only_on_roll_rounds() -> None:
    assert roll_floor((4, 2), ECO) == 20
    assert roll_floor((4, 3), ECO) is None


def test_keep_gold_steps_of_ten_capped() -> None:
    assert keep_gold(st(gold=37), ECO) == 30
    assert keep_gold(st(gold=88), ECO) == 50
    assert keep_gold(st(gold=60, round=(4, 2)), ECO) == 20
    assert keep_gold(st(gold=60), EconomyConfig(enabled=False)) == 0


def test_levels_when_behind_plan() -> None:
    assert decide_spend(st(gold=20, level=5, round=(3, 2)), ECO) == "buy_xp"
    assert decide_spend(st(gold=20, level=6, round=(3, 2)), ECO) is None
    assert decide_spend(st(gold=3, level=5, round=(3, 2)), ECO) is None


def test_rolls_down_on_roll_round() -> None:
    assert decide_spend(st(gold=40, level=8, round=(4, 2)), ECO) == "roll"
    assert decide_spend(st(gold=21, level=8, round=(4, 2)), ECO) is None
    assert decide_spend(st(gold=40, level=8, round=(4, 2), shop_open=False), ECO) is None


def test_spends_excess_over_interest_cap() -> None:
    # lỗi trận thử M3: ôm hơn 100 vàng mà vẫn cấp 5
    assert decide_spend(st(gold=104, level=5, round=(3, 3)), ECO) == "buy_xp"
    assert decide_spend(st(gold=104, level=9, round=(5, 1)), ECO) == "roll"
    assert decide_spend(st(gold=52, level=6, round=(3, 3)), ECO) is None


def test_late_game_rolls_above_keep() -> None:
    assert decide_spend(st(gold=40, level=8, round=(4, 5)), ECO) == "roll"
    assert decide_spend(st(gold=30, level=8, round=(4, 5)), ECO) is None
    assert decide_spend(st(gold=40, level=7, round=(4, 1)), ECO) is None


def test_no_decision_without_gold_or_when_disabled() -> None:
    assert decide_spend(st(gold=None), ECO) is None
    assert decide_spend(st(gold=104), EconomyConfig(enabled=False)) is None


def test_buys_keep_interest_but_core_units_may_dip_one_step() -> None:
    cfg = GameConfig(wanted=["Syndra"])
    roster = Roster()
    # 31 vàng: giữ 30. Tướng lấp bàn (Zoe 1 vàng) được mua vì còn 30; tướng muốn (Syndra 3) tụt về 28 >= 20.
    plan = plan_buys(st(gold=31, round=(2, 3), level=4, board_units=2, shop=["Zoe", "Syndra", None, None, None]),
                     roster, cfg, CHAMPS)
    assert plan == [1]
    plan = plan_buys(st(gold=34, round=(2, 3), level=4, board_units=2, shop=["Zoe", "Syndra", None, None, None]),
                     roster, cfg, CHAMPS)
    assert plan == [1, 0]


def test_bad_round_key_rejected(tmp_path) -> None:  # type: ignore[no-untyped-def]
    p = tmp_path / "bot.yaml"
    p.write_text("game:\n  economy:\n    roll_down: {'4.2': 20}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="roll_down"):
        load_bot_config(p)


# ---- bộ não ------------------------------------------------------------------------------

class SeqReader:
    def __init__(self, states: list[GameState]) -> None:
        self.states = states

    def read(self, image: np.ndarray, with_shop: bool = True) -> GameState:
        return self.states.pop(0) if len(self.states) > 1 else self.states[0]

    def find_own_name(self, image: np.ndarray) -> str | None:
        return None

    def read_hp(self, image: np.ndarray, own_name: str) -> int | None:
        return None


class NoOrbs:
    def find(self, image: np.ndarray) -> list:
        return []


def brain_with(states: list[GameState]) -> InGameBrain:
    layout = load_layout((1280, 720))
    return InGameBrain(layout, SeqReader(states), GameConfig(), CHAMPS, [], orbs=NoOrbs())  # type: ignore[arg-type]


def test_brain_buys_xp_with_excess_gold() -> None:
    brain = brain_with([st(gold=104, level=5, round=(3, 3))])
    ex = DryRunExecutor()
    assert brain(Screen.PLANNING, BLANK, ex, brain.layout) == "buy_xp"
    assert ex.actions[0][2:] == (70, 640)


def test_brain_rolls_on_roll_round() -> None:
    brain = brain_with([st(gold=40, level=8, round=(4, 2), board_units=8)])
    ex = DryRunExecutor()
    assert brain(Screen.PLANNING, BLANK, ex, brain.layout) == "roll"
    assert ex.actions[0][2:] == (1210, 504)


def test_brain_stops_spending_when_gold_does_not_drop() -> None:
    s = st(gold=104, level=5, round=(3, 3))
    brain = brain_with([s, s, s, st(gold=104, level=5, round=(3, 4))])
    ex = DryRunExecutor()
    assert brain(Screen.PLANNING, BLANK, ex, brain.layout) == "buy_xp"
    assert brain(Screen.PLANNING, BLANK, ex, brain.layout) == "wait"  # vàng không giảm: ngừng
    assert brain(Screen.PLANNING, BLANK, ex, brain.layout) == "wait"
    assert brain(Screen.PLANNING, BLANK, ex, brain.layout) == "buy_xp"  # vòng mới: thử lại


def test_brain_prefers_buying_units_before_rolling() -> None:
    s = st(gold=40, level=8, round=(4, 2), board_units=8, shop=["Zoe", None, None, None, None])
    brain = brain_with([s])
    brain.roster.owned["Zoe"] = 1
    ex = DryRunExecutor()
    assert brain(Screen.PLANNING, BLANK, ex, brain.layout) == "buy:Zoe"
