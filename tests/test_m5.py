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
        load_layout((1280, 720)), FakeReader(state, titles), GameConfig(look_around=False), champs, [],  # type: ignore[arg-type]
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


# ---- M5 phần B: bệ đồ, ghép đồ, xếp vị trí, đi chợ -------------------------------------------

import cv2

from tftbot.strategy.items import ItemMove, load_recipes, plan_item
from tftbot.vision.item_bench import ItemBenchReader

RECIPES = load_recipes(load_yaml("data/items.yaml"))
_ITEMS = load_yaml("data/items.yaml")
TEMPLATES = {k: v["template"] for k, v in (_ITEMS["components"] | _ITEMS["specials"]).items()}
SKIP = {k: v.get("skip_top", 0) for k, v in _ITEMS["specials"].items()}


@pytest.mark.parametrize("name, expected", [
    ("combat_3", ["magnetic_remover", "tear", "negatron_cloak", "sparring_gloves", "tear", "chain_vest", "sparring_gloves",
                  None, None, None]),
    ("popup_2", ["giants_belt", "magnetic_remover", "tear", None, None, None, None, None, None, None]),
    ("planning_2", ["magnetic_remover", "tear", "negatron_cloak", None, None, None, None, None, None, None]),
])
def test_item_bench_reads_real_screens(name: str, expected: list) -> None:
    image = cv2.imread(f"tests/fixtures/screens/{name}.png")
    reader = ItemBenchReader(load_layout((image.shape[1], image.shape[0])), TEMPLATES, skip_top=SKIP)
    assert reader.read(image) == expected


def carry_comp() -> Comp:
    units = {
        "Jinx": CompUnit("Jinx", "carry", True, (4, 4), ("Infinity Edge", "Last Whisper")),
        "Vi": CompUnit("Vi", "tank", True, (1, 3), ("Bramble Vest",)),
    }
    return Comp("c", "C", "S", "fast8", units, components=("bf_sword", "sparring_gloves"))


def test_recipes_loaded() -> None:
    assert RECIPES["Infinity Edge"] == ("bf_sword", "sparring_gloves")
    assert len(RECIPES) >= 36


def test_plan_item_follows_comp_plan() -> None:
    c = carry_comp()
    bench = ["sparring_gloves", "recurve_bow", "chain_vest", "chain_vest", None]
    # IE chưa đủ mảnh, Last Whisper đủ (cung + găng)
    assert plan_item(bench, c, RECIPES, {"Jinx", "Vi"}, {}) == ItemMove("Jinx", "Last Whisper", 1, 0)
    # Jinx chưa lên bàn: sang Vi (giáp lưới x2)
    assert plan_item(bench, c, RECIPES, {"Vi"}, {}) == ItemMove("Vi", "Bramble Vest", 2, 3)
    assert plan_item(bench, c, RECIPES, {"Vi"}, {"Vi": ["Bramble Vest"]}) is None
    assert plan_item(bench, None, RECIPES, {"Vi"}, {}) is None


def test_brain_places_comp_units_on_their_hex() -> None:
    b = brain(st(bench=[True, True] + [False] * 7, board_units=0, level=3), [carry_comp()])
    b.roster.bench[:2] = ["Zoe", "Vi"]
    ex = DryRunExecutor()
    assert b(Screen.PLANNING, BLANK, ex, b.layout) == "place:1->0,2"  # Vi: hàng 1 cột 3
    assert b.board_names[(0, 2)] == "Vi"


class FakeBench:
    def __init__(self, reads: list[list[str | None]]) -> None:
        self.reads = reads

    def read(self, image: np.ndarray) -> list[str | None]:
        return self.reads.pop(0) if len(self.reads) > 1 else self.reads[0]

    def slots(self) -> list[tuple[int, int]]:
        return [(50, 127 + 68 * i) for i in range(10)]


def test_brain_combines_item_on_carry_in_one_tick() -> None:
    s = st(round=(3, 2), bench=[False] * 9, board_units=5, level=5)
    b = brain(s, [carry_comp()])
    b.board_names[(3, 3)] = "Jinx"
    b.recipes = RECIPES
    b.item_bench = FakeBench([
        ["bf_sword", "tear", "sparring_gloves", None],
        ["tear", None, None, None],  # cả 2 mảnh đã rời bệ
    ])  # type: ignore[assignment]
    b._refresh_active(s)
    ex = DryRunExecutor()
    assert b(Screen.PLANNING, BLANK, ex, b.layout) == "item:2+0->3,3"  # ô sau kéo trước
    assert [a[0] for a in ex.actions] == ["drag", "drag"]
    b(Screen.PLANNING, BLANK, ex, b.layout)
    assert b.given == {"Jinx": ["Infinity Edge"]}


def test_brain_finishes_half_combined_item() -> None:
    s = st(round=(3, 2), bench=[False] * 9, board_units=5, level=5)
    b = brain(s, [carry_comp()])
    b.board_names[(3, 3)] = "Jinx"
    b.recipes = RECIPES
    b.item_bench = FakeBench([
        ["bf_sword", "sparring_gloves"],
        ["bf_sword", None],             # găng đã lên, kiếm kéo trượt
        [None, None],
    ])  # type: ignore[assignment]
    b._refresh_active(s)
    ex = DryRunExecutor()
    b(Screen.PLANNING, BLANK, ex, b.layout)
    assert b(Screen.PLANNING, BLANK, ex, b.layout) == "item:0->3,3"  # kéo nốt kiếm
    b(Screen.PLANNING, BLANK, ex, b.layout)
    assert b.given == {"Jinx": ["Infinity Edge"]}


