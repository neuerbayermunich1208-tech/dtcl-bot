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


def test_roll_window_covers_rest_of_stage() -> None:
    assert roll_floor((4, 1), ECO) is None
    assert roll_floor((4, 2), ECO) == 20
    assert roll_floor((4, 3), ECO) == 20
    assert roll_floor((4, 7), ECO) == 20
    assert roll_floor((5, 1), ECO) is None  # ra khỏi giai đoạn 4: hết cửa sổ
    assert roll_floor((4, 3), ECO, {"4-2"}) is None  # đã roll xong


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
    assert decide_spend(st(gold=40, level=8, round=(4, 5)), ECO, {"4-2"}) == "roll"
    assert decide_spend(st(gold=30, level=8, round=(4, 5)), ECO, {"4-2"}) is None
    assert decide_spend(st(gold=40, level=7, round=(4, 1)), ECO) is None


def test_no_decision_without_gold_or_when_disabled() -> None:
    assert decide_spend(st(gold=None), ECO) is None
    assert decide_spend(st(gold=104), EconomyConfig(enabled=False)) is None


def test_buys_keep_interest_but_core_units_may_dip_one_step() -> None:
    cfg = GameConfig(wanted=["Syndra"])
    roster = Roster()
    # 31 vàng: giữ 30. Mua Syndra xong là đủ quân: tướng muốn (Syndra 3) được tụt về 28 >= 20, tướng lấp (Zoe) thì không.
    plan = plan_buys(st(gold=31, round=(2, 3), level=4, board_units=3, shop=["Zoe", "Syndra", None, None, None]),
                     roster, cfg, CHAMPS)
    assert plan == [1]
    plan = plan_buys(st(gold=34, round=(2, 3), level=4, board_units=3, shop=["Zoe", "Syndra", None, None, None]),
                     roster, cfg, CHAMPS)
    assert plan == [1, 0]
    # Bàn thiếu quân (2 tướng ở cấp 4): tướng lấp cũng được tụt một mốc lãi, giữ máu quan trọng hơn 1 vàng lãi.
    plan = plan_buys(st(gold=31, round=(2, 3), level=4, board_units=2, shop=["Zoe", "Syndra", None, None, None]),
                     roster, cfg, CHAMPS)
    assert plan == [1, 0]


def test_fills_short_board_at_any_stage_with_stronger_units() -> None:
    cfg = GameConfig(wanted=["Nobody"])
    shop = ["Zoe", "Jax", "Syndra", None, None]  # 1, 2, 3 vàng
    # giai đoạn 4, cấp 6, bàn 4 + chờ 0: thiếu quân -> mua tướng mạnh nhất trong mức giá (<= 3 vàng) trước
    plan = plan_buys(st(gold=40, round=(4, 2), level=6, board_units=4, shop=shop), Roster(), cfg, CHAMPS)
    assert plan == [2, 1]  # đủ 6 quân thì thôi
    # đủ quân rồi thì không mua tướng lấp nữa
    assert plan_buys(st(gold=40, round=(4, 2), level=6, board_units=6, shop=shop), Roster(), cfg, CHAMPS) == []
    # cấp 4: chỉ lấp bằng tướng <= 2 vàng
    plan = plan_buys(st(gold=40, round=(4, 2), level=4, board_units=2, shop=shop), Roster(), cfg, CHAMPS)
    assert plan == [1, 0]


def test_buys_last_copy_for_two_star_filler_on_board() -> None:
    cfg = GameConfig(wanted=["Nobody"])
    roster = Roster()
    roster.owned["Jax"] = 2
    s = st(gold=30, round=(4, 2), level=6, board_units=6, shop=["Jax", "Zoe", None, None, None])
    # bản thứ ba là lên 2 sao ngay: luôn mua, dù tướng đang ở bàn hay hàng chờ, dù không thuộc bài
    assert plan_buys(s, roster, cfg, CHAMPS) == [0]
    assert plan_buys(s, roster, cfg, CHAMPS, on_board={"Jax"}) == [0]
    # kể cả khi hàng chờ đầy (game tự ghép, không tốn ô) và đang giữ mốc lãi
    full = st(gold=30, round=(4, 2), level=6, board_units=6, bench=[True] * 9, shop=["Jax", "Zoe", None, None, None])
    assert plan_buys(full, roster, cfg, CHAMPS) == [0]


