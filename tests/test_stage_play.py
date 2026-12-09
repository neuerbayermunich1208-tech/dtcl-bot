"""Chơi theo giai đoạn: bảng hệ tộc, đội hình đầu/giữa/cuối trận của từng bài, mua nhanh, xếp hàng trước/sau,
bán tướng dự bị, nhặt ngọc. Các ca "trận thử" lấy từ lỗi thấy trong trận thật 13–14."""

from __future__ import annotations

import logging

import numpy as np
import pytest

from tftbot.core.brain import InGameBrain
from tftbot.core.executor import DryRunExecutor
from tftbot.strategy.comps import Comp, CompPlanner, CompUnit, load_comps, stage_of
from tftbot.strategy.shop import Roster, plan_buys
from tftbot.strategy.traits import TraitTable, load_traits
from tftbot.utils.config_loader import ConfigError, EconomyConfig, GameConfig, load_yaml
from tftbot.vision.game_reader import Champion, GameReader, GameState, load_champions
from tftbot.vision.layout import load_layout
from tftbot.vision.objects import Found, Rect, UnitBar
from tftbot.vision.screen_detector import Screen

BLANK = np.zeros((720, 1280, 3), np.uint8)
CHAMPS = load_champions("data/champions.yaml")
TRAITS = load_traits("data/traits.yaml", CHAMPS)


def repo_comps() -> list[Comp]:
    completed = (load_yaml("data/items.yaml").get("completed") or {}).keys()
    return load_comps("data/comps", CHAMPS, completed, EconomyConfig().profiles)


def st(**kw: object) -> GameState:
    base = dict(gold=20, level=5, round=(2, 1), shop=[None] * 5, shop_open=True, bench=[False] * 9, board_units=4)
    base.update(kw)
    return GameState(**base)  # type: ignore[arg-type]


class FakeReader:
    def __init__(self, state: GameState) -> None:
        self.state = state

    def read(self, image: np.ndarray, with_shop: bool = True) -> GameState:
        return self.state

    def find_own_name(self, image: np.ndarray) -> str | None:
        return None

    def read_hp(self, image: np.ndarray, own_name: str) -> int | None:
        return None

    def read_toast(self, image: np.ndarray) -> str:
        return ""


class Orbs:
    def __init__(self, *centers: tuple[int, int]) -> None:
        self.centers = list(centers)

    def find(self, image: np.ndarray) -> list:
        return [Found("o", 0.9, Rect(x - 10, y - 10, 20, 20)) for x, y in self.centers]


def brain(state: GameState, comp: str | None = None, **cfg: object) -> InGameBrain:
    cfg.setdefault("look_around", False)
    planner = CompPlanner(repo_comps())
    if comp:
        planner.pin(comp)
    t = [100.0]
    b = InGameBrain(
        load_layout((1280, 720)), FakeReader(state), GameConfig(**cfg), CHAMPS, [],  # type: ignore[arg-type]
        orbs=Orbs(), planner=planner, traits=TRAITS, clock=lambda: t[0],  # type: ignore[arg-type]
    )
    b.tick = t  # type: ignore[attr-defined]
    return b


def step(b: InGameBrain, ex: DryRunExecutor | None = None, dt: float = 2.0, screen: Screen = Screen.PLANNING) -> str:
    b.tick[0] += dt  # type: ignore[attr-defined]
    return b(screen, BLANK, ex or DryRunExecutor(), b.layout)


# ---- bảng hệ tộc ---------------------------------------------------------------------------

def test_trait_table_covers_the_season() -> None:
    assert len(TRAITS.breaks) >= 25
    assert TRAITS.breaks["Classical"] == (2, 4, 6) and TRAITS.breaks["Hyperpop"] == (2, 3, 4, 5)
    # gần như tướng nào cũng có ít nhất một hệ có mốc kích (vài tướng chỉ có hệ riêng)
    without = [n for n in CHAMPS if not TRAITS.of(n)]
    assert len(without) <= 6, without


def test_active_traits_and_gain() -> None:
    board = ["Nasus", "Renata Glasc", "Samira", "Katarina"]
    assert TRAITS.active(board) == {"Classical": 4}
    assert TRAITS.describe([*board, "Lillia"]) == "Classical 4, Bodyguard 2"
    assert TRAITS.gain(board, "Lillia") > TRAITS.gain(board, "Zoe")   # Lillia kích Bodyguard 2 với Nasus
    assert TRAITS.gain(board, "Nasus") == 0                            # bản trùng không thêm hệ
    assert TRAITS.describe(["Zoe"]) == "chưa kích hệ nào"
    # K/DA đếm theo tổng số sao
    assert "K/DA" not in TRAITS.active(["Ahri", "Neeko"])
    assert TRAITS.active(["Ahri", "Neeko"], {"Ahri": 2})["K/DA"] == 3


def test_line_of_each_role() -> None:
    assert TRAITS.line("Nasus") == "front" and TRAITS.line("Garen") == "front" and TRAITS.line("Zac") == "front"
    assert TRAITS.line("Jhin") == "back" and TRAITS.line("Ahri") == "back" and TRAITS.line("Ziggs") == "back"
    assert TRAITS.line("Yone") == "melee" and TRAITS.line("Qiyana") == "melee"
    assert TRAITS.line(None) == "front"