def test_brain_stops_items_when_drag_fails() -> None:
    s = st(round=(3, 2), bench=[False] * 9, board_units=5, level=5)
    b = brain(s, [carry_comp()])
    b.board_names[(3, 3)] = "Jinx"
    b.recipes = RECIPES
    b.item_bench = FakeBench([["bf_sword", "sparring_gloves"]])  # type: ignore[assignment]
    b._refresh_active(s)
    t = [0.0]
    b.clock = lambda: t[0]
    ex = DryRunExecutor()
    assert b(Screen.PLANNING, BLANK, ex, b.layout) == "item:1+0->3,3"
    assert not b(Screen.PLANNING, BLANK, ex, b.layout).startswith("item")   # hỏng: chờ bệ đồ xếp lại
    assert b._items_blocked_round is None and b._item_retries == 1
    t[0] += 1.5
    assert b(Screen.PLANNING, BLANK, ex, b.layout) == "item:1+0->3,3"       # kiểm tra lại rồi gắn lại
    b(Screen.PLANNING, BLANK, ex, b.layout)
    # hỏng 2 lần vào cùng một ô: sổ ghi sai ô của Jinx, bỏ ô đó (không kéo mãi vào ô trống)
    assert (3, 3) not in b.board_names and b._item_retries == 2


def test_carousel_prefers_components_of_comp() -> None:
    from tftbot.core.brain import ItemInfo

    b = brain(st(), [carry_comp()])
    b._refresh_active(st())
    belt = ItemInfo("giants_belt", "Belt", "", 1)
    gloves = ItemInfo("sparring_gloves", "Gloves", "", 6)
    assert b._carousel_priority(gloves) < b._carousel_priority(belt)


# ---- sao ------------------------------------------------------------------------------------

def test_star_tags_on_real_screens() -> None:
    from tftbot.vision.game_reader import GameReader
    from tftbot.vision.objects import star_of_tag

    assert star_of_tag(cv2.imread("assets/templates/stars/star1.png")) == 1
    assert star_of_tag(cv2.imread("assets/templates/stars/star2.png")) == 2
    reader = GameReader(load_layout((1280, 720)), None, {})  # type: ignore[arg-type]
    bench, board = reader.read_stars(cv2.imread("tests/fixtures/screens/planning_2.png"))
    assert bench == [None, 1, 2, None, None, 1, None, None, None]
    _, board = reader.read_stars(cv2.imread("tests/fixtures/screens/combat_3.png"))
    assert sorted(u.stars for u in board) == [1, 1, 1, 1, 1, 2]


def test_bar_maps_to_hex_below_it() -> None:
    b = brain(st(), [carry_comp()])
    assert b._bar_hex((382, 502)) == (3, 0)
    assert b._bar_hex((632, 402)) == (2, 3)
    assert b._bar_hex((100, 100)) is None


def test_brain_swaps_two_star_onto_board() -> None:
    from tftbot.vision.objects import UnitBar

    s = st(round=(3, 2), level=2, board_units=2, bench=[True] + [False] * 8,
           bench_stars=[2] + [None] * 8,
           board_bars=[UnitBar((382, 502), 1), UnitBar((482, 503), 1)])
    b = brain(s, [carry_comp()])
    b.roster.bench[0] = "Zoe"
    b.board_names[(3, 0)] = "Vi"   # tướng chính của bài: không bị thay bằng tướng ngoài bài
    b._moved, b._moved_round = {"Vi"}, (3, 2)  # bỏ qua bước xếp lại vị trí trong test này
    b.board_names[(3, 1)] = "Annie"
    ex = DryRunExecutor()
    assert b(Screen.PLANNING, BLANK, ex, b.layout) == "swap:0->3,1"
    assert b.board_names[(3, 1)] == "Zoe" and b.roster.bench[0] == "Annie"


# ---- ghép đồ tạm (trận thử 2: bệ đầy 10 món mà không lắp món nào) ---------------------------

def test_fallback_gives_defensive_item_to_tank_and_offense_to_carry() -> None:
    from tftbot.strategy.items import plan_fallback

    c = carry_comp()
    board = {(0, 2): "Vi", (3, 3): "Zoe"}
    bench = ["chain_vest", "negatron_cloak", None]
    hex_, item, _, _ = plan_fallback(bench, c, RECIPES, board, {})  # type: ignore[misc]
    assert hex_ == (0, 2) and item == "Gargoyle Stoneplate"
    bench = ["recurve_bow", "sparring_gloves"]
    hex_, item, _, _ = plan_fallback(bench, c, RECIPES, {(0, 2): "Vi", (3, 3): "?"}, {})  # type: ignore[misc]
    assert hex_ == (3, 3) and item == "Last Whisper"  # không có chủ lực: tướng hàng sau
    assert plan_fallback(["spatula", "bf_sword"], c, RECIPES, board, {}) is None  # không tự ghép ấn


def test_brain_uses_fallback_when_bench_is_full() -> None:
    s = st(round=(3, 2), bench=[False] * 9, board_units=5, level=5)
    b = brain(s, [carry_comp()])  # Jinx (chủ lực) chưa có
    b.board_names[(0, 2)] = "Vi"
    b.recipes = RECIPES
    b.item_bench = FakeBench([["chain_vest", "negatron_cloak", "giants_belt", "recurve_bow", None]])  # type: ignore[assignment]
    b._refresh_active(s)
    assert b(Screen.PLANNING, BLANK, DryRunExecutor(), b.layout) == "item:1+0->0,2"


def test_brain_holds_items_early_when_few() -> None:
    s = st(round=(2, 2), bench=[False] * 9, board_units=3, level=3)
    b = brain(s, [carry_comp()])
    b.board_names[(0, 1)] = "Vi"
    b.recipes = RECIPES
    b.item_bench = FakeBench([["chain_vest", "negatron_cloak", None]])  # type: ignore[assignment]
    b._refresh_active(s)
    assert not b(Screen.PLANNING, BLANK, DryRunExecutor(), b.layout).startswith("item")