def test_bad_round_key_rejected(tmp_path) -> None:  # type: ignore[no-untyped-def]
    p = tmp_path / "bot.yaml"
    p.write_text("game:\n  economy:\n    profiles:\n      x:\n        roll_down: {'4.2': 20}\n", encoding="utf-8")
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
    t = [0.0]

    def clock() -> float:  # mỗi lần hỏi giờ trôi 0,5 giây: shop giả không đổi sau roll nên phải chờ đủ lâu
        t[0] += 0.5
        return t[0]

    return InGameBrain(layout, SeqReader(states), GameConfig(look_around=False), CHAMPS, [], orbs=NoOrbs(),  # type: ignore[arg-type]
                       clock=clock)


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


def test_rolls_on_4_3_when_4_2_was_spent_leveling() -> None:
    # 4-2 còn cấp 7: lên cấp trước
    assert decide_spend(st(gold=62, level=7, round=(4, 2)), ECO) == "buy_xp"
    # 4-3 đủ cấp 8, chưa roll xong: roll xuống 20 (trước đây bỏ lỡ vì chỉ roll đúng 4-2)
    assert decide_spend(st(gold=40, level=8, round=(4, 3)), ECO) == "roll"
    assert keep_gold(st(gold=40, level=8, round=(4, 3)), ECO) == 20


def test_roll_window_forces_roll_from_4_5() -> None:
    assert decide_spend(st(gold=40, level=7, round=(4, 4)), ECO) == "buy_xp"
    assert decide_spend(st(gold=40, level=7, round=(4, 5)), ECO) == "roll"  # quá hạn: roll luôn
    assert decide_spend(st(gold=21, level=7, round=(4, 5)), ECO) == "buy_xp"  # hết vàng trên sàn


def test_no_roll_down_again_after_done() -> None:
    assert decide_spend(st(gold=28, level=8, round=(4, 4)), ECO) == "roll"
    assert decide_spend(st(gold=28, level=8, round=(4, 4)), ECO, {"4-2"}) is None
    assert keep_gold(st(gold=28, level=8, round=(4, 4)), ECO, {"4-2"}) == 20  # mốc lãi bình thường


def test_brain_marks_roll_done_at_floor_and_stops() -> None:
    brain = brain_with([
        st(gold=24, level=8, round=(4, 3), board_units=8),
        st(gold=22, level=8, round=(4, 3), board_units=8),
        st(gold=20, level=8, round=(4, 3), board_units=8),
        st(gold=26, level=8, round=(4, 4), board_units=8),
    ])
    ex = DryRunExecutor()
    assert brain(Screen.PLANNING, BLANK, ex, brain.layout) == "roll"
    assert brain(Screen.PLANNING, BLANK, ex, brain.layout) == "roll"
    assert brain.roll_done == set()
    assert brain(Screen.PLANNING, BLANK, ex, brain.layout) == "wait"
    assert brain.roll_done == {"4-2"}
    assert brain(Screen.PLANNING, BLANK, ex, brain.layout) == "wait"  # vòng sau không roll xuống lại
    brain.reset()
    assert brain.roll_done == set()


# ---- hồ sơ kinh tế và luật máu ------------------------------------------------------------

def eco(profile: str) -> EconomyConfig:
    return EconomyConfig(profile=profile)


def test_shipped_profiles_match_code_defaults() -> None:
    shipped = load_bot_config().game.economy
    assert shipped.profile == "fast8"
    assert shipped.profiles == EconomyConfig().profiles


def test_unknown_profile_rejected() -> None:
    with pytest.raises(ValueError, match="hồ sơ"):
        EconomyConfig(profile="khong_co")


def test_fast9_holds_gold_at_8_then_rolls_at_9() -> None:
    cfg = eco("fast9")
    assert decide_spend(st(gold=40, level=8, round=(4, 3)), cfg) is None  # không roll ở 4-2..4-7
    assert decide_spend(st(gold=40, level=8, round=(5, 1)), cfg) == "buy_xp"  # lên 9 ở 5-1
    assert decide_spend(st(gold=40, level=9, round=(5, 2)), cfg) == "roll"  # rồi mới roll xuống 20
    assert decide_spend(st(gold=21, level=9, round=(5, 2)), cfg) is None


def test_reroll_5_stays_level_5_and_slow_rolls() -> None:
    cfg = eco("reroll_5")
    assert decide_spend(st(gold=40, level=5, round=(3, 2)), cfg) is None  # không lên 6
    assert decide_spend(st(gold=58, level=5, round=(3, 3)), cfg) == "roll"  # roll phần trên 50
    assert decide_spend(st(gold=51, level=5, round=(3, 3)), cfg) is None
    assert decide_spend(st(gold=40, level=5, round=(4, 1)), cfg) == "buy_xp"  # hết slow roll: lên cấp
    assert decide_spend(st(gold=30, level=8, round=(4, 3)), cfg) is None  # không roll xuống 20


