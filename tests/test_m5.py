"""Test M5 phần A: nạp đội hình meta, chấm điểm/đổi bài, chọn lõi, và bộ não dùng bài đang theo."""

from __future__ import annotations

from collections import Counter

import numpy as np
import pytest

from tftbot.core.brain import InGameBrain
from tftbot.core.executor import DryRunExecutor
from tftbot.strategy.comps import (
    Comp,
    CompPlanner,
    CompUnit,
    load_comps,
    pick_augment,
    score_comp,
)
from tftbot.strategy.shop import Roster, plan_buys
from tftbot.utils.config_loader import ConfigError, EconomyConfig, GameConfig, load_yaml
from tftbot.vision.game_reader import Champion, GameState, load_champions
from tftbot.vision.layout import load_layout
from tftbot.vision.screen_detector import Screen

BLANK = np.zeros((720, 1280, 3), np.uint8)


def comp(key: str, tier: str = "B", profile: str = "fast8", **units: bool) -> Comp:
    us = {n: CompUnit(n, "carry" if core else "support", core, None, ("Infinity Edge",) if core else ()) for n, core in units.items()}
    return Comp(key, key.title(), tier, profile, us, early=("Zoe",), augments=("Jinx Heart",))


def st(**kw: object) -> GameState:
    base = dict(gold=20, level=5, round=(2, 1), shop=[None] * 5, shop_open=True, bench=[False] * 9, board_units=4)
    base.update(kw)
    return GameState(**base)  # type: ignore[arg-type]


# ---- dữ liệu thật trong repo -----------------------------------------------------------

def test_repo_comps_load_and_validate() -> None:
    champs = load_champions("data/champions.yaml")
    completed = (load_yaml("data/items.yaml").get("completed") or {}).keys()
    comps = load_comps("data/comps", champs, completed, EconomyConfig().profiles)
    assert len(comps) >= 8
    for c in comps:
        assert c.core, f"{c.key} chưa có tướng chính"
        assert c.carries, f"{c.key} chưa có tướng chủ lực"
        assert c.item_plan(), f"{c.key} chưa ghi đồ"