# ---- máu bị shop che (trận thử 3) ---------------------------------------------------------

class HpReader(FakeReader):
    def __init__(self, state: GameState, hp: int | None) -> None:
        super().__init__(state)
        self.hp, self.calls = hp, 0

    def read_hp(self, image: np.ndarray, own_name: str) -> int | None:
        self.calls += 1
        return self.hp


def test_shop_stays_closed_briefly_to_read_hp() -> None:
    s = st(round=(3, 2), shop_open=False, board_units=5, level=5, gold=0)
    b = brain(s, [])
    b.own_name = "me"
    b.reader = HpReader(s, None)  # type: ignore[assignment]
    t = [100.0]
    b.clock = lambda: t[0]
    ex = DryRunExecutor()
    assert b(Screen.PLANNING, BLANK, ex, b.layout) != "open_shop"  # chờ đọc máu
    t[0] += 6
    assert b(Screen.PLANNING, BLANK, ex, b.layout) == "open_shop"  # quá 5 giây: thôi chờ


def test_blind_hp_from_stage_three_counts_as_low() -> None:
    b = brain(st(), [])
    assert b._hp_for_rules(st(round=(2, 5))) is None
    assert b._hp_for_rules(st(round=(3, 2))) is None
    assert b._hp_for_rules(st(round=(3, 4))) == b.cfg.economy.low_hp  # trận thử 7: mù máu từ 3-3
    b.hp, b._hp_round = 80, (4, 1)
    assert b._hp_for_rules(st(round=(4, 2))) == 80
    # mù 4 vòng ở giai đoạn 4: tính theo hướng xấu, mỗi vòng coi như mất 12 máu (80 - 48 = 32)
    assert b._hp_for_rules(st(round=(4, 5))) == 32
    b.hp, b._hp_round = 45, (3, 5)
    assert b._hp_for_rules(st(round=(4, 2))) == 1  # trận thử 12: mù từ 3-5, tới 4-2 phải coi như sắp bị loại


def test_unconfirmed_hp_is_reread_quickly_and_keeps_shop_closed() -> None:
    s = st(round=(3, 6), shop_open=False, board_units=5, level=5, gold=0)
    b = brain(s, [])
    b.own_name = "me"
    reader = HpReader(s, 40)
    b.reader = reader  # type: ignore[assignment]
    b.hp, b._hp_raw, b._hp_raw_n = 62, 62, 2
    t = [100.0]
    b.clock = lambda: t[0]
    ex = DryRunExecutor()
    assert b(Screen.PLANNING, BLANK, ex, b.layout) != "open_shop"  # lần đọc 1: 40, chưa xác nhận
    assert b.hp == 62 and b._hp_pending()
    t[0] += 1.1
    assert b(Screen.PLANNING, BLANK, ex, b.layout) == "open_shop"  # lần đọc 2 ngay sau 1 giây: nhận 40, mở shop
    assert b.hp == 40 and reader.calls == 2


def test_team_full_toast_stops_placing_and_keeps_name() -> None:
    class ToastReader(FakeReader):
        def read_toast(self, image: np.ndarray) -> str:
            return "You can't exceed the maximum team size. To increase your team size, buy XP!"

    s = st(round=(4, 5), level=7, board_units=5, bench=[True] + [False] * 8, gold=0)
    b = brain(s, [])
    b.reader = ToastReader(s)  # type: ignore[assignment]
    b.own_name, b._hp_ok_at = "me", 1e12
    b.roster.bench[0] = "Zoe"
    b.board_names[(0, 3)] = "Zoe"
    b._pending_place = ((0, 3), 5, 0, "Zoe")
    ex = DryRunExecutor()
    act = b(Screen.PLANNING, BLANK, ex, b.layout)
    assert not act.startswith("place")
    assert (0, 3) not in b.board_names and b.roster.bench[0] == "Zoe"
    assert b._board_full_round == (4, 5)


# ---- trận thử đợt 1: lõi lạ, bán tướng 2 sao, món '?' nằm phí, kéo tướng lên bàn liên tục --------

def test_seen_augments_are_known() -> None:
    generic = load_yaml("data/augments.yaml")["generic"]
    for name in ("Heroic Grab Bag", "Latent Forge", "Healing Orbs II", "Zz'Rot Portal", "U.R.F"):
        assert name in generic
    idx, _ = pick_augment(["Battle of the Bands", "Latent Forge", "Espresso"], None, generic)
    assert idx == 1


def test_do_not_sell_two_star_units() -> None:
    from tftbot.strategy.shop import pick_sell

    roster = Roster()
    roster.bench = ["?", "Zoe"] + [None] * 7
    cfg = GameConfig()
    champs = {"Zoe": Champion("Zoe", 1)}
    assert pick_sell(roster, cfg, champs) == 1
    assert pick_sell(roster, cfg, champs, [1, 2] + [None] * 7) == 0


def test_unknown_items_go_to_carry_from_stage_three() -> None:
    s = st(round=(3, 3), bench=[False] * 9, board_units=5, level=5)
    b = brain(s, [carry_comp()])
    b.board_names.update({(0, 2): "Vi", (3, 3): "Jinx"})
    b.recipes = RECIPES
    b.item_bench = FakeBench([["?", "?", "?", "?", None], ["?", "?", "?", None, None]])  # type: ignore[assignment]
    b._refresh_active(s)
    ex = DryRunExecutor()
    assert b(Screen.PLANNING, BLANK, ex, b.layout) == "item:0->3,3"
    b(Screen.PLANNING, BLANK, ex, b.layout)
    assert b.given["Jinx"] == ["?"]


