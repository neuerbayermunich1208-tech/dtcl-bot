"""Test M3: tách số liệu OCR, sửa tên tướng, luật mua bán, bộ não trong trận, tìm quả cầu/tướng
đi chợ trên ảnh thật, và đọc chỉ số trên ảnh thật (cần cài rapidocr, thiếu thì bỏ qua)."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

from tftbot.core.brain import InGameBrain, load_items
from tftbot.core.executor import DryRunExecutor
from tftbot.strategy.shop import UNKNOWN, Roster, pick_sell, plan_buys
from tftbot.utils.config_loader import EconomyConfig, GameConfig as _GameConfig


def GameConfig(**kw: object) -> _GameConfig:  # noqa: N802 - M3 test luật mua khi chưa có kinh tế (M4)
    kw.setdefault("economy", EconomyConfig(enabled=False))
    return _GameConfig(**kw)  # type: ignore[arg-type]

from tftbot.vision.game_reader import Champion, GameReader, GameState, load_champions
from tftbot.vision.layout import Rect, load_layout
from tftbot.vision.objects import CarouselScanner, Found, OrbFinder, non_max_suppression
from tftbot.vision.ocr import OcrText, match_name, parse_int, parse_round, parse_xp
from tftbot.vision.screen_detector import Screen

FIX = Path(__file__).parent / "fixtures" / "screens"
CHAMPS = {n: Champion(n, c) for n, c in [("Taric", 1), ("Zoe", 1), ("Neeko", 1), ("Jax", 2), ("Ekko", 3),
                                          ("Syndra", 3), ("Annie", 2), ("Kai'Sa", 3), ("Dr. Mundo", 5)]}


def img(name: str) -> np.ndarray:
    out = cv2.imread(str(FIX / f"{name}.png"))
    assert out is not None
    return out


# ---- tách số liệu ----------------------------------------------------------------------

def test_parse_int_fixes_common_ocr_mistakes() -> None:
    assert parse_int(["35"]) == 35
    assert parse_int(["S"], 1, 11) == 5
    assert parse_int(["• 4"], 1, 11) == 4
    assert parse_int(["abc"]) is None
    assert parse_int(["120"], 0, 100) is None


def test_parse_round_and_xp() -> None:
    assert parse_round(["3-1"]) == (3, 1)
    assert parse_round(["♟2–5"]) == (2, 5)
    assert parse_round(["30"]) is None
    assert parse_xp(["2/20"]) == (2, 20)
    assert parse_xp(["34 / 36"]) == (34, 36)
    assert parse_xp(["40/36"]) is None


def test_match_name_corrects_typos() -> None:
    names = list(CHAMPS)
    assert match_name("Syndra", names) == "Syndra"
    assert match_name("Synora", names) == "Syndra"
    assert match_name("KaiSa", names) == "Kai'Sa"
    assert match_name("Dr Mundo", names) == "Dr. Mundo"
    assert match_name("Reroll", names) is None
    assert match_name("x", names) is None


def test_load_champions_from_data_file() -> None:
    champs = load_champions()
    assert champs["Taric"].cost == 1
    assert champs["Syndra"].cost == 3
    assert len(champs) > 50


def test_load_items() -> None:
    items = load_items("data/items.yaml")
    assert {i.key for i in items} >= {"bf_sword", "spatula"}


# ---- luật mua bán ------------------------------------------------------------------------

def state(**kw: object) -> GameState:
    base = dict(gold=10, level=3, round=(2, 1), shop=[None] * 5, shop_open=True, bench=[False] * 9, board_units=3)
    base.update(kw)
    return GameState(**base)  # type: ignore[arg-type]


def test_buys_wanted_then_pairs_then_fillers() -> None:
    cfg = GameConfig(wanted=["Syndra"], fill_max_cost=2)
    roster = Roster()
    roster.owned["Zoe"] = 1
    st = state(gold=10, board_units=1, shop=["Jax", "Zoe", "Syndra", "Ekko", None])
    assert plan_buys(st, roster, cfg, CHAMPS) == [2, 1, 0]  # Syndra (muốn) > Zoe (đã có) > Jax (lấp bàn)
    st = state(gold=10, board_units=3, shop=["Jax", "Zoe", "Syndra", "Ekko", None])
    assert plan_buys(st, roster, cfg, CHAMPS) == [2, 1]  # hai tướng trên đã đủ quân: thôi không mua tướng lấp


def test_buys_respect_gold_and_reserve() -> None:
    cfg = GameConfig(wanted=["Syndra", "Ekko"], reserve_gold=2)
    st = state(gold=5, shop=["Syndra", "Ekko", None, None, None])
    assert plan_buys(st, Roster(), cfg, CHAMPS) == [0]


def test_no_buy_when_shop_closed_or_gold_unknown() -> None:
    cfg = GameConfig(wanted=["Zoe"])
    assert plan_buys(state(shop_open=False, shop=["Zoe"] + [None] * 4), Roster(), cfg, CHAMPS) == []
    assert plan_buys(state(gold=None, shop=["Zoe"] + [None] * 4), Roster(), cfg, CHAMPS) == []


def test_full_bench_only_buys_third_copy() -> None:
    cfg = GameConfig(wanted=["Jax"])
    roster = Roster()
    roster.owned.update({"Zoe": 2})
    st = state(bench=[True] * 9, shop=["Jax", "Zoe", None, None, None])
    assert plan_buys(st, roster, cfg, CHAMPS) == [1]


def test_keeps_one_bench_slot_free() -> None:
    cfg = GameConfig(wanted=["Jax"])
    st = state(bench=[True] * 8 + [False], shop=["Jax", None, None, None, None])
    assert plan_buys(st, Roster(), cfg, CHAMPS) == []  # mua thì đầy, nhịp sau lại bán chính nó
    st = state(bench=[True] * 7 + [False] * 2, shop=["Jax", None, None, None, None])
    assert plan_buys(st, Roster(), cfg, CHAMPS) == [0]


def test_fillers_stop_after_stage_or_when_board_full() -> None:
    cfg = GameConfig(fill_until_stage=2)
    st = state(round=(3, 2), shop=["Taric"] + [None] * 4)
    assert plan_buys(st, Roster(), cfg, CHAMPS) == []
    st = state(level=3, board_units=4, shop=["Taric"] + [None] * 4)
    assert plan_buys(st, Roster(), cfg, CHAMPS) == []


def test_roster_tracks_buys_merges_and_sells() -> None:
    r = Roster()
    occ = [False] * 9
    r.bought("Zoe", occ)
    occ[0] = True
    r.bought("Zoe", occ)
    occ[1] = True
    assert r.bench[:2] == ["Zoe", "Zoe"]
    r.bought("Zoe", occ)  # bản thứ 3: game ghép thành 2 sao ở ô đầu
    assert r.bench[:2] == ["Zoe", None]
    assert r.owned["Zoe"] == 3
    r.sync([True, False, True] + [False] * 6)
    assert r.bench[2] == UNKNOWN
    r.sold(0)
    assert r.bench[0] is None and r.owned["Zoe"] == 2


def test_pick_sell_prefers_single_cheap_unwanted() -> None:
    cfg = GameConfig(wanted=["Syndra"])
    r = Roster()
    r.bench = ["Syndra", "Zoe", "Zoe", "Jax", UNKNOWN, None, None, None, None]
    r.owned.update({"Syndra": 1, "Zoe": 2, "Jax": 1})
    assert pick_sell(r, cfg, CHAMPS) == 3  # Jax: 1 bản, không nằm trong danh sách muốn
    r.bench = ["Syndra", UNKNOWN] + [None] * 7
    assert pick_sell(r, cfg, CHAMPS) == 1
    r.bench = ["Syndra"] + [None] * 8
    assert pick_sell(r, cfg, CHAMPS) is None


# ---- bộ não với bộ đọc giả --------------------------------------------------------------

class FakeReader:
    def __init__(self, states: list[GameState]) -> None:
        self.states = states

    def read(self, image: np.ndarray, with_shop: bool = True) -> GameState:
        return self.states.pop(0) if len(self.states) > 1 else self.states[0]

    def find_own_name(self, image: np.ndarray) -> str | None:
        return None

    def read_hp(self, image: np.ndarray, own_name: str) -> int | None:
        return None


class NoOrbs:
    def find(self, image: np.ndarray) -> list[Found]:
        return []


@pytest.fixture()
def layout():  # type: ignore[no-untyped-def]
    return load_layout((1280, 720))


def make_brain(layout, states, cfg=None, orbs=None):  # type: ignore[no-untyped-def]
    t = [0.0]
    brain = InGameBrain(layout, FakeReader(states), cfg or GameConfig(look_around=False), CHAMPS, [], clock=lambda: t[0],
                        orbs=orbs or NoOrbs())  # type: ignore[arg-type]
    return brain, t


def test_brain_opens_shop_then_buys(layout) -> None:  # type: ignore[no-untyped-def]
    closed = state(shop_open=False)
    opened = state(shop=["Zoe", None, None, None, None])
    brain, _ = make_brain(layout, [closed, opened])
    brain.own_name = "Me"  # chưa biết tên thì bot để shop đóng một lúc để học tên
    brain._hp_ok_at = 0.0
    ex = DryRunExecutor()
    assert brain(Screen.PLANNING, np.zeros((720, 1280, 3), np.uint8), ex, layout) == "open_shop"
    assert brain(Screen.PLANNING, np.zeros((720, 1280, 3), np.uint8), ex, layout) == "buy:Zoe"
    assert ex.actions[1][2:] == (392, 122)
    assert brain.roster.owned["Zoe"] == 1


def test_brain_stops_buying_when_buy_fails(layout) -> None:  # type: ignore[no-untyped-def]
    # Lúc giao tranh hàng chờ trông trống (thanh máu bị ẩn) nhưng thật ra đầy: mua không được.
    shop = ["Zoe", None, None, None, None]
    st = state(gold=20, shop=shop, enemies=3, bench=[False] * 9)
    brain, _ = make_brain(layout, [st, st, st])
    ex = DryRunExecutor()
    blank = np.zeros((720, 1280, 3), np.uint8)
    assert brain(Screen.PLANNING, blank, ex, layout) == "buy:Zoe"
    assert brain(Screen.PLANNING, blank, ex, layout) != "buy:Zoe"  # vàng không giảm: ngừng mua
    assert brain.roster.owned["Zoe"] == 0 and brain.roster.bench == [None] * 9
    assert brain(Screen.PLANNING, blank, ex, layout) != "buy:Zoe"


def test_brain_uses_roster_for_bench_during_combat(layout) -> None:  # type: ignore[no-untyped-def]
    st = state(gold=20, shop=["Jax", None, None, None, None], enemies=3, bench=[False] * 9)
    brain, _ = make_brain(layout, [st], cfg=GameConfig(wanted=["Jax"]))
    brain.roster.bench = ["Zoe"] * 8 + [None]
    assert brain(Screen.PLANNING, np.zeros((720, 1280, 3), np.uint8), DryRunExecutor(), layout) != "buy:Jax"


def test_brain_does_not_overplace_when_board_count_flickers(layout) -> None:  # type: ignore[no-untyped-def]
    # Thực tế có 5 tướng trên bàn, nhưng có nhịp thanh máu bị che chỉ đếm được 1.
    bench = [False, True, True, True] + [False] * 5
    full = state(level=5, board_units=5, bench=bench, shop_open=False)
    flicker = state(level=5, board_units=1, bench=bench, shop_open=False)
    brain, _ = make_brain(layout, [full, flicker, flicker, flicker])
    brain.cfg.open_shop_interval_s = 1e9
    brain._last_open_shop = 0.0
    blank = np.zeros((720, 1280, 3), np.uint8)
    for _ in range(4):
        assert not brain(Screen.PLANNING, blank, DryRunExecutor(), layout).startswith("place")


def test_brain_places_unit_when_board_below_level(layout) -> None:  # type: ignore[no-untyped-def]
    st = state(level=4, board_units=3, bench=[False, True] + [False] * 7)
    brain, _ = make_brain(layout, [st])
    ex = DryRunExecutor()
    act = brain(Screen.PLANNING, np.zeros((720, 1280, 3), np.uint8), ex, layout)
    assert act == "place:1->0,3"  # tướng ngoài bài: hàng đầu
    assert ex.actions[0][0] == "drag"


def test_brain_no_drag_during_combat(layout) -> None:  # type: ignore[no-untyped-def]
    st = state(level=4, board_units=3, enemies=2, bench=[True] * 9)
    brain, _ = make_brain(layout, [st])
    ex = DryRunExecutor()
    assert brain(Screen.PLANNING, np.zeros((720, 1280, 3), np.uint8), ex, layout) == "wait"
    assert ex.actions == []


def test_brain_sells_when_bench_full(layout) -> None:  # type: ignore[no-untyped-def]
    st = state(bench=[True] * 9, board_units=3, level=3)
    brain, _ = make_brain(layout, [st])
    ex = DryRunExecutor()
    act = brain(Screen.PLANNING, np.zeros((720, 1280, 3), np.uint8), ex, layout)
    assert act == "sell:0"
    assert ex.actions[0][0] == "drag"


def test_brain_failed_place_blocks_hex(layout) -> None:  # type: ignore[no-untyped-def]
    st = state(level=4, board_units=3, bench=[True] + [False] * 8)
    brain, _ = make_brain(layout, [st, st, st])
    ex = DryRunExecutor()
    img0 = np.zeros((720, 1280, 3), np.uint8)
    assert brain(Screen.PLANNING, img0, ex, layout) == "place:0->0,3"
    assert brain(Screen.PLANNING, img0, ex, layout) == "place:0->0,2"  # bàn không thêm tướng: thử ô khác


def test_brain_picks_up_orbs_with_cooldown(layout) -> None:  # type: ignore[no-untyped-def]
    class OneOrb:
        def find(self, image: np.ndarray) -> list[Found]:
            return [Found("orbs/orb_blue.png", 0.9, Rect(740, 340, 20, 20))]

    st = state(board_units=3, level=3)
    brain, t = make_brain(layout, [st], orbs=OneOrb())
    ex = DryRunExecutor()
    img0 = np.zeros((720, 1280, 3), np.uint8)
    assert brain(Screen.COMBAT, img0, ex, layout) == "pickup_orb"
    assert brain.next_tick_s == brain.cfg.orb_tick_s                       # đang nhặt: nhịp nhanh
    assert brain(Screen.COMBAT, img0, ex, layout) == "orb_watch"            # linh thú đang chạy: chỉ nhìn
    t[0] = 5
    assert brain(Screen.COMBAT, img0, ex, layout) == "pickup_orb"           # quá thời gian chạy mà còn: bấm lại


def test_brain_disabled_only_picks_augment(layout) -> None:  # type: ignore[no-untyped-def]
    brain, _ = make_brain(layout, [state(shop=["Zoe"] + [None] * 4)], cfg=GameConfig(enabled=False))
    ex = DryRunExecutor()
    img0 = np.zeros((720, 1280, 3), np.uint8)
    assert brain(Screen.PLANNING, img0, ex, layout) == "wait"
    assert brain(Screen.AUGMENT, img0, ex, layout) == "tap:buttons.augment_middle"


def test_brain_resets_on_new_game_round(layout) -> None:  # type: ignore[no-untyped-def]
    brain, _ = make_brain(layout, [state(round=(4, 2)), state(round=(1, 2))])
    brain.roster.owned["Zoe"] = 2
    img0 = np.zeros((720, 1280, 3), np.uint8)
    brain(Screen.COMBAT, img0, DryRunExecutor(), layout)
    brain(Screen.COMBAT, img0, DryRunExecutor(), layout)
    assert brain.roster.owned["Zoe"] == 0


# ---- ảnh thật ----------------------------------------------------------------------------

def test_nms_keeps_best_of_overlaps() -> None:
    a = Found("x", 0.9, Rect(0, 0, 10, 10))
    b = Found("x", 0.8, Rect(2, 2, 10, 10))
    c = Found("x", 0.7, Rect(50, 50, 10, 10))
    assert non_max_suppression([b, c, a]) == [a, c]


def test_orbs_found_on_real_screens(layout) -> None:  # type: ignore[no-untyped-def]
    finder = OrbFinder(layout)
    centers = {f.center for f in finder.find(img("planning_2"))}
    for expect in [(750, 352), (1030, 430), (493, 557)]:
        assert any(abs(x - expect[0]) < 8 and abs(y - expect[1]) < 8 for x, y in centers), expect
    assert finder.find(img("combat_1")) == []


def test_carousel_units_found(layout) -> None:  # type: ignore[no-untyped-def]
    units = CarouselScanner(layout).scan(img("carousel_2"))
    assert len(units) >= 8
    assert CarouselScanner(layout).scan(img("planning_2")) == []


def test_carousel_choice_prefers_center_without_item_templates(layout) -> None:  # type: ignore[no-untyped-def]
    brain, _ = make_brain(layout, [state()])
    ex = DryRunExecutor()
    assert brain(Screen.CAROUSEL, img("carousel_2"), ex, layout) == "carousel"
    x, y = ex.actions[0][2:]
    assert abs(x - 640) < 120 and abs(y - 324) < 120


def test_bench_and_board_counts_on_real_screen(layout) -> None:  # type: ignore[no-untyped-def]
    class NoOcr:
        def read(self, image: np.ndarray) -> list[OcrText]:
            return []

        def read_line(self, image: np.ndarray) -> list[OcrText]:
            return []

    reader = GameReader(layout, NoOcr(), CHAMPS)
    st = reader.read(img("planning_3"))
    assert sum(st.bench) == 6 and st.bench[:6] == [True] * 6
    assert st.board_units == 4 and st.enemies == 0
    st2 = reader.read(img("planning_2"))
    assert st2.bench == [False, True, True, False, False, True, False, False, False]


def test_red_bars_ignore_paint_and_card_art() -> None:
    from tftbot.vision.objects import red_bars

    image = np.full((200, 300, 3), 150, np.uint8)
    # thanh máu thật: dải đỏ mảnh, đặc, viền tối trên dưới
    image[48:57, 20:80] = (20, 20, 20)
    image[50:55, 22:70] = (0, 0, 230)
    # vết sơn đỏ loang lổ trên nền sáng
    for i in range(0, 40, 3):
        image[120 + (i % 7), 150 + i : 152 + i] = (0, 0, 230)
    # mảng đỏ đặc nhưng không có viền tối (ảnh thẻ shop)
    image[150:156, 20:70] = (0, 0, 230)
    found = red_bars(image, Rect(0, 0, 300, 200))
    assert len(found) == 1 and abs(found[0][1] - 52) <= 2


def test_enemies_only_in_combat(layout) -> None:  # type: ignore[no-untyped-def]
    reader = GameReader(layout, _NoOcr(), CHAMPS)
    assert reader.read(img("combat_1")).enemies > 0
    assert reader.read(img("planning_3")).enemies == 0


class _ListOcr:
    """OCR giả: trả về sẵn các dòng chữ (tọa độ theo ảnh đã phóng to 1.5 lần)."""

    def __init__(self, texts: list[OcrText]) -> None:
        self.texts = texts

    def read(self, image: np.ndarray) -> list[OcrText]:
        return self.texts

    def read_line(self, image: np.ndarray) -> list[OcrText]:
        return []


def test_read_hp_finds_own_row_wherever_it_is(layout) -> None:  # type: ignore[no-untyped-def]
    texts = [
        OcrText("Cô Talon Múp", 0.98, (171, 43)), OcrText("√100", 1.0, (219, 74)),
        OcrText("PickMeNotTeemo", 1.0, (154, 118)), OcrText("×58", 1.0, (215, 151)),
        OcrText("Toi La Minh", 1.0, (167, 274)), OcrText("×10", 1.0, (215, 303)),
        OcrText("ho sĩ đu trâu", 0.97, (165, 348)), OcrText("0", 1.0, (232, 381)),
    ]
    reader = GameReader(layout, _ListOcr(texts), CHAMPS)
    img0 = np.zeros((720, 1280, 3), np.uint8)
    assert reader.read_hp(img0, "Tôi Là Mình") == 10  # OCR rớt dấu vẫn khớp
    assert reader.read_hp(img0, "Cô Talon Múp") == 100
    assert reader.read_hp(img0, "Người lạ") is None


def test_find_own_name_reads_label_above_tactician_bar(layout) -> None:  # type: ignore[no-untyped-def]
    image = np.zeros((720, 1280, 3), np.uint8)
    image[448:456, 252:315] = (230, 160, 90)  # thanh xanh dương nhạt dưới tên linh thú
    reader = GameReader(layout, _ListOcr([OcrText("Toi La Minh", 0.99, (10, 10))]), CHAMPS)
    assert reader.find_own_name(image) == "Toi La Minh"
    assert GameReader(layout, _ListOcr([]), CHAMPS).find_own_name(image) is None
    blank = np.zeros((720, 1280, 3), np.uint8)
    assert GameReader(layout, _SeqOcr([[OcrText("Toi La Minh", 0.99, (10, 10))], []]), CHAMPS).find_own_name(blank) is None


class _SeqOcr(_ListOcr):
    """OCR giả trả lần lượt từng danh sách (lần 1: dải bàn nhà, lần 2: bảng người chơi, ...)."""

    def __init__(self, seq: list[list[OcrText]]) -> None:
        super().__init__([])
        self.seq = seq

    def read(self, image: np.ndarray) -> list[OcrText]:
        return self.seq.pop(0) if self.seq else []


def test_find_own_name_matches_board_label_with_player_list(layout) -> None:  # type: ignore[no-untyped-def]
    # trận thử 10: thanh dưới tên xanh lá và tối, cách tìm theo màu trượt; đối chiếu với bảng người chơi
    blank = np.zeros((720, 1280, 3), np.uint8)
    band = [OcrText("xxxDoflamingo", 0.98, (100, 20)), OcrText("12", 0.99, (60, 20))]
    plist = [OcrText("Người khác", 0.99, (10, 10)), OcrText("xxxDoflamingo", 0.97, (10, 60)), OcrText("45", 1.0, (60, 90))]
    assert GameReader(layout, _SeqOcr([band, plist]), CHAMPS).find_own_name(blank) == "xxxDoflamingo"
    assert GameReader(layout, _SeqOcr([band, [OcrText("Người khác", 0.99, (10, 10))]]), CHAMPS).find_own_name(blank) is None


def test_level_never_drops_within_a_game(layout) -> None:  # type: ignore[no-untyped-def]
    # Thấy thật: cấp 7 bị OCR đọc thành 1, bot tưởng cấp thấp nên mua XP tới hết vàng.
    good = state(level=7, shop_open=False)
    bad = state(level=1, shop_open=False)
    brain, _ = make_brain(layout, [good, bad])
    blank = np.zeros((720, 1280, 3), np.uint8)
    brain(Screen.PLANNING, blank, DryRunExecutor(), layout)
    brain(Screen.PLANNING, blank, DryRunExecutor(), layout)
    assert brain.last_state is not None and brain.last_state.level == 7


def test_level_inferred_from_xp_needed() -> None:
    from tftbot.vision.game_reader import XP_NEED_TO_LEVEL

    assert XP_NEED_TO_LEVEL[60] == 7 and XP_NEED_TO_LEVEL[36] == 6 and XP_NEED_TO_LEVEL[20] == 5


class _NoOcr:
    def read(self, image: np.ndarray) -> list[OcrText]:
        return []

    def read_line(self, image: np.ndarray) -> list[OcrText]:
        return []


rapidocr = pytest.importorskip("rapidocr", reason="chưa cài rapidocr")


@pytest.mark.parametrize(
    "name, gold, level, xp, rnd, shop",
    [
        ("planning_1", 2, 2, (0, 2), (1, 3), ["Taric", "Zoe", "Taric", "Neeko"]),
        ("planning_2", 35, 5, (2, 20), (3, 1), ["Ekko", "Syndra", "Jax", "Annie"]),
        ("planning_3", 18, 4, (2, 10), (2, 5), None),
        ("combat_3", 53, 6, (34, 36), (4, 1), ["Draven", "Taric", "Lucian", "Gnar"]),
    ],
)
def test_reader_on_real_screens(layout, name, gold, level, xp, rnd, shop) -> None:  # type: ignore[no-untyped-def]
    from tftbot.vision.ocr import RapidOcrEngine

    reader = GameReader(layout, RapidOcrEngine(), load_champions())
    st = reader.read(img(name))
    assert (st.gold, st.level, st.xp, st.round) == (gold, level, xp, rnd)
    if shop is None:
        assert not st.shop_open
    else:
        assert st.shop[:4] == shop  # ô 5 bị che trong ảnh mẫu


def test_hp_needs_two_equal_reads(layout) -> None:  # type: ignore[no-untyped-def]
    # thấy thật: OCR đọc 100 thành 10 rồi 1, làm bot tưởng sắp chết
    brain, t = make_brain(layout, [state(shop_open=False)])
    brain.own_name = "Me"
    reads = iter([100, None, 100, 10, 100, 1, 90, None, 90, 41, 41, 41])
    brain.reader.read_hp = lambda image, name: next(reads)  # type: ignore[method-assign]
    seen = []
    for _ in range(12):
        t[0] += 10
        st = state(shop_open=False)
        brain._update_hp(st, np.zeros((720, 1280, 3), np.uint8), now=t[0])
        seen.append(st.hp)
    # None = bảng bị shop che; tụt hơn 25 máu một lúc (90 -> 41) phải đọc ra giống nhau 3 lần
    assert seen == [None, None, 100, 100, 100, 100, 100, 100, 90, 90, 90, 41]