def test_bad_comp_reports_every_error(tmp_path) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "x.yaml").write_text(
        "name: X\ntier: Z\nprofile: nope\nunits:\n  Nobody: {role: dps, pos: [9, 9], items: [Fake]}\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError) as e:
        load_comps(tmp_path, ["Zoe"], ["Infinity Edge"], ["fast8"])
    msg = str(e.value)
    for part in ("tier", "profile", "Nobody", "role", "pos", "Fake"):
        assert part in msg


# ---- chấm điểm và đổi bài --------------------------------------------------------------

def test_score_counts_core_units_more() -> None:
    c = comp("a", Jinx=True, Vi=False)
    assert score_comp(c, Counter({"Jinx": 2}), [], 3).score == 6.0
    assert score_comp(c, Counter({"Vi": 2}), [], 3).score == 3.0
    assert score_comp(c, Counter(), ["Jinx"], 3).score == 0.5
    assert score_comp(c, Counter({"Zoe": 1}), [], 2).score == 1.0  # tướng giữ đầu trận
    assert score_comp(c, Counter({"Zoe": 1}), [], 4).score == 0.0


def test_requires_blocks_reroll_comp() -> None:
    c = Comp("r", "R", "S", "reroll_5", {"Ziggs": CompUnit("Ziggs", "carry", True)}, requires={"Ziggs": 2})
    assert score_comp(c, Counter({"Ziggs": 1}), [], 2).score == float("-inf")
    assert score_comp(c, Counter({"Ziggs": 2}), [], 2).score > 0


def test_planner_picks_by_tier_then_switches_and_locks() -> None:
    a, b = comp("a", "S", Jinx=True), comp("b", "B", Vi=True)
    p = CompPlanner([b, a])
    assert p.update((2, 1), Counter(), []) is a  # chưa có gì: bài hạng cao
    assert p.update((2, 2), Counter({"Vi": 1}), []) is a  # hơn chưa đủ khoảng: giữ bài
    assert p.update((3, 1), Counter({"Vi": 3}), []) is b  # 9 > 2 + 3: đổi
    p.reset()
    p.update((2, 1), Counter(), [])
    assert p.update((5, 1), Counter({"Vi": 3}), []) is a  # giai đoạn 5: khóa bài


def test_planner_only_rescores_on_new_round() -> None:
    a, b = comp("a", "S", Jinx=True), comp("b", "B", Vi=True)
    p = CompPlanner([a, b])
    p.update((2, 1), Counter(), [])
    assert p.update((2, 1), Counter({"Vi": 3}), []) is a
    assert p.update((2, 2), Counter({"Vi": 3}), []) is b


# ---- chọn lõi --------------------------------------------------------------------------

def test_pick_augment_prefers_comp_then_generic_then_middle() -> None:
    c = comp("a", Jinx=True)
    assert pick_augment(["Commerce Core", "x", "Jinx Heart"], c, ["Commerce Core"])[0] == 2
    assert pick_augment(["y", "Commerce Core", None], c, ["Gilded Steel", "Commerce Core"])[0] == 1
    idx, why = pick_augment([None, "abc", None], c, ["Commerce Core"])
    assert idx == 1 and "giữa" in why


# ---- mua cặp --------------------------------------------------------------------------

def test_pairs_of_off_comp_units_only_early() -> None:
    champs = {"Zoe": Champion("Zoe", 1), "Jax": Champion("Jax", 2)}
    roster = Roster()
    roster.owned["Zoe"] = 1
    cfg = GameConfig(wanted=["Jax"], fill_board=False)
    shop = ["Zoe", None, None, None, None]
    assert plan_buys(st(round=(2, 3), shop=shop), roster, cfg, champs) == [0]
    assert plan_buys(st(round=(4, 1), shop=shop), roster, cfg, champs) == []


# ---- bộ não ---------------------------------------------------------------------------

class FakeReader:
    def __init__(self, state: GameState, titles: list[str | None] | None = None) -> None:
        self.state, self.titles = state, titles or []

    def read(self, image: np.ndarray, with_shop: bool = True) -> GameState:
        return self.state

    def find_own_name(self, image: np.ndarray) -> str | None:
        return None

    def read_hp(self, image: np.ndarray, own_name: str) -> int | None:
        return None

    def read_augments(self, image: np.ndarray, known: list[str]) -> list[str | None]:
        return self.titles


class NoOrbs:
    def find(self, image: np.ndarray) -> list:
        return []


def brain(state: GameState, comps: list[Comp], titles: list[str | None] | None = None) -> InGameBrain:
    champs = {n: Champion(n, 1) for n in ("Zoe", "Jinx", "Vi")}
    return InGameBrain(
        load_layout((1280, 720)), FakeReader(state, titles), GameConfig(), champs, [],  # type: ignore[arg-type]
        orbs=NoOrbs(), planner=CompPlanner(comps), generic_augments=["Commerce Core"],
    )


def test_brain_uses_comp_units_and_economy_profile() -> None:
    b = brain(st(), [comp("a", "S", "reroll_6", Jinx=True)])
    cfg = b._refresh_active(st())
    assert "Jinx" in cfg.wanted and "Zoe" in cfg.wanted
    assert cfg.economy.profile == "reroll_6"
    assert b.cfg.economy.profile == "fast8"  # cấu hình gốc không đổi
    cfg = b._refresh_active(st(round=(4, 1)))
    assert "Zoe" not in cfg.wanted  # hết giai đoạn giữ tướng đầu trận


def test_brain_buys_comp_unit_from_shop() -> None:
    s = st(shop=["Jinx", None, None, None, None])
    b = brain(s, [comp("a", "S", Jinx=True)])
    assert b(Screen.PLANNING, BLANK, DryRunExecutor(), b.layout) == "buy:Jinx"


def test_brain_picks_augment_of_comp() -> None:
    b = brain(st(), [comp("a", "S", Jinx=True)], ["Commerce Core", "Jinx Heart", "zzz"])
    b._refresh_active(st())
    ex = DryRunExecutor()
    assert b(Screen.AUGMENT, BLANK, ex, b.layout) == "augment:1"
    assert ex.actions[0][2:] == (640, 400)