def test_no_placing_when_bot_already_filled_board() -> None:
    s = st(round=(4, 1), bench=[True] + [False] * 8, board_units=3, level=4)  # thanh máu bị che: đếm thiếu
    b = brain(s, [])
    b.board_names.update({(1, 3): "a", (1, 2): "b", (1, 4): "c", (1, 1): "d"})
    assert not b(Screen.PLANNING, BLANK, DryRunExecutor(), b.layout).startswith("place")


def test_comp_unit_moves_to_its_position() -> None:
    s = st(round=(3, 2), bench=[False] * 9, board_units=2, level=2)
    b = brain(s, [carry_comp()])
    b.board_names.update({(1, 3): "Jinx", (3, 3): "Zoe"})
    b._refresh_active(s)
    ex = DryRunExecutor()
    assert b(Screen.PLANNING, BLANK, ex, b.layout) == "move:1,3->3,3"  # Jinx về hàng 4 cột 4, đổi chỗ với Zoe
    assert b.board_names == {(1, 3): "Zoe", (3, 3): "Jinx"}
    assert not b(Screen.PLANNING, BLANK, ex, b.layout).startswith("move")


def test_orbs_picked_nearest_to_last() -> None:
    from tftbot.vision.objects import Found, Rect

    class Orbs:
        def find(self, image: np.ndarray) -> list:
            return [Found("o", 0.9, Rect(900, 300, 20, 20)), Found("o", 0.9, Rect(420, 300, 20, 20))]

    b = brain(st(round=(2, 1), board_units=5, level=3, gold=0), [])
    b.orbs = Orbs()  # type: ignore[assignment]
    b._last_orb_pt = (400, 300)
    ex = DryRunExecutor()
    assert b(Screen.PLANNING, BLANK, ex, b.layout) == "pickup_orb"
    assert ex.actions[0][2:] == (430, 310)


def test_merged_units_free_board_slots() -> None:
    s = st(round=(3, 2), bench=[True] + [False] * 8, board_units=2, level=3)
    b = brain(s, [])
    b.roster.owned["Zoe"] = 3  # 2 bản trên bàn + 1 bản mua thêm: game gộp thành 1 tướng 2 sao
    b.roster.bench[0] = "Vi"
    b.board_names.update({(0, 3): "Zoe", (0, 2): "Zoe", (0, 4): "Jinx"})
    b._blocked_hexes.update({(0, 3), (0, 2), (0, 4)})
    assert b(Screen.PLANNING, BLANK, DryRunExecutor(), b.layout).startswith("place")


def test_augment_rerolls_bad_card_once_then_picks() -> None:
    from tftbot.strategy.comps import augment_decision

    generic = ["Heroic Grab Bag", "Latent Forge"] + [f"g{i}" for i in range(22)] + ["U.R.F"]
    c = comp("a", Jinx=True)
    assert augment_decision(["U.R.F", "Jinx Heart", "x"], c, generic, set())[:2] == ("pick", 1)
    kind, idx, _ = augment_decision(["Heroic Grab Bag", "U.R.F", "zzz"], c, generic, set())
    assert (kind, idx) == ("reroll", 2)
    assert augment_decision(["Heroic Grab Bag", "U.R.F", "g0"], c, generic, {2})[:2] == ("reroll", 1)
    assert augment_decision(["Heroic Grab Bag", "U.R.F", "g0"], c, generic, {1, 2})[:2] == ("pick", 0)


def test_brain_taps_reroll_button() -> None:
    b = brain(st(), [comp("a", "S", Jinx=True)], ["Commerce Core", "Wat", "Commerce Core"])
    b._refresh_active(st())
    ex = DryRunExecutor()
    assert b(Screen.AUGMENT, BLANK, ex, b.layout) == "augment_reroll:1"
    assert ex.actions[0][2:] == (640, 612)


def test_sell_temporary_holder_when_carry_arrives() -> None:
    s = st(round=(4, 1), bench=[False] * 9, board_units=3, level=5, gold=0)
    b = brain(s, [carry_comp()])
    b.board_names.update({(3, 3): "Jinx", (0, 3): "Zoe", (0, 2): "Vi"})
    b.given = {"Zoe": ["Gargoyle Stoneplate", "Sunfire Cape"], "Vi": ["Bramble Vest"]}
    b._refresh_active(s)
    ex = DryRunExecutor()
    assert b(Screen.PLANNING, BLANK, ex, b.layout) == "reclaim:0,3"   # Zoe ngoài bài: bán để lấy đồ về
    assert ex.actions[0][4:] == (1222, 641)  # thả vào thùng rác
    assert "Zoe" not in b.given and (0, 3) not in b.board_names
    assert not b(Screen.PLANNING, BLANK, ex, b.layout).startswith("reclaim")  # mỗi vòng một lần


def test_magnetic_remover_used_instead_of_selling() -> None:
    s = st(round=(4, 1), bench=[False] * 9, board_units=3, level=5, gold=0)
    b = brain(s, [carry_comp()])
    b.board_names.update({(3, 3): "Jinx", (0, 3): "Zoe"})
    b.given = {"Zoe": ["Sunfire Cape"]}
    b.item_bench = FakeBench([["magnetic_remover", "tear", None]])  # type: ignore[assignment]
    b._refresh_active(s)
    ex = DryRunExecutor()
    assert b(Screen.PLANNING, BLANK, ex, b.layout) == "remove:0,3"
    assert (0, 3) in b.board_names  # tướng vẫn ở lại sân


def test_unknown_step_never_moves_remover() -> None:
    s = st(round=(3, 3), bench=[False] * 9, board_units=5, level=5)
    b = brain(s, [carry_comp()])
    b.board_names.update({(0, 2): "Vi", (3, 3): "Jinx"})
    b.recipes = RECIPES
    b.item_bench = FakeBench([["magnetic_remover", None]])  # type: ignore[assignment]
    b._refresh_active(s)
    assert not b(Screen.PLANNING, BLANK, DryRunExecutor(), b.layout).startswith("item")