def test_reroll_6_levels_to_6_at_3_1_then_slow_rolls() -> None:
    cfg = eco("reroll_6")
    assert decide_spend(st(gold=40, level=5, round=(3, 1)), cfg) == "buy_xp"
    assert decide_spend(st(gold=58, level=6, round=(3, 4)), cfg) == "roll"
    assert decide_spend(st(gold=58, level=7, round=(4, 2)), cfg) == "buy_xp"  # sau 4-1: dư vàng lên cấp


def test_reroll_7_slow_rolls_from_3_5() -> None:
    cfg = eco("reroll_7")
    assert decide_spend(st(gold=40, level=6, round=(3, 5)), cfg) == "buy_xp"
    assert decide_spend(st(gold=58, level=7, round=(3, 6)), cfg) == "roll"
    assert decide_spend(st(gold=58, level=7, round=(3, 4)), cfg) == "buy_xp"  # trước 3-5: dư vàng lên cấp


def test_panic_hp_rolls_down_to_10() -> None:
    assert decide_spend(st(gold=40, level=5, round=(3, 3), hp=25), ECO) == "roll"
    assert decide_spend(st(gold=11, level=6, round=(3, 3), hp=25), ECO) is None
    assert decide_spend(st(gold=40, level=6, round=(3, 3), hp=25, shop_open=False), ECO) is None
    assert keep_gold(st(gold=40, round=(3, 3), hp=25), ECO) == 10


def test_low_hp_rolls_down_to_30_instead_of_holding_50() -> None:
    cfg = eco("reroll_6")
    assert decide_spend(st(gold=50, level=6, round=(3, 4), hp=45), cfg) == "roll"
    assert decide_spend(st(gold=31, level=6, round=(3, 4), hp=45), cfg) is None
    assert decide_spend(st(gold=50, level=6, round=(3, 4), hp=80), cfg) is None
    assert decide_spend(st(gold=50, level=6, round=(3, 4), hp=None), cfg) is None  # chưa đọc được máu
    assert keep_gold(st(gold=50, round=(3, 4), hp=45), cfg) == 30


def test_no_xp_when_gold_cannot_finish_level() -> None:
    # trận thử 10: 4-2 cấp 7, 27 vàng, xp 0/60: bấm XP tới còn 2 vàng mà không lên 8
    s = st(round=(4, 2), level=7, gold=27, xp=(0, 60))
    kind = decide_spend(s, ECO)
    assert kind != "buy_xp"
    assert decide_spend(st(round=(4, 2), level=7, gold=90, xp=(0, 60)), ECO) == "buy_xp"
    assert decide_spend(st(round=(4, 2), level=7, gold=45, xp=(48, 60)), ECO) == "buy_xp"


def test_from_level_six_keep_thirty_gold_after_leveling() -> None:
    # 3-5 cấp 6 muốn lên 7 (chuỗi thắng): xp 0/36 cần 36 vàng; 60 vàng thì còn 24 < 30 nên chưa lên
    from tftbot.strategy.economy import decide_spend_why
    r7 = ECO.model_copy(update={"profile": "reroll_7"})
    assert decide_spend_why(st(round=(3, 5), level=6, gold=60, xp=(0, 36)), r7) is None or \
        decide_spend_why(st(round=(3, 5), level=6, gold=60, xp=(0, 36)), r7)[0] != "buy_xp"  # type: ignore[index]
    assert decide_spend(st(round=(3, 5), level=6, gold=70, xp=(0, 36)), r7) == "buy_xp"
    # từ 4-1 phải ổn định: lên cấp theo mốc dù còn dưới 30 (trận thử 11: cấp 6 ở 4-1 với 63 vàng)
    assert decide_spend(st(round=(4, 1), level=6, gold=63, xp=(0, 36)), ECO) == "buy_xp"
    # cấp 5 thì không giữ 30
    assert decide_spend(st(round=(3, 2), level=5, gold=20, xp=(10, 20)), ECO) == "buy_xp"


def test_lose_streak_levels_later_in_stage_two() -> None:
    assert target_level((2, 1), ECO, streak=-2) == 3
    assert target_level((2, 5), ECO, streak=-3) == 4
    assert target_level((3, 2), ECO, streak=-3) == 6