def test_bad_trait_file_is_rejected(tmp_path) -> None:  # type: ignore[no-untyped-def]
    p = tmp_path / "traits.yaml"
    p.write_text("traits:\n  X: {breaks: [4, 2], units: [Nobody]}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="Nobody"):
        load_traits(p, CHAMPS)
    assert not load_traits(tmp_path / "missing.yaml")  # thiếu file: bảng rỗng, bot vẫn chạy


# ---- đội hình theo giai đoạn của từng bài ------------------------------------------------------

@pytest.mark.parametrize("comp", repo_comps(), ids=lambda c: c.key)
def test_every_comp_knows_its_early_mid_late_boards(comp: Comp) -> None:
    """Bài nào cũng có đội hình cho từng cấp 4–9, và đội hình đó kích được hệ (không có chuyện "không biết mua gì")."""
    for level in range(4, 10):
        board = comp.board_for(level)
        assert board, f"{comp.key}: cấp {level} chưa có đội hình"
        assert len(board) <= level and len(set(board)) == len(board)
        assert len(board) >= min(level, len(comp.units), 8) - 1, f"{comp.key}: cấp {level} thiếu tướng: {board}"
        # cấp 5+: kích ít nhất 2 hệ, hoặc một hệ dọc (lên mốc thứ hai như Hyperpop 4, Slayer 4, hay K/DA tính theo
        # sao): đội hình từng cấp của MetaTFT hay dồn một hệ
        active = TRAITS.active(board)
        deep = any(t in TRAITS.by_stars or (len(TRAITS.breaks[t]) > 1 and n >= TRAITS.breaks[t][1])
                   for t, n in active.items())
        need = 1 if level == 4 else 2
        assert len(active) >= need or (active and deep), f"{comp.key} cấp {level}: {board}: {TRAITS.describe(board)}"
    # đội hình cấp 8 trở lên có đủ tướng chính của bài
    assert set(comp.core) <= set(comp.board_for(9))
    # đội hình mỗi giai đoạn có cả tướng đỡ đòn lẫn tướng đánh xa/gây sát thương
    for level in (5, 7, 8):
        lines = {TRAITS.line(n) for n in comp.board_for(level)}
        assert "front" in lines and (lines & {"back", "melee"}), f"{comp.key} cấp {level}: {lines}"


def test_stage_of_level() -> None:
    assert [stage_of(lv) for lv in (3, 5, 6, 7, 8, 9)] == ["early", "early", "mid", "mid", "late", "late"]


def test_wanted_follows_current_and_next_level_only() -> None:
    jhin = next(c for c in repo_comps() if c.key == "classical_jhin")
    w4 = jhin.wanted(2, 4)
    assert {"Katarina", "Nasus", "Renata Glasc", "Samira", "K'Sante", "Jhin", "Thresh"} <= set(w4)
    w7 = jhin.wanted(4, 7)
    assert "Katarina" not in w7          # tướng đầu trận đã qua giai đoạn: không mua nữa
    assert "Samira" in w7 and "Lucian" in w7 and "Jhin" in w7
    w8 = jhin.wanted(4, 8)
    assert set(w8) == set(jhin.units)    # cấp 8: chỉ còn đội hình cuối
    ziggs = next(c for c in repo_comps() if c.key == "ziggs_reroll")
    assert ziggs.board_for(4) == ["Kobuko", "Ziggs", "Lulu", "Seraphine"]
    # tướng chỉ dùng ở đúng một cấp (Sett ở cấp 5 của Ahri) không được ôm trước từ cấp 4
    ahri = next(c for c in repo_comps() if c.key == "ahri_alune")
    assert "Sett" not in ahri.wanted(3, 4) and "Sett" in ahri.wanted(3, 5) and "Annie" in ahri.wanted(3, 4)
    assert "Sett" not in ahri.wanted(4, 8)


def test_comp_level_plans_come_from_meta_page() -> None:
    by = {c.key: c for c in repo_comps()}
    assert by["ahri_alune"].plan is not None and by["ahri_alune"].plan.level_plan["4-2"] == 8
    assert by["classical_jhin"].plan.level_plan["3-6"] == 7  # type: ignore[union-attr]
    assert by["ashe_reroll"].plan.slow_roll is not None      # type: ignore[union-attr]


def test_board_with_too_many_units_for_level_is_rejected() -> None:
    from tftbot.strategy.comps import _comp_from_dict

    data = {"units": {"Jhin": {"role": "carry"}}, "boards": {4: ["Nasus", "Samira", "Katarina", "Lillia", "Galio"]}}
    with pytest.raises(ConfigError, match="nhiều hơn số ô"):
        _comp_from_dict("x", data, CHAMPS, [], [])


# ---- mua ------------------------------------------------------------------------------------

def test_filler_that_activates_a_trait_is_bought_first() -> None:
    cfg = GameConfig(wanted=["Nobody"])
    s = st(gold=30, round=(4, 2), level=7, board_units=5, shop=["Zoe", "Lillia", None, None, None])
    board = {"Nasus", "Renata Glasc", "Samira", "Katarina", "Galio"}
    # không có bảng hệ: hai tướng 1 vàng ngang nhau, lấy theo thứ tự ô; có bảng hệ: Lillia (Bodyguard 2 với Nasus) trước
    assert plan_buys(s, Roster(), cfg, CHAMPS, on_board=board)[0] == 0
    assert plan_buys(s, Roster(), cfg, CHAMPS, on_board=board, traits=TRAITS)[0] == 1


def test_comp_units_bought_at_once_before_orbs() -> None:
    """Thấy tướng của bài là mua ngay trong cùng nhịp, mọi ô, trước cả nhặt cầu (trận thử 14: 2 lần mua mất 10 giây)."""
    s = st(gold=30, level=4, round=(2, 2), shop=["Nasus", "Zoe", "Samira", "Renata Glasc", None])
    b = brain(s, "classical_jhin")
    b.orbs = Orbs((600, 400))  # type: ignore[assignment]
    ex = DryRunExecutor()
    assert step(b, ex) == "buy:Nasus+Samira+Renata Glasc"
    assert [a[0] for a in ex.actions] == ["tap", "tap", "tap"]
    assert b.roster.owned["Nasus"] == 1 and b.roster.bench[:3] == ["Nasus", "Samira", "Renata Glasc"]


def test_failed_buy_in_a_batch_is_rolled_back() -> None:
    s = st(gold=30, level=4, round=(2, 2), shop=["Nasus", None, "Samira", None, None])
    b = brain(s, "classical_jhin")
    assert step(b) == "buy:Nasus+Samira"
    # nhịp sau: Nasus đã biến khỏi shop, Samira vẫn còn (mua hụt), vàng chỉ giảm 2
    b.reader.state = st(gold=28, level=4, round=(2, 2), shop=[None, None, "Samira", None, None])  # type: ignore[attr-defined]
    step(b)
    assert b.roster.owned["Nasus"] == 1 and b.roster.owned["Samira"] == 0
    assert b.roster.bench[0] == "Nasus" and "Samira" not in b.roster.bench
    assert b._buy_blocked


def test_third_copy_is_bought_immediately_even_off_comp() -> None:
    s = st(gold=6, level=7, round=(4, 5), board_units=7, bench=[True] * 9, shop=[None, "Kayn", None, None, None])
    b = brain(s, "ahri_alune")
    b.roster.owned["Kayn"] = 2
    b.roster.bench = ["Kayn", "Kayn"] + ["?"] * 7
    assert step(b) == "buy:Kayn"


# ---- xếp vị trí -------------------------------------------------------------------------------

def test_units_go_to_the_row_of_their_role() -> None:
    """Tướng không có ô riêng trong bài: đỡ đòn lên hàng đầu, đánh xa xuống hàng cuối."""
    s = st(level=4, round=(2, 2), board_units=0, bench=[True, True, True] + [False] * 6)
    b = brain(s, "classical_jhin")
    b.roster.bench[:3] = ["Samira", "Nasus", "Katarina"]
    rows = {}
    for _ in range(3):
        act = step(b)
        assert act.startswith("place:"), act
        slot = int(act.split(":")[1].split("->")[0])
        hex_ = tuple(int(x) for x in act.split("->")[1].split(","))
        rows[b.board_names[hex_]] = hex_[0]  # type: ignore[index]
        b.reader.state.bench[slot] = False  # type: ignore[attr-defined]
        b.reader.state.board_units += 1     # type: ignore[attr-defined]
    assert rows["Nasus"] == 0       # đỡ đòn: hàng đầu (Nasus có ô riêng trong bài, cũng ở hàng 1)
    assert rows["Samira"] == 3      # đánh xa: hàng cuối
    assert rows["Katarina"] == 0    # cận chiến: hàng đầu


def test_final_position_only_when_it_fits_the_stage() -> None:
    """Ô của đội hình cuối (MetaTFT) trái với vai thật của tướng thì đầu/giữa trận xếp theo vai, cấp 8 mới đứng đúng
    ô cuối. Classical Thresh: Nasus đứng hàng 3 khi đủ đội, nhưng ở cấp 4 là tướng đỡ đòn."""
    s = st(level=4, round=(2, 2), board_units=0)
    b = brain(s, "classical_jhin")
    step(b)
    assert b._pos("Nasus") is None and b._line("Nasus") == "front"
    assert b._pos("Jhin") == (4, 7)       # hợp vai: đứng luôn ô cuối
    assert b._pos("Thresh") == (1, 4)
    b._max_level = 8
    assert b._pos("Nasus") == (3, 3)      # cuối trận: đúng vị trí MetaTFT


def test_stage_board_unit_goes_up_before_filler() -> None:
    s = st(level=4, round=(2, 2), board_units=3, bench=[True, True] + [False] * 7)
    b = brain(s, "classical_jhin")
    b.board_names.update({(0, 3): "Nasus", (0, 2): "Katarina", (3, 3): "Renata Glasc"})
    b._blocked_hexes.update(b.board_names)
    b.roster.bench[:2] = ["Zoe", "Samira"]
    assert step(b).startswith("place:1->")  # Samira thuộc đội hình cấp 4 của bài, Zoe thì không


def test_unit_in_wrong_row_is_moved() -> None:
    s = st(level=4, round=(2, 2), board_units=4)
    b = brain(s, "classical_jhin")
    b.board_names.update({(0, 3): "Samira", (3, 3): "Lillia", (0, 2): "Katarina", (0, 4): "Kennen"})
    b._blocked_hexes.update(b.board_names)
    ex = DryRunExecutor()
    acts = [step(b, ex) for _ in range(3)]
    moves = [a for a in acts if a.startswith("move:")]
    assert len(moves) == 2, acts
    rows = {name: h[0] for h, name in b.board_names.items()}
    assert rows["Samira"] >= 2 and rows["Lillia"] <= 1 and rows["Katarina"] == 0 and rows["Kennen"] == 0
    assert step(b) == "wait"  # đã đúng hàng: không kéo nữa


# ---- bán tướng không cần ------------------------------------------------------------------------

def bench_state(**kw: object) -> GameState:
    s = st(**kw)
    s.bench_stars = [1 if occ else None for occ in s.bench]
    return s


def test_spare_off_comp_unit_is_sold_when_board_is_full() -> None:
    s = bench_state(level=7, round=(4, 1), board_units=7, gold=10, bench=[True, True, True] + [False] * 6)
    b = brain(s, "ahri_alune")
    b.roster.bench[:3] = ["Leona", "Bard", "Kayn"]
    b.roster.owned.update({"Leona": 1, "Bard": 1, "Kayn": 2})
    ex = DryRunExecutor()
    assert step(b, ex) == "sell:1"       # Bard: lẻ, ngoài bài. Leona là tướng của bài, Kayn là cặp sắp lên 2 sao
    b.reader.state.bench[1] = False      # type: ignore[attr-defined]
    assert not step(b).startswith("sell")


def test_spares_are_kept_while_board_is_short_or_early() -> None:
    s = bench_state(level=7, round=(4, 1), board_units=5, gold=10, bench=[True] + [False] * 8)
    b = brain(s, "ahri_alune", place_units=False)
    b.roster.bench[0] = "Bard"
    assert not step(b).startswith("sell")
    early = bench_state(level=4, round=(2, 3), board_units=4, gold=10, bench=[True] + [False] * 8)
    b2 = brain(early, "ahri_alune")
    b2.roster.bench[0] = "Bard"
    assert not step(b2).startswith("sell")


def test_all_in_sells_spares_when_about_to_die() -> None:
    s = bench_state(level=8, round=(5, 2), board_units=8, gold=1, bench=[True, True] + [False] * 7)
    b = brain(s, "ahri_alune", place_units=False)
    b.hp, b._hp_round = 9, (5, 2)
    b.reader.state.hp = 9  # type: ignore[attr-defined]
    b.roster.bench[:2] = ["Viego", "Yone"]
    b.roster.owned.update({"Viego": 2, "Yone": 2})
    b.board_names.update({(0, 0): "Viego", (0, 1): "Yone"})
    # Viego, Yone là tướng của bài đã có trên bàn; bản lẻ ở hàng chờ không giúp gì: bán lấy vàng roll
    b.roster.owned.update({"Viego": 4, "Yone": 4})
    assert step(b) == "sell:0"


# ---- nhặt ngọc, hạ shop --------------------------------------------------------------------------

def test_look_around_once_per_round_after_buying() -> None:
    s = st(gold=10, level=4, round=(2, 2), board_units=4, shop=["Jhin", None, None, None, None])
    b = brain(s, "classical_jhin", look_around=True)
    assert step(b) == "buy:Jhin"                         # tướng của bài trong shop: mua trước, hạ shop sau
    b = brain(st(gold=3, level=4, round=(2, 2), board_units=4), "classical_jhin", look_around=True)
    ex = DryRunExecutor()
    assert step(b, ex) == "look_around"
    assert ex.actions[-1][0] == "tap" and "hạ shop" in ex.actions[-1][1]
    assert step(b) != "look_around"                      # mỗi vòng một lần
    b.reader.state = st(gold=3, level=4, round=(2, 3), board_units=4)  # type: ignore[attr-defined]
    assert step(b) == "look_around"


def test_orbs_rotate_instead_of_tapping_one_forever() -> None:
    """Trận thử 14: bot bấm mãi một quả sát tướng, 6 quả còn lại không được nhặt."""
    s = st(gold=0, level=3, round=(2, 1), board_units=3, shop_open=False)
    b = brain(s, pickup_orbs=True)
    b.orbs = Orbs((600, 400), (800, 420))  # type: ignore[assignment]
    ex = DryRunExecutor()
    for _ in range(14):
        step(b, ex, dt=5.0, screen=Screen.COMBAT)  # quả nào cũng không nhặt được (linh thú không tới)
    taps = [a[2:] for a in ex.actions if a[0] == "tap" and "nhặt quả cầu" in a[1]]
    # bấm luân phiên, không quả nào bị bỏ đói; tối đa 4 lần mỗi quả mỗi vòng
    assert taps[:4] == [(600, 400), (800, 420), (600, 400), (800, 420)]
    assert taps.count((600, 400)) == 4 and taps.count((800, 420)) == 4


def test_orbs_chained_fast_without_reading_text() -> None:
    """Trận thử 16: giữa hai lần bấm cầu cách 1,6–7 giây. Nhặt xong quả này là bấm quả kế ngay, nhịp nhanh chỉ dò
    cầu (không đọc vàng/cấp/shop), hết cầu thì ghi thời gian và mở shop lại ngay."""
    s = st(gold=0, level=3, round=(2, 1), board_units=3, shop_open=False)
    b = brain(s, pickup_orbs=True, orb_tick_s=0.3)
    orbs = Orbs((400, 500), (700, 450), (900, 300))
    b.orbs = orbs  # type: ignore[assignment]
    b.own_name, b._hp_ok_at = "Me", 100.0
    reads = []
    real_read = b.reader.read
    b.reader.read = lambda img, *a, **k: reads.append(1) or real_read(img, *a, **k)  # type: ignore[method-assign]
    b._last_open_shop = 101.0  # vừa hạ shop nhìn quanh sân
    ex = DryRunExecutor()
    assert step(b, ex) == "pickup_orb"
    first = ex.actions[-1][2:]
    assert first == (400, 500)                              # gần góc dưới trái (chỗ linh thú) nhất
    assert b.next_tick_s == 0.3
    n = len(reads)
    assert step(b, ex, dt=0.3) == "orb_watch"               # đang chạy tới: không bấm chỗ khác
    assert len(reads) == n                                  # nhịp nhanh không đọc chữ
    orbs.centers.remove((400, 500))                         # nhặt được
    assert step(b, ex, dt=0.3) == "pickup_orb"
    assert ex.actions[-1][2:] == (700, 450)                 # bấm ngay quả kế, gần nhất
    orbs.centers.remove((700, 450))
    assert step(b, ex, dt=0.3) == "pickup_orb"
    assert ex.actions[-1][2:] == (900, 300)
    orbs.centers.clear()
    b._last_open_shop = b.tick[0]  # type: ignore[attr-defined]  # vừa mở shop: bình thường phải chờ 4 giây
    assert step(b, ex, dt=0.3) == "open_shop"               # hết cầu: mở shop lại ngay trong cùng nhịp
    assert b._orb_sweep_start is None


def test_orb_on_the_way_is_collected_by_tapping_the_far_one() -> None:
    s = st(gold=0, level=3, round=(2, 1), board_units=3, shop_open=False)
    b = brain(s, pickup_orbs=True)
    b._orb_from = (300, 500)
    b.orbs = Orbs((400, 502), (600, 506))  # type: ignore[assignment]  # cùng một đường thẳng từ linh thú
    ex = DryRunExecutor()
    assert step(b, ex) == "pickup_orb"
    assert ex.actions[-1][2:] == (600, 506)                 # chạy tới quả xa, đi ngang qua nhặt luôn quả gần


def test_look_around_without_orbs_reopens_shop_quickly() -> None:
    s = st(gold=0, level=3, round=(2, 1), board_units=3, shop_open=False)
    b = brain(s, pickup_orbs=True)
    b.orbs = Orbs()  # type: ignore[assignment]
    b.own_name, b._hp_ok_at = "Me", 100.0
    b._look_round, b._look_at = (2, 1), 100.0
    b._last_open_shop = 99.0
    b.tick[0] = 100.0  # type: ignore[attr-defined]
    step(b, dt=0.5)                       # shop chưa trượt xuống hết: chưa kết luận
    assert b._look_cleared is None
    step(b, dt=0.6)
    assert b._look_cleared == (2, 1)
    assert step(b, dt=0.3) == "open_shop"


def test_orb_next_to_own_unit_is_tapped_on_the_far_side() -> None:
    s = st(gold=0, level=3, round=(2, 1), board_units=3, shop_open=False)
    s.board_bars = [UnitBar((580, 470), 1)]   # tướng đứng ngay trên quả cầu (thân tướng ~ (580, 510))
    b = brain(s, pickup_orbs=True)
    b.orbs = Orbs((566, 568))  # type: ignore[assignment]
    ex = DryRunExecutor()
    step(b, ex)
    x, y = ex.actions[-1][2:]
    assert y > 590 and abs(x - 566) < 20      # bấm lệch xuống dưới, xa khỏi tướng
    far = st(gold=0, level=3, round=(2, 1), board_units=3, shop_open=False)
    b2 = brain(far, pickup_orbs=True)
    b2.orbs = Orbs((900, 300))  # type: ignore[assignment]
    ex2 = DryRunExecutor()
    step(b2, ex2)
    assert ex2.actions[-1][2:] == (900, 300)


def test_things_under_the_open_shop_are_not_orbs() -> None:
    s = st(gold=0, level=3, round=(2, 1), board_units=3, shop_open=True)
    b = brain(s, pickup_orbs=True)
    b.orbs = Orbs((600, 150))  # type: ignore[assignment]  # nằm trong vùng bảng shop đang mở
    assert step(b) != "pickup_orb"


def test_left_edge_orbs_found_and_gold_markers_ignored_on_real_screen() -> None:
    import cv2

    from tftbot.vision.objects import OrbFinder

    img = cv2.imread("tests/fixtures/screens/planning_2.png")
    found = OrbFinder(load_layout((1280, 720))).find(img)
    centers = [f.center for f in found]

    def near(x: int, y: int) -> bool:
        return any(abs(cx - x) <= 14 and abs(cy - y) <= 14 for cx, cy in centers)

    # dãy vật tròn vàng trên bệ đá mép trái (số lượng tăng theo vàng đang giữ) là vật báo của sân, không phải ngọc:
    # bản 84f3bac cắt nhầm chúng làm mẫu "ngọc vàng", trên 7 ảnh thật báo thừa 12 điểm
    assert not near(268, 385) and not near(254, 443)
    assert near(303, 414) and near(312, 370)   # quả xám và quả xanh sát mép trái (trước đây nằm ngoài vùng tìm)
    assert near(750, 352) and near(1030, 430)


# ---- tốc độ đọc màn hình ---------------------------------------------------------------------------

class CountingOcr:
    def __init__(self) -> None:
        self.lines = self.fulls = 0

    def read_line(self, image: np.ndarray) -> list:
        self.lines += 1
        return []

    def read(self, image: np.ndarray) -> list:
        self.fulls += 1
        return []


def test_unchanged_regions_are_not_read_again() -> None:
    ocr = CountingOcr()
    reader = GameReader(load_layout((1280, 720)), ocr, CHAMPS)  # type: ignore[arg-type]
    img = np.zeros((720, 1280, 3), np.uint8)
    reader.read(img)
    first = ocr.lines + ocr.fulls
    assert first > 0
    reader.read(img.copy())
    assert ocr.lines + ocr.fulls == first          # ảnh y hệt: không OCR lại vùng nào
    img2 = img.copy()
    r = load_layout((1280, 720)).rect("ocr_regions.gold")
    x, y, w, h = r.x, r.y, r.w, r.h
    img2[y:y + h, x:x + w] = 255                   # chỉ ô vàng đổi
    reader.read(img2)
    assert 0 < ocr.lines + ocr.fulls - first <= 2  # chỉ đọc lại ô vàng


def test_empty_shop_slot_skips_slow_read() -> None:
    class Ocr(CountingOcr):
        def read_line(self, image: np.ndarray) -> list:
            from tftbot.vision.ocr import OcrText

            self.lines += 1
            # ô 0 có tên tướng, các ô khác chỉ có ký tự rác như ô trống thật ("6", "_")
            return [OcrText("Jhin", 0.9)] if image.mean() > 100 else [OcrText("6", 0.5)]

    ocr = Ocr()
    lay = load_layout((1280, 720))
    reader = GameReader(lay, ocr, CHAMPS)  # type: ignore[arg-type]
    img = np.zeros((720, 1280, 3), np.uint8)
    r = lay.rect("shop.names.0")
    x, y, w, h = r.x, r.y, r.w, r.h
    img[y:y + h, x:x + w] = 200
    assert reader.read_shop(img) == ["Jhin", None, None, None, None]
    assert ocr.fulls == 0   # ô trống không bị đọc kỹ (mỗi lần ~0,7 giây)


# ---- sửa theo kết quả rà code và kiểm trên ảnh thật (sau bản 84f3bac) --------------------------------

def test_remembered_ocr_expires_and_can_be_forgotten() -> None:
    ocr = CountingOcr()
    t = [0.0]
    reader = GameReader(load_layout((1280, 720)), ocr, CHAMPS, clock=lambda: t[0])  # type: ignore[arg-type]
    img = np.zeros((720, 1280, 3), np.uint8)
    reader.read(img)
    first = ocr.lines + ocr.fulls
    t[0] = 1.0
    reader.read(img)
    assert ocr.lines + ocr.fulls == first              # còn mới: dùng lại
    reader.forget("ocr_regions.gold")
    reader.read(img)
    one = ocr.lines + ocr.fulls - first
    assert one >= 1                                    # chỉ vùng vàng bị đọc lại
    t[0] = 60.0
    reader.read(img)
    assert ocr.lines + ocr.fulls - first - one > one   # quá hạn: đọc lại mọi vùng
    before = ocr.lines + ocr.fulls
    reader.forget()
    reader.read(img)
    assert ocr.lines + ocr.fulls > before


def test_buy_and_roll_forget_remembered_shop_and_gold() -> None:
    class Reader(FakeReader):
        def __init__(self, state: GameState) -> None:
            super().__init__(state)
            self.forgot: list[tuple[str, ...]] = []

        def forget(self, *prefixes: str) -> None:
            self.forgot.append(prefixes)

    s = st(gold=10, level=4, round=(2, 2), board_units=4, shop=["Jhin", None, None, None, None])
    b = brain(s, "classical_jhin")
    b.reader = Reader(s)  # type: ignore[assignment]
    assert step(b) == "buy:Jhin"
    assert ("shop.", "ocr_regions.gold") in b.reader.forgot  # type: ignore[attr-defined]


def test_all_in_never_sells_unknown_unit() -> None:
    s = bench_state(level=8, round=(5, 2), board_units=8, gold=1, bench=[True, True] + [False] * 7)
    b = brain(s, "ahri_alune", place_units=False)
    b.hp, b._hp_round = 9, (5, 2)
    b.reader.state.hp = 9  # type: ignore[attr-defined]
    b.roster.bench[:2] = ["?", "Bard"]
    b.roster.owned.update({"Bard": 1})
    assert step(b) == "sell:1"      # tướng chưa rõ tên có thể là tướng của bài: bán Bard, giữ '?'


def test_full_bench_sells_unknown_unit_only_when_read_as_one_star() -> None:
    from tftbot.strategy.shop import pick_sell

    r = Roster()
    r.bench[:2] = ["?", "?"]
    cfg = GameConfig()
    assert pick_sell(r, cfg, CHAMPS, [None, None] + [None] * 7) is None   # chưa đọc được sao: không bán
    assert pick_sell(r, cfg, CHAMPS, [None, 1] + [None] * 7) == 1


def test_wrong_row_unit_is_not_dragged_onto_a_unit_the_book_missed() -> None:
    s = st(level=5, round=(3, 1), board_units=5, gold=0)
    b = brain(s, "classical_jhin")
    b.board_names.update({(3, 3): "Garen"})                 # Garen (đỡ đòn) đang đứng hàng cuối
    free_front = [(0, c) for c in range(7)]
    hexes = b.layout.raw("board.hexes")
    # sổ bàn không ghi gì ở hàng đầu, nhưng ảnh có thanh máu quân mình ở mọi ô hàng 1 trừ cột 7
    s.board_bars = []
    for r, c in free_front[:-1]:
        x, y = b.layout.ratio_to_point(hexes[r][c])
        s.board_bars.append(UnitBar((x, y - 45), 1))
    act = step(b)
    assert act.startswith("move:3,3->") and act != "move:3,3->0,3"
    assert act.endswith("->0,6") or act.split("->")[1].startswith("1,")


def test_missed_third_copy_is_written_to_the_log(caplog) -> None:  # type: ignore[no-untyped-def]
    import logging

    s = st(gold=0, level=5, round=(3, 1), board_units=5, shop=["Bard", None, None, None, None])
    b = brain(s, "classical_jhin")
    b.roster.owned.update({"Bard": 2})
    with caplog.at_level(logging.INFO, logger="tftbot.explain"):
        step(b)
        step(b)
    missed = [r.getMessage() for r in caplog.records if "Bỏ lỡ bản lên sao" in r.getMessage()]
    assert len(missed) == 1 and "Bard" in missed[0] and "thiếu vàng" in missed[0]   # mỗi shop chỉ ghi một lần


def test_must_roll_spends_before_items_and_reshuffling() -> None:
    """Trận thử 14 vòng 4-6 (máu 11): giữa các lần roll bot chen việc xếp đội, phát đồ. Roll gấp thì roll trước."""
    s = st(gold=40, level=7, round=(4, 6), board_units=7, hp=11)
    b = brain(s, "classical_jhin")
    b.hp, b._hp_round = 11, (4, 6)
    b.board_names.update({(3, 3): "Garen"})                 # Garen đứng sai hàng: việc xếp lại để sau khi roll
    assert b._must_roll(s)
    assert step(b) == "roll"


def test_all_in_rolls_first_and_sells_only_when_bench_is_crowded() -> None:
    """Còn vàng thì roll ngay; bán all in trước khi roll chỉ khi hàng chờ sắp đầy (không còn chỗ mua)."""
    s = bench_state(level=8, round=(5, 2), board_units=8, gold=20, bench=[True, True] + [False] * 7)
    b = brain(s, "ahri_alune", place_units=False)
    b.hp, b._hp_round = 9, (5, 2)
    b.reader.state.hp = 9  # type: ignore[attr-defined]
    b.roster.bench[:2] = ["Bard", "Zoe"]
    b.roster.owned.update({"Bard": 1, "Zoe": 1})
    assert step(b) == "roll"
    full = bench_state(level=8, round=(5, 2), board_units=8, gold=20, bench=[True] * 8 + [False])
    b2 = brain(full, "ahri_alune", place_units=False)
    b2.hp, b2._hp_round = 9, (5, 2)
    b2.reader.state.hp = 9  # type: ignore[attr-defined]
    b2.roster.bench[:8] = ["Bard"] + ["Zoe"] * 7
    b2.roster.owned.update({"Bard": 1, "Zoe": 7})
    assert step(b2).startswith("sell:")


def test_third_copy_is_bought_even_while_buying_is_paused() -> None:
    """Mua hụt một lần thì ngừng mua tới hết vòng, nhưng bản thứ 3 (gộp lên sao, không cần ô trống) vẫn mua."""
    s = st(gold=20, level=6, round=(3, 5), board_units=6, shop=["Bard", "Garen", None, None, None],
           bench=[True] * 9)
    b = brain(s, "classical_jhin", sell_when_full=False)
    b.roster.bench[:] = ["Bard", "Bard"] + ["Zoe"] * 7
    b.roster.owned.update({"Bard": 2, "Zoe": 7})
    b._buy_blocked, b._buy_blocked_round = True, (3, 5)
    b._buy_blocked_at, b._buy_blocked_view = b.tick[0] + 2.0, (20, 0)  # type: ignore[attr-defined]
    assert step(b) == "buy:Bard"
    # lần mua đó lại hụt (sổ ghi sai): không bấm lại tướng đó trong vòng này
    b._pending_buy = None
    b.roster.owned["Bard"] = 2
    b._buy_blocked, b._buy_blocked_round = True, (3, 5)
    b._buy_blocked_at, b._buy_blocked_view = b.tick[0] + 2.0, (20, 0)  # type: ignore[attr-defined]
    assert not step(b).startswith("buy")


def test_third_copy_frees_a_bench_slot_for_the_next_buy() -> None:
    """Hàng chờ 8/9: bản thứ 3 gộp với 2 bản ở hàng chờ làm trống ra một ô, nên tướng của bài mua được ngay."""
    s = st(gold=30, level=6, round=(3, 5), board_units=6, shop=["Bard", "Jhin", None, None, None],
           bench=[True] * 8 + [False])
    r = Roster()
    r.bench[:8] = ["Bard", "Bard"] + ["Zoe"] * 6
    r.owned.update({"Bard": 2, "Zoe": 6})
    cfg = GameConfig(wanted=["Jhin"])
    picks = plan_buys(s, r, cfg, CHAMPS)
    assert sorted(picks) == [0, 1]
    r2 = Roster()
    r2.bench[:8] = ["Zoe"] * 8
    r2.owned.update({"Zoe": 8})
    assert plan_buys(s, r2, cfg, CHAMPS) == []          # không có bản gộp: vẫn chừa 1 ô trống như cũ


# ---- trận thử 16: hàng chờ đầy, đồ tạm sai vai, bàn/hàng chờ đọc ra 0 lúc chuyển cảnh -------------------------------

def test_holds_and_fillers_stop_when_bench_is_crowded() -> None:
    """Hàng chờ 6/9: không mua tướng giữ chỗ hay tướng lấp nữa; tướng của đội hình cấp hiện tại vẫn mua."""
    ahri = next(c for c in repo_comps() if c.key == "ahri_alune")
    s = st(gold=30, level=4, round=(2, 2), board_units=4, bench=[True] * 6 + [False] * 3,
           shop=["Ziggs", "Lux", ahri.board_for(4)[0], None, None])
    b = brain(s, "ahri_alune")
    b.roster.bench[:6] = ["Kennen", "Elise", "Varus", "Kayn", "Sett", "Taric"]
    b.roster.owned.update({n: 1 for n in b.roster.bench[:6]})
    act = step(b)
    assert act == f"buy:{ahri.board_for(4)[0]}"          # Ziggs, Lux (giữ chỗ) bị bỏ qua


def test_full_bench_sells_a_spare_and_buys_comp_unit_in_one_tick() -> None:
    s = bench_state(gold=10, level=7, round=(4, 2), board_units=7, bench=[True] * 9, shop=[None, "Ahri", None, None, None])
    b = brain(s, "ahri_alune", place_units=False)
    b.roster.bench[:] = ["Kennen", "Varus", "Elise", "Kayn", "Zoe", "Lux", "Olaf", "Sett", "Gnar"]
    b.roster.owned.update({n: 1 for n in b.roster.bench})
    ex = DryRunExecutor()
    act = step(b, ex)
    assert act == "sell+buy:Ahri"
    kinds = [a[0] for a in ex.actions]
    assert kinds == ["drag", "tap"] and "bán Kennen" in ex.actions[0][1] and "mua Ahri" in ex.actions[1][1]


def test_transition_frame_does_not_trigger_filler_buys() -> None:
    """Hết giờ chuẩn bị, thanh máu ẩn: đọc ra bàn 0, hàng chờ 0/9 mà shop vẫn mở. Không được mua tướng lấp."""
    s = st(gold=30, level=4, round=(2, 3), board_units=4, bench=[True] * 8 + [False],
           shop=["Kennen", "Varus", "Yunara", None, None])
    b = brain(s, "ahri_alune")
    b.roster.bench[:8] = ["Gnar", "Ziggs", "Ziggs", "Lux", "Neeko", "Zoe", "Taric", "Sett"]
    b.board_names.update({(0, 1): "Olaf", (0, 3): "Annie", (3, 2): "Karthus", (3, 4): "Gnar"})
    b._board_est = 4
    b.reader.state = st(gold=30, level=4, round=(2, 3), board_units=0, bench=[False] * 9,  # type: ignore[attr-defined]
                        shop=["Kennen", "Varus", "Yunara", None, None])
    assert not step(b).startswith("buy")


def test_temporary_items_follow_the_role_of_the_holder() -> None:
    from tftbot.strategy.items import load_recipes, plan_fallback

    recipes = load_recipes(load_yaml("data/items.yaml"))
    line = TRAITS.line
    board = {(3, 2): "Gnar", (3, 4): "Zoe"}                   # chỉ có tướng đánh xa trên bàn
    assert plan_fallback(["chain_vest", "negatron_cloak"], None, recipes, board, {}, line) is None   # giáp: để chờ
    board[(0, 3)] = "Taric"                                    # có tướng đỡ đòn
    hex_, item, _, _ = plan_fallback(["chain_vest", "negatron_cloak"], None, recipes, board, {}, line)  # type: ignore[misc]
    assert hex_ == (0, 3) and item == "Gargoyle Stoneplate"
    hex_, item, _, _ = plan_fallback(["bf_sword", "sparring_gloves"], None, recipes, board, {}, line)  # type: ignore[misc]
    assert board[hex_] in ("Gnar", "Zoe") and item == "Infinity Edge"   # đồ sát thương: không cho Taric


def test_magnet_removes_items_given_to_the_wrong_role() -> None:
    from tftbot.strategy.items import load_recipes

    class Bench:
        def read(self, image: np.ndarray) -> list:
            return ["magnetic_remover", None, None, None, None, None, None, None, None, None]

        def slots(self) -> list:
            return [(50, 127)] * 10

    s = st(gold=0, level=4, round=(2, 5), board_units=4)
    b = brain(s, "ahri_alune", place_units=False)
    b.recipes = load_recipes(load_yaml("data/items.yaml"))
    b.item_bench = Bench()  # type: ignore[assignment]
    b.board_names.update({(3, 2): "Gnar", (0, 3): "Taric"})
    b._moved = {"Gnar", "Taric"}
    b.given["Gnar"] = ["Gargoyle Stoneplate"]
    ex = DryRunExecutor()
    assert step(b, ex) == "remove:3,2"
    assert "tháo đồ sai vai của Gnar" in ex.actions[-1][1] and "Gnar" not in b.given


def test_buy_pause_lasts_seconds_not_the_whole_round() -> None:
    """Trận thử 16: sau mỗi lần mua hụt bot ngừng mua cả vòng, tướng của bài nằm trong shop 24 giây."""
    s = st(gold=20, level=4, round=(2, 3), board_units=4, shop=["Jhin", None, None, None, None])
    b = brain(s, "classical_jhin")
    b._buy_blocked, b._buy_blocked_round = True, (2, 3)
    b._buy_blocked_at, b._buy_blocked_view = b.tick[0], (20, 9)  # type: ignore[attr-defined]
    assert step(b, dt=1.0) != "buy:Jhin"           # còn trong thời gian tạm ngừng
    assert step(b, dt=2.5) == "buy:Jhin"           # quá 3 giây: mua lại, không chờ sang vòng sau


def test_unread_round_keeps_the_last_stage_for_what_to_buy() -> None:
    """Trận thử 16: vòng đọc ra '?' bị coi là giai đoạn 1, bot mua Annie, Lux giữ đầu trận rồi bán ngay sau đó."""
    b = brain(st(gold=10, level=6, round=(3, 2), board_units=6), "ahri_alune")
    known = list(b._refresh_active(st(gold=10, level=6, round=(3, 2), board_units=6)).wanted)
    b._last_round = (3, 2)
    b._active_key = None
    assert list(b._refresh_active(st(gold=10, level=6, round=None, board_units=6)).wanted) == known


def test_unit_just_bought_is_not_sold_as_unneeded() -> None:
    s = st(gold=10, level=4, round=(3, 2), board_units=4, bench=[True] + [False] * 8)
    s.bench_stars = [1] + [None] * 8
    b = brain(s, "ahri_alune")
    b.board_names.update({(0, i): n for i, n in enumerate(["Taric", "Gnar", "Zoe", "Jhin"])})
    b.roster.bench[0] = "Lucian"
    b.roster.owned["Lucian"] = 1
    cfg = b._refresh_active(s)
    assert "Lucian" not in cfg.wanted
    b._bought_at["Lucian"] = b.tick[0]  # type: ignore[attr-defined]
    assert b._sell_unneeded(s, cfg, DryRunExecutor()) is None          # vừa mua: chưa bán
    b.tick[0] += 31  # type: ignore[attr-defined]
    assert b._sell_unneeded(s, cfg, DryRunExecutor()) is not None      # để lâu mà không dùng: bán


def test_three_star_targets_bought_to_nine_and_others_stop_at_two_star() -> None:
    comp = {c.key: c for c in repo_comps()}["ziggs_reroll"]
    assert comp.star3 == ["Ziggs", "Kobuko", "Seraphine"]
    s = st(gold=40, level=5, round=(3, 2), board_units=5, shop=["Ziggs", "Lulu", None, None, None])
    cfg = GameConfig(wanted=["Ziggs", "Lulu"], three_star=["Ziggs"])
    r = Roster()
    r.owned["Ziggs"], r.owned["Lulu"] = 6, 3
    assert plan_buys(s, r, cfg, CHAMPS) == [0]            # Ziggs bản thứ 7: mua; Lulu đã 2 sao: không mua thêm
    r.owned["Ziggs"] = 9
    assert plan_buys(s, r, cfg, CHAMPS) == []             # đã 3 sao


def test_three_star_copies_are_not_sold_and_unused_bench_units_go_first(caplog) -> None:  # type: ignore[no-untyped-def]
    s = st(gold=10, level=5, round=(3, 2), board_units=5, bench=[True] * 7 + [False] * 2)
    s.bench_stars = [1] * 7 + [None] * 2
    b = brain(s, "ziggs_reroll")
    cfg = b._refresh_active(s)
    assert "Ziggs" in cfg.three_star
    b.board_names.update({(0, i): n for i, n in enumerate(["Kobuko", "Ziggs", "Garen", "Swain", "Lulu"])})
    for i, n in enumerate(["Ziggs", "Ziggs", "Ziggs", "Ziggs", "Kobuko", "Kobuko", "Zoe"]):
        b.roster.bench[i] = n
    b.roster.owned.update({"Ziggs": 5, "Kobuko": 3, "Zoe": 1})
    ex = DryRunExecutor()
    with caplog.at_level(logging.INFO, logger="tftbot.explain"):
        assert b._sell_unneeded(s, cfg, ex) is not None
    assert ex.actions[-1][1] == "bán Zoe (ô chờ 7)"            # bán tướng ngoài bài, không đụng bản Ziggs/Kobuko
    assert "Zoe là tướng ngoài bài" in caplog.text
    b.roster.bench[6] = None
    s.bench[6] = False
    assert b._sell_unneeded(s, cfg, DryRunExecutor()) is None   # còn lại toàn bản đang săn 3 sao


def test_bench_nearly_full_sells_before_picking_orbs(caplog) -> None:  # type: ignore[no-untyped-def]
    s = st(gold=0, level=4, round=(2, 5), board_units=4, shop_open=False, bench=[True] * 8 + [False])
    s.bench_stars = [1] * 8 + [None]
    b = brain(s, "classical_jhin", pickup_orbs=True)
    b.orbs = Orbs((600, 400))  # type: ignore[assignment]
    b.own_name, b._hp_ok_at = "Me", 100.0
    b._last_open_shop = 101.0
    b.board_names.update({(0, i): n for i, n in enumerate(["Jhin", "Galio", "Nasus", "Samira"])})
    for i, n in enumerate(["Zoe", "Zoe", "Lux", "Lux", "Ziggs", "Kobuko", "Poppy", "Annie"]):
        b.roster.bench[i] = n
    b.roster.owned.update({"Zoe": 2, "Lux": 2, "Ziggs": 1, "Kobuko": 1, "Poppy": 1, "Annie": 1})
    ex = DryRunExecutor()
    with caplog.at_level(logging.INFO, logger="tftbot.explain"):
        act = step(b, ex)
    assert act.startswith("sell"), act
    assert "chừa chỗ cho cầu rơi" in caplog.text
    assert not any("nhặt quả cầu" in a[1] for a in ex.actions)   # bán trước, nhặt sau


def _jhin_late(bench_names: list[str], shop: list, gold: int = 40) -> InGameBrain:
    occ = [n is not None for n in bench_names]
    s = st(gold=gold, level=8, round=(4, 6), board_units=8, shop=shop, bench=occ)
    s.bench_stars = [1 if o else None for o in occ]
    b = brain(s, "classical_jhin")
    b.board_names.update({(i // 7, i % 7): n for i, n in enumerate(
        ["Thresh", "Galio", "K'Sante", "Nasus", "Lucian", "Vladimir", "Smeech", "Samira"])})
    for i, n in enumerate(bench_names):
        b.roster.bench[i] = n
        if n:
            b.roster.owned[n] += 1
    for n in b.board_names.values():
        b.roster.owned[n] += 1
    return b


def test_carry_bought_even_into_the_last_bench_slot() -> None:
    """Trận thử 17: Jhin nằm trong shop 14 giây (40 vàng, cấp 8, hàng chờ 8/9) mà bot không mua."""
    b = _jhin_late(["Renata Glasc", "Katarina", "Lillia", "Renata Glasc", "Katarina", "Lillia", "Nasus", "Galio", None],
                   ["Jhin", "Leona", None, None, None])
    assert step(b) == "buy:Jhin"


def test_full_bench_sells_a_less_needed_unit_for_the_carry() -> None:
    b = _jhin_late(["Renata Glasc", "Katarina", "Lillia", "Renata Glasc", "Katarina", "Lillia", "Nasus", "Galio",
                    "Katarina"], ["Mel", None, None, None, None], gold=45)
    act = step(b)
    assert act.startswith("sell") and act.endswith("buy:Mel"), act


def test_second_copy_of_carry_is_bought() -> None:
    """Trận thử 17: Mel ra 6 lần, bot chỉ mua 1 bản dù có 43–47 vàng."""
    b = _jhin_late(["Mel", None, None, None, None, None, None, None, None], ["Mel", None, None, None, None], gold=45)
    assert step(b) == "buy:Mel"


def test_no_second_roll_before_the_new_shop_is_read() -> None:
    s = st(gold=40, level=8, round=(4, 2), board_units=8, shop=["Zoe", "Poppy", "Lux", "Ziggs", "Kobuko"])
    b = brain(s, "classical_jhin")
    b.own_name, b._hp_ok_at = "Me", 100.0
    assert step(b) == "roll"
    b.reader.state = st(gold=38, level=8, round=(4, 2), board_units=8,  # type: ignore[attr-defined]
                        shop=["Zoe", None, None, "Ziggs", "Kobuko"])      # thẻ mới còn đang lật
    assert step(b, dt=0.4) == "roll_wait"
    b.reader.state = st(gold=38, level=8, round=(4, 2), board_units=8,  # type: ignore[attr-defined]
                        shop=["Jhin", "Annie", "Lux", "Teemo", "Ashe"])
    assert step(b, dt=0.2) == "buy:Jhin"                                   # đọc rõ: mua chủ lực, không roll qua


def test_carry_on_bench_replaces_filler_and_star_count_does_not_push_comp_units_down() -> None:
    from tftbot.vision.objects import UnitBar

    b = _jhin_late(["Mel", None, None, None, None, None, None, None, None], [None] * 5)
    s = b.reader.state  # type: ignore[attr-defined]
    s.shop_open = False
    b.board_names[(0, 6)] = "Poppy"                    # tướng lấp 2 sao ngoài bài
    hexes = {h: b.layout.ratio_to_point(b.layout.raw("board.hexes")[h[0]][h[1]]) for h in b.board_names}
    s.board_bars = [UnitBar((x, y - 40), 2 if h == (0, 6) else 1) for h, (x, y) in hexes.items()]
    b._bar_hex = lambda c: next(h for h, (x, y) in hexes.items() if (x, y - 40) == c)  # type: ignore[method-assign]
    b._refresh_active(s)
    assert b._tier("Mel", 8) == 3
    act = b._upgrade(s, DryRunExecutor())
    assert act is not None and act.endswith("0,6"), act  # Mel (chủ lực) lên thay Poppy 2 sao