def test_unknown_item_tries_other_unit_after_failed_drag() -> None:
    s = st(round=(4, 3), bench=[False] * 9, board_units=5, level=5)
    b = brain(s, [carry_comp()])
    b.board_names.update({(0, 3): "?", (0, 2): "Vi"})
    b.recipes = RECIPES
    b.item_bench = FakeBench([[None, "?", None]])  # type: ignore[assignment]
    b._refresh_active(s)
    ex = DryRunExecutor()
    first = b(Screen.PLANNING, BLANK, ex, b.layout)
    assert first.startswith("item:1->")
    b(Screen.PLANNING, BLANK, ex, b.layout)          # món không rời bệ: đánh dấu tướng đó đủ đồ
    second = b(Screen.PLANNING, BLANK, ex, b.layout)
    assert second.startswith("item:1->") and second != first


def test_reroll_comp_rolls_down_when_hunting_three_star() -> None:
    from tftbot.strategy.economy import decide_spend_why

    eco = EconomyConfig(profile="reroll_5")
    s = st(round=(3, 2), level=5, gold=48, shop_open=True)
    assert decide_spend_why(s, eco) is None                      # slow roll: giữ 50
    kind, why = decide_spend_why(s, eco, hunting="4 bản Ziggs")  # type: ignore[misc]
    assert kind == "roll" and "Ziggs" in why
    assert decide_spend_why(st(round=(3, 2), level=5, gold=21), eco, hunting="x") is None


def test_brain_hunting_detects_copies() -> None:
    c = Comp("z", "Z", "A", "reroll_5", {"Ziggs": CompUnit("Ziggs", "carry", True)}, requires={"Ziggs": 2})
    b = brain(st(), [c])
    b.roster.owned["Ziggs"] = 4
    b._refresh_active(st(round=(3, 1)))
    assert b._reroll_hunting(st(round=(3, 1))) == "4 bản Ziggs"
    b.roster.owned["Ziggs"] = 9
    assert b._reroll_hunting(st(round=(3, 1))) is None


def test_gold_augments_are_kept() -> None:
    from tftbot.strategy.comps import augment_decision

    generic = ["Heroic Grab Bag"] + [f"g{i}" for i in range(12)]
    kind, idx, _ = augment_decision(["g11", "Gain 28 Gold", "zzz"], None, generic, set())
    assert (kind, idx) == ("pick", 1) or idx != 1  # không quay bỏ lõi cho vàng
    assert augment_decision(["g11", "Gain 28 Gold", "zzz"], None, generic, {0, 2})[:2] == ("pick", 1)


# ---- bản sửa trên máy thật (trận 6–8) ------------------------------------------------------

def test_transition_keeps_bench_names_and_drags_nothing() -> None:
    s = st(round=(3, 6), bench=[False] * 9, board_units=0, level=5)
    b = brain(s, [])
    b.roster.bench[:3] = ["Zoe", "Vi", "Jinx"]
    b.board_names[(0, 3)] = "Annie"
    ex = DryRunExecutor()
    b(Screen.PLANNING, BLANK, ex, b.layout)
    assert b.roster.bench[:3] == ["Zoe", "Vi", "Jinx"]
    assert not any(a[0] == "drag" for a in ex.actions)


def test_sync_ignores_frame_losing_many_names() -> None:
    s = st(round=(3, 2), bench=[False, False, True] + [False] * 6, board_units=4, level=4)
    b = brain(s, [])
    b.roster.bench[:3] = ["Zoe", "Vi", "Jinx"]
    b(Screen.COMBAT, BLANK, DryRunExecutor(), b.layout)
    assert b.roster.bench[:3] == ["Zoe", "Vi", "Jinx"]


def test_half_item_dropped_after_two_failures() -> None:
    s = st(round=(3, 2), bench=[False] * 9, board_units=5, level=5)
    b = brain(s, [carry_comp()])
    b.board_names[(3, 3)] = "Jinx"
    b.recipes = RECIPES
    b.item_bench = FakeBench([["bf_sword", None]])  # type: ignore[assignment]
    b._refresh_active(s)
    b._item_half = ("Jinx", "Infinity Edge", (3, 3), "bf_sword")
    t = [0.0]
    b.clock = lambda: t[0]
    ex = DryRunExecutor()
    for _ in range(2):
        t[0] += 1.5
        assert b(Screen.PLANNING, BLANK, ex, b.layout) == "item:0->3,3"
        b(Screen.PLANNING, BLANK, ex, b.layout)  # mảnh không rời bệ
    assert b._item_half is None


def test_orb_skipped_after_many_taps() -> None:
    from tftbot.vision.objects import Found, Rect

    class Orbs:
        def find(self, image: np.ndarray) -> list:
            return [Found("o", 0.9, Rect(600, 300, 20, 20))]

    b = brain(st(round=(2, 1), board_units=5, level=3, gold=0, shop_open=False), [])
    b.orbs = Orbs()  # type: ignore[assignment]
    t = [0.0]
    b.clock = lambda: t[0]
    acts = []
    for _ in range(12):
        t[0] += 5
        acts.append(b(Screen.COMBAT, BLANK, DryRunExecutor(), b.layout))
    assert acts.count("pickup_orb") == 4
    assert max(b._orb_taps.values()) == 4


def test_orb_tap_limit_survives_unread_round_and_next_round() -> None:
    """Trận thử 13: số vòng đọc chập chờn làm bộ đếm bị xóa, bot bấm mãi một quả cầu không tới được.
    (Đo lúc giao tranh ở sân nhà: lúc chuẩn bị còn giới hạn ORB_HOLD_S giây giữ shop đóng mỗi vòng.)"""
    from tftbot.vision.objects import Found, Rect

    class Orbs:
        def find(self, image: np.ndarray) -> list:
            return [Found("o", 0.9, Rect(600, 300, 20, 20))]

    b = brain(st(round=(2, 1), board_units=5, level=3, gold=0), [])
    b.orbs = Orbs()  # type: ignore[assignment]
    t = [0.0]
    b.clock = lambda: t[0]
    acts = []
    for i in range(12):
        t[0] += 5
        rnd = None if i % 2 else (2, 1)  # vòng đọc được, không đọc được, xen kẽ
        b.reader.state = st(round=rnd, board_units=5, level=3, gold=0, shop_open=False)  # type: ignore[attr-defined]
        acts.append(b(Screen.COMBAT, BLANK, DryRunExecutor(), b.layout))
    assert acts.count("pickup_orb") == 4
    # sang vòng mới quả cầu vẫn nằm đó: bỏ hẳn, không bấm lại
    b.reader.state = st(round=(2, 2), board_units=5, level=3, gold=0, shop_open=False)  # type: ignore[attr-defined]
    for _ in range(4):
        t[0] += 5
        assert b(Screen.COMBAT, BLANK, DryRunExecutor(), b.layout) != "pickup_orb"
    b.reset()
    assert not b._orb_dead and not b._orb_taps


def test_roll_due_goes_before_orbs() -> None:
    """Đang trong cửa sổ roll (4-2, cấp 8, 40 vàng) thì roll trước, quả cầu để sau: bấm cầu làm đóng shop."""
    from tftbot.vision.objects import Found, Rect

    class Orbs:
        def find(self, image: np.ndarray) -> list:
            return [Found("o", 0.9, Rect(600, 300, 20, 20))]

    s = st(round=(4, 2), level=8, gold=40, board_units=8)
    b = brain(s, [])
    b.orbs = Orbs()  # type: ignore[assignment]
    t = [100.0]
    b.clock = lambda: t[0]
    assert b._must_roll(s)
    assert b(Screen.PLANNING, BLANK, DryRunExecutor(), b.layout) != "pickup_orb"
    # hết vàng để roll thì quay lại nhặt cầu
    s2 = st(round=(4, 2), level=8, gold=4, board_units=8)
    b.reader.state = s2  # type: ignore[attr-defined]
    assert not b._must_roll(s2)
    t[0] += 5
    assert b(Screen.PLANNING, BLANK, DryRunExecutor(), b.layout) == "pickup_orb"


def test_own_name_saved_and_loaded(tmp_path) -> None:  # type: ignore[no-untyped-def]
    b = brain(st(), [])
    b.name_file = tmp_path / "own_name.txt"
    b.own_name = "Bonsai"
    b._save_name()
    b2 = brain(st(), [])
    b2.name_file = b.name_file
    b2.load_name()
    assert b2.own_name == "Bonsai"


def test_hp_read_on_carousel() -> None:
    b = brain(st(), [])
    b.own_name = "me"
    b.reader = HpReader(st(), 46)  # type: ignore[assignment]
    b.cfg = b.cfg.model_copy(update={"carousel": False})
    b(Screen.CAROUSEL, BLANK, DryRunExecutor(), b.layout)
    assert b.reader.calls == 1  # type: ignore[attr-defined]


# ---- nguyên tắc từ hướng dẫn của người chơi giỏi (docs/cach_choi.md) -------------------------

def test_all_in_at_very_low_hp() -> None:
    from tftbot.strategy.economy import decide_spend_why

    kind, why = decide_spend_why(st(round=(4, 3), level=7, gold=12, hp=14), EconomyConfig())  # type: ignore[misc]
    assert kind == "roll" and "hết vàng" in why
    assert decide_spend_why(st(round=(4, 3), level=8, gold=11, hp=25), EconomyConfig()) is None  # giữ 10


def test_roll_one_round_early_when_low_hp() -> None:
    from tftbot.strategy.economy import roll_floor

    eco = EconomyConfig()
    assert roll_floor((4, 1), eco, hp=80) is None
    assert roll_floor((4, 1), eco, hp=45) == 20


def test_carry_without_pos_goes_to_back_corner() -> None:
    b = brain(st(), [])
    free = [(r, c) for r in range(4) for c in range(7)]
    assert b._near(None, "carry", free) == (3, 6)
    assert b._near(None, "tank", free)[0] == 0


def test_not_only_economy_augments() -> None:
    generic = ["Heroic Grab Bag"] + [f"g{i}" for i in range(12)]
    assert pick_augment(["g11", "Gain 28 Gold", "g10"], None, generic)[0] == 1
    assert pick_augment(["g11", "Gain 28 Gold", "g10"], None, generic, econ_taken=2)[0] == 2


# ---- trận thử 9: ghép đồ hỏng mãi, sổ bàn cờ giữ ô cũ ------------------------------------------

def test_item_blocked_even_when_round_unreadable_and_bad_hex_dropped() -> None:
    s = st(round=(3, 2), bench=[False] * 9, board_units=5, level=5)
    b = brain(s, [carry_comp()])
    b.board_names[(3, 3)] = "Jinx"
    b.recipes = RECIPES
    b.item_bench = FakeBench([["bf_sword", "sparring_gloves"]])  # type: ignore[assignment]
    b._refresh_active(s)
    t = [0.0]
    b.clock = lambda: t[0]
    ex = DryRunExecutor()
    b._items_blocked_round = None
    b._item_retries, b._item_retry_round = 2, (3, 2)   # đã gắn lại đủ số lần trong vòng 3-2
    assert b(Screen.PLANNING, BLANK, ex, b.layout) == "item:1+0->3,3"
    b(Screen.PLANNING, BLANK, ex, b.layout)  # mảnh không rời bệ: chặn vòng 3-2
    assert b._items_blocked_round == (3, 2)
    b.reader.state = st(round=None, bench=[False] * 9, board_units=5, level=5)  # type: ignore[attr-defined]
    t[0] += 2
    assert not b(Screen.PLANNING, BLANK, ex, b.layout).startswith("item")  # vòng đọc ra '?': vẫn chặn
    b.reader.state = st(round=(3, 3), bench=[False] * 9, board_units=5, level=5)  # type: ignore[attr-defined]
    assert b(Screen.PLANNING, BLANK, ex, b.layout) == "item:1+0->3,3"
    b(Screen.PLANNING, BLANK, ex, b.layout)  # hỏng lần 2 vào cùng ô
    assert (3, 3) not in b.board_names


def test_place_failure_needs_bench_slot_still_occupied() -> None:
    # bài kiểm tra đọc màn hình (trận 11): thanh máu trên bàn đếm thiếu, lần đặt ăn bị coi là hỏng
    b = brain(st(), [])
    b.board_names[(0, 3)] = "Zoe"
    b._pending_place = ((0, 3), 5, 2, "Zoe")
    b._check_pending_place(st(board_units=5, bench=[False] * 9))  # bàn không tăng nhưng ô chờ đã trống: ăn
    assert b.board_names[(0, 3)] == "Zoe"
    b.roster.bench[2] = "?"
    b._pending_place = ((0, 3), 5, 2, "Zoe")
    b._check_pending_place(st(board_units=5, bench=[False, False, True] + [False] * 6))  # tướng vẫn ở ô chờ: hỏng
    assert (0, 3) not in b.board_names and (0, 3) in b._blocked_hexes
    assert b.roster.bench[2] == "Zoe"  # giữ tên, không thành '?'



def test_planner_locks_comp_on_lose_streak() -> None:
    from collections import Counter

    a, b_ = comp("a", "S", Jinx=True), comp("b", "B", Vi=True)
    p = CompPlanner([a, b_])
    p.update((3, 1), Counter(), [])
    assert p.current is a
    many_vi = Counter({"Vi": 3})
    p.update((3, 2), many_vi, [], streak=-3)
    assert p.current is a  # thua chuỗi 3: chốt bài
    p.update((3, 3), many_vi, [], streak=0)
    assert p.current is b_


def test_main_tank_on_same_side_as_main_carry() -> None:
    # dpei, "TFT Positioning Explained": không biết đối thủ thì tank chính đứng cùng phía chủ lực
    champs = load_champions("data/champions.yaml")
    completed = (load_yaml("data/items.yaml").get("completed") or {}).keys()
    for c in load_comps("data/comps", champs, completed, EconomyConfig().profiles):
        carry = c.units[c.carries[0]]
        tank = next((u for u in c.units.values() if u.role == "tank" and u.core), None)
        if tank is None or carry.pos is None or tank.pos is None or carry.pos[0] == 1 or carry.pos[1] == 4:
            continue  # chủ lực cận chiến hoặc đứng giữa: không có phía
        assert (carry.pos[1] - 4) * (tank.pos[1] - 4) >= 0, c.key  # tank giữa hàng hoặc cùng cánh


def test_load_name_from_config_or_old_instance_folder(tmp_path) -> None:  # type: ignore[no-untyped-def]
    b = brain(st(), [])
    b.name_file = tmp_path / "own_name.txt"
    (tmp_path / "instance0").mkdir()
    (tmp_path / "instance0" / "own_name.txt").write_text("Cu\n", encoding="utf-8")
    b.load_name()
    assert b.own_name == "Cu"
    assert b.name_file.read_text(encoding="utf-8") == "Cu"  # chép sang chỗ mới
    b.cfg = b.cfg.model_copy(update={"player_name": "Moi"})
    b.load_name()
    assert b.own_name == "Moi"


def test_free_roll_with_changed_shop_is_not_a_failure() -> None:
    # trận thử 11: lượt roll miễn phí, vàng không giảm nhưng shop đổi: không được ngừng roll
    b = brain(st(), [])
    b._pending_spend = ("roll", 59, ["Varus", "Camille", "Swain", "Sett", "Alistar"])
    b._check_pending_spend(st(round=(4, 5), gold=59, shop=["Kennen", "Ziggs", "Kai'Sa", "Rell", "Syndra"]))
    assert "roll" not in b._spend_blocked
    b._pending_spend = ("roll", 59, ["Kennen", "Ziggs", "Kai'Sa", "Rell", "Syndra"])
    b._check_pending_spend(st(round=(4, 5), gold=59, shop=["Kennen", "Ziggs", "Kai'Sa", "Rell", "Syndra"]))
    assert b._spend_blocked.get("roll") == (4, 5)


def test_name_learned_only_when_shop_closed() -> None:
    class NameReader(FakeReader):
        calls = 0

        def find_own_name(self, image: np.ndarray) -> str | None:
            NameReader.calls += 1
            return "Me"

    s = st(round=(2, 2), shop_open=True, enemies=0)
    b = brain(s, [])
    b.reader = NameReader(s)  # type: ignore[assignment]
    b._update_hp(s, BLANK, 100.0)
    assert NameReader.calls == 0 and b.own_name is None
    s2 = st(round=(2, 2), shop_open=False, enemies=0)
    b._update_hp(s2, BLANK, 200.0)
    assert b.own_name == "Me"


# ---- thao tác cơ bản: tướng đúng bài thay tướng lấp trên bàn, rồi bán tướng lấp -----------------

def _full_board_with_filler(bench_star: int = 1):
    from tftbot.vision.objects import UnitBar

    s = st(round=(3, 2), level=2, board_units=2, gold=0, bench=[True] + [False] * 8,
           bench_stars=[bench_star] + [None] * 8,
           board_bars=[UnitBar((382, 502), 1), UnitBar((482, 503), 1)])
    b = brain(s, [carry_comp()])
    b.roster.bench[0] = "Jinx"
    b.roster.owned.update({"Jinx": 1, "Vi": 1, "Zoe": 1})
    b.board_names[(3, 0)] = "Vi"
    b.board_names[(3, 1)] = "Zoe"  # tướng lấp ngoài bài
    b._moved, b._moved_round = {"Vi", "Jinx"}, (3, 2)
    return s, b


def test_comp_unit_replaces_one_star_filler_then_filler_is_sold() -> None:
    s, b = _full_board_with_filler()
    ex = DryRunExecutor()
    assert b(Screen.PLANNING, BLANK, ex, b.layout) == "swap:0->3,1"
    assert b.board_names[(3, 1)] == "Jinx" and b.roster.bench[0] == "Zoe"
    assert b(Screen.PLANNING, BLANK, ex, b.layout) == "sell:0"  # tướng lấp vừa bị thay: bán luôn
    assert b.roster.bench[0] is None and b.roster.owned["Zoe"] == 0


def test_comp_unit_does_not_replace_comp_unit_or_item_holder() -> None:
    s, b = _full_board_with_filler()
    b.board_names[(3, 1)] = "Vi"  # cả hai ô đều là tướng của bài
    b.roster.owned["Vi"] = 2
    assert not b(Screen.PLANNING, BLANK, DryRunExecutor(), b.layout).startswith("swap")
    s, b = _full_board_with_filler()
    b.given["Zoe"] = ["Bramble Vest"]  # tướng lấp cầm đồ tạm vẫn phải nhường chỗ cho chủ lực Jinx
    assert b(Screen.PLANNING, BLANK, DryRunExecutor(), b.layout).startswith("swap")


def test_failed_two_star_swap_is_not_sold() -> None:
    from tftbot.vision.objects import UnitBar

    s, b = _full_board_with_filler(bench_star=2)
    s.board_bars[0] = UnitBar((382, 502), 2)  # Vi đã 2 sao: không phải ô để thay
    ex = DryRunExecutor()
    assert b(Screen.PLANNING, BLANK, ex, b.layout) == "swap:0->3,1"
    # nhịp sau ô chờ vẫn hiện 2 sao: cú đổi chỗ trượt -> không bán, trả sổ như cũ
    assert not b(Screen.PLANNING, BLANK, ex, b.layout).startswith("sell")
    assert b.roster.bench[0] == "Jinx" and b.board_names[(3, 1)] == "Zoe"


# ---- người chơi chọn đội hình trước trận ----------------------------------------------------

def test_pinned_comp_is_followed_and_never_switched() -> None:
    from collections import Counter

    from tftbot.strategy.comps import find_comp
    from tftbot.utils.config_loader import ConfigError

    a, b_ = comp("ahri_alune", "S", Jinx=True), comp("vayne_graves", "B", Vi=True)
    p = CompPlanner([a, b_])
    assert p.pin("Vayne Graves") is b_ and p.pin("vayne") is b_
    p.update((2, 1), Counter({"Jinx": 3}), ["Jinx"])
    assert p.current is b_  # có nhiều tướng bài khác vẫn theo bài đã chọn
    p.update((4, 1), Counter({"Jinx": 9}), [])
    assert p.current is b_
    p.reset()
    p.update((1, 2), Counter(), [])
    assert p.current is b_  # sang trận mới vẫn giữ lựa chọn
    assert p.pin("auto") is None and p.pinned is None
    with pytest.raises(ConfigError):
        find_comp([a, b_], "khong_co")


def test_comp_own_plan_overrides_profile() -> None:
    from tftbot.strategy.comps import _comp_from_dict
    from tftbot.strategy.economy import target_level

    data = {
        "name": "X", "tier": "A", "profile": "fast8", "updated": "2026-12-08", "source": "trang meta",
        "units": {"Jinx": {"role": "carry", "core": True}},
        "plan": {"level_plan": {"2-1": 4, "3-1": 6, "3-5": 7}, "roll_down": {"3-5": 30}},
    }
    c = _comp_from_dict("x", data, [], [], [])
    assert c.plan is not None and c.updated == "2026-12-08"
    b = brain(st(), [c])
    cfg = b._refresh_active(st(round=(3, 5)))
    assert cfg.economy.plan.roll_down == {"3-5": 30}
    assert target_level((3, 1), cfg.economy) == 6
    assert b.cfg.economy.profile == "fast8"  # cấu hình gốc không đổi


def test_cli_lists_comps(capsys) -> None:  # type: ignore[no-untyped-def]
    from tftbot.__main__ import main

    assert main(["comps"]) == 0
    out = capsys.readouterr().out
    assert "ahri_alune" in out and "cập nhật 2026-12-09" in out


def test_unknown_item_rejected_by_two_units_is_not_tried_again() -> None:
    """Trận thử 17: một món '?' bị kéo thử 16 lần lên các tướng, lần nào cũng nằm lại trên bệ."""
    s = st(round=(4, 2), bench=[False] * 9, board_units=3, level=5, gold=0)
    b = brain(s, [carry_comp()])
    b.board_names.update({(3, 3): "Jinx", (0, 1): "Vi", (0, 2): "Zoe"})
    b.recipes = RECIPES
    b.item_bench = FakeBench([["?", None]])  # type: ignore[assignment]
    b._refresh_active(s)
    ex = DryRunExecutor()
    acts = [b(Screen.PLANNING, BLANK, ex, b.layout) for _ in range(8)]
    tries = [a for a in acts if a.startswith("item:")]
    assert len(tries) == 2, acts          # 2 tướng từ chối: thôi, không thử tướng thứ 3, 4...
