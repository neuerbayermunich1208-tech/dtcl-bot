"""Bộ não trong trận (M3): đọc chỉ số, mua/bán tướng, đưa tướng lên bàn, nhặt đồ, đi chợ.

`InGameBrain` được gắn vào `GameFlow.in_game_handler`. Mỗi nhịp nó làm **tối đa một thao tác**,
để nhịp sau đọc lại màn hình và kiểm tra thao tác vừa rồi có tác dụng không.

Thứ tự ưu tiên ở giai đoạn chuẩn bị: mở shop → bán khi hàng chờ đầy → mua → đưa tướng lên bàn
→ nhặt quả cầu. Khi đang giao tranh chỉ mua và nhặt quả cầu (game không cho xếp tướng lúc đó).
"""

from __future__ import annotations

import logging
import time
from collections import Counter
from pathlib import Path
from dataclasses import dataclass, field
from typing import Callable

import cv2
import numpy as np

from tftbot.core.executor import Executor
from tftbot.strategy.comps import STAGE_VI, Comp, CompPlanner, augment_decision, is_econ, stage_of
from tftbot.strategy.economy import decide_spend_why, roll_window
from tftbot.strategy.items import KIND_LINES, item_kind, plan_fallback, plan_item, unit_key
from tftbot.strategy.shop import Roster, pick_sell, plan_buys
from tftbot.strategy.streak import StreakTracker
from tftbot.strategy.traits import TraitTable
from tftbot.utils.config_loader import GameConfig, load_yaml
from tftbot.vision.game_reader import Champion, GameReader, GameState
from tftbot.vision.bench_ref import BenchRef
from tftbot.vision.item_bench import ItemBenchReader
from tftbot.vision.layout import Layout
from tftbot.vision.objects import CarouselScanner, CarouselUnit, MultiMatcher, OrbFinder
from tftbot.vision.screen_detector import Screen

log = logging.getLogger(__name__)
explain = logging.getLogger("tftbot.explain")  # nhật ký giải thích: vì sao bot làm vậy

# Thứ tự ô bàn cờ để đặt tướng (hàng, cột): hàng giữa trước, từ giữa ra hai bên.
HP_INTERVAL_S = 8.0  # đọc máu mỗi bấy nhiêu giây
HP_STALE_S = 20.0    # quá bấy nhiêu giây chưa đọc được máu thì chưa mở shop lại (shop che bảng máu)
HP_WAIT_S = 6.0      # mỗi vòng chờ tối đa bấy nhiêu giây với shop đóng để đọc máu
MAX_XP_PER_ROUND = 5  # mua XP tối đa bấy nhiêu lần mỗi vòng (đề phòng đọc cấp sai)
MAX_ORB_TAPS = 4      # bấm một quả cầu quá bấy nhiêu lần trong vòng mà vẫn còn thì bỏ qua (trận thử: >20 lần)
ROLL_MIN_S = 0.3        # sau khi bấm roll ít nhất bấy nhiêu giây mới roll tiếp (thẻ mới còn đang lật)
ROLL_SETTLE_MAX_S = 1.2  # shop sau roll chưa đọc đủ 5 tên thì chờ tối đa bấy nhiêu giây rồi mới roll tiếp
SELL_AFTER_BUY_S = 30.0  # tướng mua chưa tới bấy nhiêu giây thì "bán tướng không cần" chưa được bán
BUY_PAUSE_S = 3.0      # mua hụt thì tạm ngừng mua bấy nhiêu giây (hoặc tới khi vàng/hàng chờ đổi)
ORB_HOLD_S = 10.0     # mỗi vòng chuẩn bị để shop đóng tối đa bấy nhiêu giây cho việc nhặt cầu
ORB_SWEEP_MAX_S = 8.0  # một lượt nhặt (bấm quả này nối quả kia) dài tối đa bấy nhiêu giây rồi quay lại việc khác
ORB_SPEED_PX_S = 260.0  # linh thú chạy chừng bấy nhiêu px/giây (ở 1280 rộng): để biết chờ bao lâu thì bấm lại
ORB_WAIT_BASE_S = 0.8   # chờ thêm ngoài thời gian chạy (linh thú quay người, cầu nổ)
ORB_WAIT_MAX_S = 4.0
ORB_SHOP_TAP_WAIT_S = 0.6  # bấm lúc shop đang mở: cú bấm có thể chỉ làm đóng shop, xem lại sau bấy nhiêu giây
ORB_SAME_PX = 24      # cầu cách điểm vừa bấm dưới bấy nhiêu px (ở 1280 rộng) = vẫn là quả đó, chưa nhặt
ORB_PASS_PX = 16      # quả nằm cách đường chạy dưới bấy nhiêu px thì linh thú đi ngang qua là nhặt luôn
ORB_LOOK_SETTLE_S = 1.0  # hạ shop xong chờ bấy nhiêu giây (shop trượt xuống hết) rồi mới kết luận sân không có cầu
ORB_NEAR_UNIT_PX = 75  # cầu cách tướng của mình dưới bấy nhiêu px (ở 1280 rộng): bấm lệch ra, kẻo game mở bảng tướng
ORB_SHIFT_PX = 34
SHOP_PANEL_BOTTOM = 0.37  # bảng shop (khi mở) che từ mép trên tới bấy nhiêu phần chiều cao màn hình
LOOK_S = 3.0          # hạ shop nhìn quanh sân bấy nhiêu giây rồi mới mở lại
ITEM_RETRIES = 2      # gắn đồ hỏng: kiểm tra rồi gắn lại tối đa bấy nhiêu lần mỗi vòng trước khi thôi tới vòng sau
ITEM_RETRY_S = 1.0    # chờ bấy nhiêu giây (bệ đồ xếp lại) rồi gắn lại
HALF_MAX_FAILS = 2    # kéo mảnh 2 của món ghép dở hỏng bấy nhiêu lần thì bỏ món đó
HP_BLIND_ROUNDS = 3
HP_BLIND_LOSS = {3: 8, 4: 12}  # máu coi như mất mỗi vòng không đọc được, theo giai đoạn (từ 5: 15)
HP_RETRY_S = 1.0     # đang có số máu chưa xác nhận thì đọc lại sau bấy nhiêu giây
HP_BIG_DROP = 25      # máu tụt hơn bấy nhiêu so với số đang tin thì phải đọc ra giống nhau 3 lần mới nhận
  # từ giai đoạn 3, quá bấy nhiêu vòng không đọc được máu thì coi như máu thấp

PLACE_ORDER: list[tuple[int, int]] = [
    (r, c) for r in (1, 2, 0, 3) for c in (3, 2, 4, 1, 5, 0, 6)
]
# Ô neo (hàng, cột tính từ 0; hàng 0 gần địch) cho tướng không có vị trí riêng trong bài, theo hàng đứng.
LINE_ANCHOR = {"front": (0, 3), "melee": (0, 5), "back": (3, 3)}


@dataclass(frozen=True)
class ItemInfo:
    """Đồ thành phần: tên, ảnh mẫu, độ ưu tiên ở vòng đi chợ (nhỏ = ưu tiên)."""

    key: str
    name: str
    template: str
    priority: int


def load_items(path: str) -> list[ItemInfo]:
    """Nạp danh sách đồ thành phần từ `data/items.yaml`."""
    data = load_yaml(path)
    out = []
    for key, v in (data.get("components") or {}).items():
        out.append(ItemInfo(key, v.get("name", key), v.get("template", ""), int(v.get("priority", 9))))
    return out


@dataclass
class InGameBrain:
    """Xử lý các màn hình trong trận."""

    layout: Layout
    reader: GameReader
    cfg: GameConfig
    champions: dict[str, Champion]
    items: list[ItemInfo] = field(default_factory=list)
    clock: Callable[[], float] = time.monotonic
    orbs: OrbFinder | None = None
    carousel: CarouselScanner | None = None
    item_matcher: MultiMatcher | None = None

    roster: Roster = field(default_factory=Roster)
    last_state: GameState | None = None
    _last_open_shop: float = -1e9
    _last_orb: float = -1e9
    _orb_from: tuple[int, int] | None = None   # chỗ linh thú đang đứng (quả vừa nhặt)
    _orb_target: tuple[int, int] | None = None  # quả đang cho linh thú chạy tới
    _orb_target_at: float = 0.0
    _orb_target_wait: float = 0.0
    _orb_sweep_start: float | None = None      # đầu lượt nhặt (đo thời gian nhặt hết cầu)
    _orb_sweep_screen: Screen | None = None
    _orb_sweep_seen: int = 0
    _orb_picked: int = 0
    _look_at: float = -1e9
    _look_cleared: tuple[int, int] | None = None  # vòng đã thấy sân không còn cầu sau khi hạ shop
    _bought_at: dict[str, float] = field(default_factory=dict)  # tên tướng -> lúc mua gần nhất
    _rolled_at: float | None = None          # lúc bấm roll gần nhất
    _shop_before_roll: list = field(default_factory=list)
    _bought_since_roll: set[int] = field(default_factory=set)  # ô shop đã mua từ lần roll gần nhất
    next_tick_s: float | None = None  # nhịp kế tiếp nên tới sau bấy nhiêu giây (đang nhặt cầu: nhịp nhanh)
    _orb_round: tuple[int, int] | None = None
    _orb_taps: dict[tuple[int, int], int] = field(default_factory=dict)
    _orb_dead: set[tuple[int, int]] = field(default_factory=set)  # ô có quả cầu không nhặt được, bỏ tới hết trận
    _orb_suspect: set[tuple[int, int]] = field(default_factory=set)  # ô bấm đủ số lần ở vòng trước, chờ xem còn cầu không
    _orb_hold_until: float = -1e9   # chưa mở shop lại trước lúc này (đang nhặt cầu)
    _orb_hold_round: tuple[int, int] | None = None
    _orb_hold_start: float = 0.0
    _half_fails: int = 0
    _blocked_hexes: set[tuple[int, int]] = field(default_factory=set)
    _pending_place: tuple | None = None  # (ô bàn cờ, số tướng trên bàn lúc kéo, ô chờ nguồn, tên tướng)
    _last_round: tuple[int, int] | None = None
    # (vàng lúc bấm, sổ hàng chờ cũ, sổ số bản cũ, hàng chờ nhìn thấy lúc bấm, [(ô shop, tên), ...])
    _pending_buy: tuple | None = None
    _buy_blocked: bool = False
    _buy_blocked_round: tuple[int, int] | None = None
    _buy_blocked_at: float = 0.0
    _buy_blocked_view: tuple = ()
    _seen_logged: set[tuple] = field(default_factory=set)  # (vòng, tướng) đã ghi dòng "thấy tướng của bài nhưng chưa mua"
    _board_round: tuple[int, int] | None = None
    _board_est: int = 0  # số tướng trên bàn ước tính trong vòng hiện tại
    own_name: str | None = None  # tên mình trong trận, học từ nhãn trên đầu linh thú
    name_file: Path | None = None  # nơi lưu tên mình giữa các lần chạy (logs/, không commit)
    hp: int | None = None
    _last_hp_read: float = -1e9
    _hp_raw: int | None = None  # lần đọc máu gần nhất, chưa xác nhận
    _hp_raw_n: int = 0          # số lần liền đọc ra đúng _hp_raw
    streak: StreakTracker = field(default_factory=StreakTracker)  # chuỗi thắng/thua suy từ máu
    _hp_ok_at: float = -1e9     # lúc gần nhất đọc được số máu (bảng không bị che)
    _hp_round: tuple[int, int] | None = None  # vòng gần nhất đọc được máu
    _hp_wait: tuple[int, int] | None = None   # vòng đã chờ shop đóng để đọc máu
    _hp_wait_start: float = 0.0
    _max_level: int = 0
    _pending_spend: tuple[str, int, list] | None = None  # (buy_xp/roll, vàng lúc bấm, shop lúc bấm)
    _spend_blocked: dict[str, tuple[int, int] | None] = field(default_factory=dict)  # loại -> vòng bị chặn
    roll_done: set[str] = field(default_factory=set)  # cửa sổ roll (vd. "4-2") đã roll xong trận này
    planner: CompPlanner | None = None  # M5: chọn đội hình meta
    generic_augments: list[str] = field(default_factory=list)  # data/augments.yaml
    active: GameConfig | None = None    # cấu hình đang áp dụng (đã cộng tướng + hồ sơ kinh tế của bài)
    _active_key: tuple | None = None
    item_bench: ItemBenchReader | None = None  # M5: đọc bệ đồ
    bench_ref: BenchRef | None = None  # nhận ô hàng chờ có tướng bằng mẫu nền ô trống (không cần thanh máu)
    _occ_hits: dict[int, int] = field(default_factory=dict)  # ô -> số lần liền mẫu nền báo có tướng lạ
    recipes: dict[str, tuple[str, str]] = field(default_factory=dict)  # đồ hoàn chỉnh -> 2 mảnh
    board_names: dict[tuple[int, int], str] = field(default_factory=dict)  # ô bàn cờ -> tên tướng bot đặt
    given: dict[str, list[str]] = field(default_factory=dict)  # tướng -> đồ hoàn chỉnh đã ghép
    _item_half: tuple[str, str, tuple[int, int], str] | None = None  # (tướng, đồ, ô, mảnh còn thiếu)
    _pending_item: tuple[str, int, bool] | None = None  # (mảnh vừa kéo, số mảnh đó lúc kéo, là mảnh thứ 2)
    _items_blocked_round: tuple[int, int] | None = None
    _bench_items_logged: int = -1
    _item_fail_hex: dict[tuple[int, int], int] = field(default_factory=dict)  # ô -> số lần kéo đồ vào mà không lên
    _item_retry_round: tuple[int, int] | None = None
    _item_retries: int = 0
    _item_retry_at: float = -1e9
    _pending_pair: tuple | None = None  # (tướng, đồ, ô, mảnh a, mảnh b, số a trước, số b trước)
    _moved: set[str] = field(default_factory=set)  # tướng đã xếp lại vị trí trong vòng này
    _moved_round: tuple[int, int] | None = None
    _unknown_target: str | None = None
    _reclaim_round: tuple[int, int] | None = None
    _xp_round: tuple[int, int] | None = None
    _transition_round: tuple[int, int] | None = None
    _xp_buys: int = 0
    _full_units: set[str] = field(default_factory=set)  # tướng không nhận thêm món '?' trong vòng này
    _full_round: tuple[int, int] | None = None
    _unknown_rejects: set[str] = field(default_factory=set)  # tướng đã từ chối món '?' (tới khi bệ đổi)
    _unknown_bench_sig: tuple = ()                           # bệ đồ lúc bắt đầu đếm lần từ chối
    _aug_rerolled: set[int] = field(default_factory=set)  # thẻ lõi đã quay ở màn chọn lõi hiện tại
    _aug_seen: float = -1e9
    _econ_augments: int = 0  # số lõi cho vàng đã lấy trong trận  # tướng vừa nhận món '?'
    _swapped: set[tuple[int, int]] = field(default_factory=set)  # ô bàn cờ đã đổi tướng trong vòng này
    _swap_round: tuple[int, int] | None = None
    _board_full_round: tuple[int, int] | None = None  # vòng mà game báo bàn đã đủ quân
    _swap_sell: tuple | None = None  # (ô chờ, tướng lấp vừa bị thay, tướng lên, sao tướng lên, ô bàn, vòng)
    traits: TraitTable = field(default_factory=TraitTable)  # bảng hệ tộc (data/traits.yaml)
    _stage_logged: tuple | None = None   # (bài, giai đoạn, cấp) đã ghi đội hình mục tiêu vào nhật ký
    _traits_logged: tuple | str = ""     # dòng "hệ đang kích" và "vị trí" gần nhất đã ghi
    _look_round: tuple[int, int] | None = None  # vòng đã hạ shop nhìn quanh sân
    _units_logged: tuple[str, str] = ("", "")  # dòng "Quân: bàn ... | chờ ..." gần nhất đã ghi
    _missed_logged: set[tuple] = field(default_factory=set)  # (vòng, shop) đã ghi dòng "bỏ lỡ bản lên sao"
    _upgrade_tried: set[tuple] = field(default_factory=set)  # (vòng, tướng) đã thử mua bản lên sao lúc đang ngừng mua

    def __post_init__(self) -> None:
        if self.orbs is None:
            self.orbs = OrbFinder(self.layout)
        if self.carousel is None:
            self.carousel = CarouselScanner(self.layout)
        if self.item_matcher is None:
            self.item_matcher = MultiMatcher(scales=(1.0,))
        if self.bench_ref is None:
            self.bench_ref = BenchRef(self.layout)
        self.active = self.cfg

    @property
    def augment_names(self) -> list[str]:
        """Mọi tên lõi biết trước (để sửa lỗi OCR)."""
        names = list(self.generic_augments)
        if self.planner:
            for c in self.planner.comps:
                names += [a for a in c.augments if a not in names]
        return names

    @property
    def comp(self) -> Comp | None:
        """Đội hình đang theo (None nếu không dùng đội hình)."""
        return self.planner.current if self.planner else None

    def _refresh_active(self, st: GameState) -> GameConfig:
        """Cộng tướng của bài đang theo vào danh sách muốn mua và dùng hồ sơ kinh tế của bài."""
        if self.planner is not None:
            self.planner.update(st.round, self.roster.owned, st.shop, self.streak.streak)
        comp = self.comp
        # Vòng đọc không ra (chuyển cảnh) thì dùng vòng gần nhất. Trận thử 16: vòng '?' bị coi là giai đoạn 1, bot mua
        # Annie, Lux "giữ đầu trận" rồi 1–3 giây sau đọc ra vòng 3 và bán chính hai tướng đó.
        rnd = st.round or self._last_round
        stage = rnd[0] if rnd else 1
        level = st.level or self._max_level or 1
        key = (comp.key if comp else None, stage, level)
        if comp is not None:
            self._log_stage_board(st, comp, level)
        if key != self._active_key or self.active is None:
            self._active_key = key
            if comp is None:
                self.active = self.cfg
            else:
                wanted = list(dict.fromkeys(self.cfg.wanted + comp.wanted(stage, level)))
                eco = self.cfg.economy
                if comp.plan is not None:
                    # bài có lịch vận hành riêng (mốc cấp, lúc roll theo trang meta): dùng lịch đó
                    name = f"bài {comp.key}"
                    eco = eco.model_copy(update={"profiles": {**eco.profiles, name: comp.plan}, "profile": name})
                elif comp.profile in eco.profiles and comp.profile != eco.profile:
                    eco = eco.model_copy(update={"profile": comp.profile})
                key_units = [u.name for u in comp.units.values() if u.core or u.role == "carry"]
                log.info("Chủ lực của bài %s: %s", comp.name, ", ".join(key_units))  # bảng chấm đọc dòng này
                self.active = self.cfg.model_copy(update={"wanted": wanted, "economy": eco, "three_star": comp.star3,
                                                          "key_units": key_units})
        return self.active

    def _log_stage_board(self, st: GameState, comp: Comp, level: int) -> None:
        """Ghi đội hình mục tiêu của giai đoạn (đầu/giữa/cuối trận) và các hệ nó kích, mỗi lần đổi cấp."""
        key = (comp.key, stage_of(level), level)
        if key == self._stage_logged:
            return
        self._stage_logged = key
        board = comp.board_for(level)
        if not board:
            return
        explain.info(
            "[%s] Đội hình %s của bài %s ở cấp %d: %s | kích: %s", st.round_text, STAGE_VI[stage_of(level)],
            comp.name, level, ", ".join(board), self.traits.describe(board) if self.traits else "chưa có bảng hệ",
        )

    def _log_traits(self, st: GameState) -> None:
        """Ghi các hệ đang kích trên bàn (theo sổ tên bot đã đặt) mỗi khi thay đổi."""
        if not self.traits or not self.board_names:
            return
        names = [n for n in self.board_names.values() if n != "?"]
        front = [n for h, n in self.board_names.items() if h[0] <= 1 and n != "?"]
        back = [n for h, n in self.board_names.items() if h[0] >= 2 and n != "?"]
        wrong = [n for n in front if self._line(n) == "back"] + [n for n in back if self._line(n) != "back"]
        text = f"{len(names)} tướng: {self.traits.describe(names)}"
        where = f"hai hàng đầu: {', '.join(front) or '-'} | hai hàng sau: {', '.join(back) or '-'} | sai hàng {len(wrong)}"
        if (text, where) != self._traits_logged:
            self._traits_logged = (text, where)
            explain.info("[%s] Hệ đang kích trên bàn (%s)", st.round_text, text)
            explain.info("[%s] Vị trí trên bàn: %s%s", st.round_text, where,
                         f" ({', '.join(wrong)})" if wrong else "")

    def _tier(self, name: str | None, level: int) -> int:
        """Độ ưu tiên giữ tướng trên bàn: 3 = chủ lực / tướng chính của bài, 2 = tướng đội hình cuối hoặc đội hình của
        giai đoạn hiện tại, 1 = tướng của giai đoạn khác trong bài, 0 = tướng lấp ngoài bài."""
        comp = self.comp
        if comp is None or not name or name == "?":
            return 0
        if name in comp.units and (comp.units[name].core or comp.units[name].role == "carry"):
            return 3
        if name in comp.units or name in comp.board_for(level):
            return 2
        return 1 if name in comp.stage_units else 0

    # ---- vòng đời ------------------------------------------------------------------------

    def reset(self) -> None:
        """Gọi khi sang trận mới."""
        self.roster.reset()
        self._forget()
        self._blocked_hexes.clear()
        self._pending_place = None
        self._pending_buy = None
        self._buy_blocked = False
        self._pending_spend = None
        self._spend_blocked.clear()
        self.roll_done.clear()
        if self.planner is not None:
            self.planner.reset()
        self.board_names.clear()
        self.given.clear()
        self._item_half = None
        self._pending_pair = None
        self._pending_item = None
        self._items_blocked_round = None
        self._item_fail_hex.clear()
        self._item_retry_round, self._item_retries, self._item_retry_at = None, 0, -1e9
        self._bench_items_logged = -1
        self._swapped.clear()
        self._swap_sell = None
        self._board_full_round = None
        self._orb_dead.clear()
        self._orb_suspect.clear()
        self._orb_taps.clear()
        self._orb_round = None
        self._orb_hold_until = -1e9
        self._orb_hold_round = None
        self._orb_from = None
        self._bought_at.clear()
        self._rolled_at = None
        self._orb_target = None
        self._orb_sweep_start = None
        self._look_cleared = None
        self._stage_logged = None
        self._traits_logged = ""
        self._look_round = None
        self._missed_logged.clear()
        self._seen_logged.clear()
        self._units_logged = ("", "")
        self._upgrade_tried.clear()
        self._occ_hits.clear()
        if self.bench_ref is not None:
            self.bench_ref.reset()
        self._econ_augments = 0
        self._active_key = None
        self.active = self.cfg
        self._last_round = None
        self.last_state = None
        self._max_level = 0
        self._hp_raw = None
        self._hp_raw_n = 0
        self.streak.reset()
        self._hp_ok_at = -1e9
        self._hp_round = None
        self.hp = None  # giữ own_name: cùng tài khoản thì tên không đổi giữa các trận
        log.info("Bộ não: bắt đầu trận mới")

    def __call__(self, screen: Screen, image: np.ndarray, executor: Executor, layout: Layout) -> str:
        self.next_tick_s = None
        if screen not in (Screen.PLANNING, Screen.COMBAT):
            self._orb_target = self._orb_sweep_start = None  # rời sân (đi chợ, chọn lõi): lượt nhặt cầu dừng
        if screen is Screen.AUGMENT:
            return self._augment(image, executor)
        if screen is Screen.ITEM_PICK:
            if (pt := self._pt("buttons.item_pick_middle")) is None:
                return "wait"
            executor.tap(*pt, "chọn món đồ giữa", think=True)
            return "tap:buttons.item_pick_middle"
        if not self.cfg.enabled:
            return "wait"
        if screen is Screen.CAROUSEL:
            # Ở vòng đi chợ bảng người chơi luôn hiện (không có shop che): tranh thủ đọc máu.
            self._update_hp(
                GameState(round=self._last_round, shop_open=False, enemies=1), image, self.clock(), planning=True
            )
            return self._carousel(image, executor) if self.cfg.carousel else "wait"
        if screen in (Screen.PLANNING, Screen.COMBAT):
            return self._board_phase(screen, image, executor)
        return "wait"

    # ---- từng màn hình -------------------------------------------------------------------

    def _augment(self, image: np.ndarray, executor: Executor) -> str:
        """Đọc tên 3 lõi, chọn theo bài đang theo (M5); không đọc được thì chọn thẻ giữa."""
        titles: list[str | None] = []
        try:
            cards = [self.layout.ratio_to_point(p) for p in self.layout.raw("augment.cards")]
            if self.cfg.enabled:
                titles = self.reader.read_augments(image, self.augment_names)
        except (KeyError, AttributeError):
            cards = []
        if len(cards) == 3 and titles:
            now = self.clock()
            if now - self._aug_seen > 20:  # màn chọn lõi mới
                self._aug_rerolled = set()
            self._aug_seen = now
            kind, idx, why = augment_decision(
                titles, self.comp, self.augment_names, self._aug_rerolled, econ_taken=self._econ_augments
            )
            if kind == "reroll":
                try:
                    rx, ry = self.layout.ratio_to_point(self.layout.raw("augment.rerolls")[idx])
                except KeyError:
                    kind, idx = "pick", idx
                else:
                    self._aug_rerolled.add(idx)
                    explain.info("Lõi: %s", why)
                    executor.tap(rx, ry, f"quay lại thẻ lõi {idx + 1}", think=True)
                    return f"augment_reroll:{idx}"
                _, idx, why = augment_decision(
                    titles, self.comp, self.augment_names, {0, 1, 2}, econ_taken=self._econ_augments
                )
            x, y = cards[idx]
            if titles[idx] and is_econ(titles[idx]):
                self._econ_augments += 1
            explain.info("Chọn lõi %s", why)
            executor.tap(x, y, f"chọn lõi {titles[idx] or ''} (thẻ {idx + 1})", think=True)
            return f"augment:{idx}"
        try:
            x, y = self.layout.point("buttons.augment_middle")
        except KeyError:
            return "wait"
        executor.tap(x, y, "chọn lõi giữa", think=True)
        return "tap:buttons.augment_middle"

    def _board_phase(self, screen: Screen, image: np.ndarray, executor: Executor) -> str:
        if self._orb_sweep_start is not None and (act := self._orb_fast(screen, image, executor)) is not None:
            return act
        st = self.reader.read(image)
        self._track_round(st)
        if self.last_state is None or st.summary() != self.last_state.summary():
            # "sổ bàn": số tướng bot ghi là đã đặt lên bàn (thanh máu hay đếm thiếu khi bị che)
            log.info("Trạng thái: %s | sổ bàn %d", st.summary(), len(self.board_names))
        # Tên tướng trên bàn và hàng chờ theo sổ ghi của bot (bảng điều khiển hiện ảnh tướng từ dòng này)
        units = (", ".join(sorted(self.board_names.values())) or "-", ", ".join(n for n in self.roster.bench if n) or "-")
        if units != self._units_logged:
            self._units_logged = units
            log.info("Quân: bàn %s | chờ %s", *units)
        self.last_state = st
        # Cuối vòng chuẩn bị game ẩn mọi thanh máu vài giây: đọc ra bàn 0, hàng chờ trống. Đó là chuyển
        # cảnh, không phải bàn trống thật: không xóa sổ tên, không kéo thả gì (trận thử 7: tướng thành "?").
        transition = st.enemies == 0 and st.board_units == 0 and (self._board_est > 0 or bool(self.board_names))
        lost = sum(1 for i, occ in enumerate(st.bench[:9]) if not occ and self.roster.bench[i] is not None)
        home_planning = screen is Screen.PLANNING and st.enemies == 0 and not transition
        # Chuyển cảnh: không tin ảnh lúc này, kể cả mẫu nền ô trống. Trận thử 16: hai lần lúc hết giờ chuẩn bị đọc ra
        # "bàn 0 | chờ 0/9" (shop vẫn mở), bot tưởng bàn trống nên mua liền 3 tướng lấp khi hàng chờ thật đã 8/9.
        view = None if transition else self._bench_view(st, image)
        if transition:
            st.board_units = max(self._board_est, len(self.board_names))
        if view is not None:
            # Mẫu nền ô trống cho biết chắc ô nào có tướng, kể cả lúc thanh máu bị ẩn (giao tranh, chuyển cảnh).
            st.bench = view
            self.roster.sync(view)
        elif transition or lost >= 2:
            if transition and st.round != self._transition_round:
                self._transition_round = st.round
                log.info("Chuyển cảnh (thanh máu bị ẩn): tạm không kéo thả")
            st.bench = [n is not None for n in self.roster.bench]
        elif st.bench and st.enemies == 0:
            self.roster.sync(st.bench)
        elif st.bench:
            # Lúc giao tranh game ẩn thanh máu ở hàng chờ: dùng sổ ghi thay cho ảnh.
            st.bench = [n is not None for n in self.roster.bench]
        if home_planning:
            self._learn_bench_ref(st, image)
        # Cấp không bao giờ giảm trong một trận: đọc ra thấp hơn mức đã thấy là đọc nhầm.
        if st.level is None and self._max_level:
            st.level = self._max_level  # đọc không ra: dùng cấp cao nhất đã thấy
        if st.level is not None:
            if st.level < self._max_level:
                st.level = self._max_level
            self._max_level = st.level
        # Máu để suy chuỗi: lấy số đầu tiên đọc được của mỗi vòng, trừ lúc chuyển cảnh. Trận thử 11: chỉ lấy lúc
        # chuẩn bị không có địch thì không bao giờ có (shop mở che bảng), nên chuỗi không ghi lần nào.
        self._update_hp(st, image, now=self.clock(), planning=not transition)
        if st.round is not None and st.round != self._board_round:
            self._board_round, self._board_est = st.round, 0
        if st.enemies == 0 and not transition:
            self._board_est = max(self._board_est, st.board_units)
        cfg = self._refresh_active(st)
        self._prune_board_names()
        self._check_pending_buy(st)
        if not transition:
            self._check_pending_place(st, image)
        self._check_pending_spend(st)
        now = self.clock()
        # Có quân địch/quái trên bàn = đang giao tranh (kể cả khi shop mở che mất chữ Combat):
        # không kéo thả tướng, vì game không cho và thanh máu hàng chờ bị ẩn.
        planning = screen is Screen.PLANNING and st.enemies == 0 and not transition

        # Shop che bảng máu: lâu chưa đọc được máu thì để shop đóng thêm một lúc cho bot đọc đã.
        # Chưa biết tên mình thì cũng để shop đóng một lúc mỗi vòng cho bot học tên.
        hp_waiting = self.own_name is None or now - self._hp_ok_at >= HP_STALE_S or self._hp_pending()
        if hp_waiting:
            if self._hp_wait != st.round:
                self._hp_wait, self._hp_wait_start = st.round, now  # chờ tối đa một lần mỗi vòng
            hp_waiting = now - self._hp_wait_start < HP_WAIT_S
        if (not st.shop_open and planning and not hp_waiting and now >= self._orb_hold_until
                and now - self._last_open_shop >= self.cfg.open_shop_interval_s):
            if (pt := self._pt("buttons.open_shop")) is not None:
                self._last_open_shop = now
                executor.tap(*pt, "mở shop")
                return "open_shop"

        # Thấy tướng của bài trong shop là mua ngay, trước cả nhặt cầu (bấm cầu làm đóng shop, lỡ mất tướng).
        buys = plan_buys(st, self.roster, cfg, self.champions, self.roll_done, set(self.board_names.values()),
                         self.traits)
        if self._buy_blocked:
            # Mua hụt (thường vì hàng chờ đầy) thì tạm ngừng mua tới hết vòng, TRỪ bản thứ 3 của một tướng: game tự
            # gộp lên sao nên không cần ô trống. Mỗi tướng chỉ thử lại một lần mỗi vòng, kẻo bấm mãi khi sổ ghi sai.
            buys = [s for s in buys if self.roster.owned[st.shop[s]] % 3 == 2
                    and (st.round, st.shop[s]) not in self._upgrade_tried]
            self._upgrade_tried.update((st.round, st.shop[s]) for s in buys)
        buys = self._cap_bench(st, buys)
        urgent = [s for s in buys if st.shop[s] in cfg.wanted or self.roster.owned[st.shop[s]] % 3 == 2]
        self._note_missed_upgrades(st, buys)
        if urgent:
            return self._buy(urgent, st, executor)
        if planning and (act := self._make_room_and_buy(st, cfg, executor)) is not None:
            return act
        self._note_unbought(st, buys)

        # Mỗi vòng hạ shop một lần để nhìn cả sân (bảng shop che nửa trên sân: cầu rơi ở đó, bảng máu). Làm sau khi
        # đã mua tướng của bài; vòng đang phải roll gấp thì roll xong mới hạ.
        if not buys and not self._must_roll(st) and (act := self._look_around(st, executor, now)) is not None:
            return act

        # Nhặt cầu trước các việc khác: linh thú tự chạy trong lúc bot làm việc ở các nhịp sau.
        # Trận thử 13 (hạng 5): máu 15, đang roll cứu máu thì bot quay ra bấm mãi một quả cầu linh thú không tới
        # được (mỗi lần bấm lại đóng shop), hết giờ vẫn còn 46 vàng. Đang cần roll gấp thì roll trước, cầu để sau.
        # Chỉ nhặt ở sân nhà (cầu trên sân nhà là của mình); đang đánh ở sân khách thì không bấm.
        away = self._away(image)
        # Hàng chờ còn dưới 2 ô trống: bán trước tướng không dùng, kẻo cầu rơi ra tướng mà không có chỗ nhận.
        if (planning and self.cfg.pickup_orbs and not away and st.bench
                and sum(1 for b in st.bench[:9] if not b) < 2
                and (act := self._sell_unneeded(st, cfg, executor, for_orbs=True)) is not None):
            return act
        if self.cfg.pickup_orbs and not away and not self._must_roll(st):
            if (act := self._orb_step(screen, image, st, executor, now, planning)) is not None:
                return act
        elif self._orb_sweep_start is not None:
            self._end_sweep(now, planning, left=None)

        if planning and self._swap_sell is not None and (act := self._sell_swapped(st, cfg, executor)):
            return act

        if planning and self.cfg.sell_when_full and st.bench and all(st.bench):
            slot = pick_sell(self.roster, cfg, self.champions, st.bench_stars)
            if slot is not None and (act := self._sell(slot, executor)):
                return act

        if buys:
            return self._buy(buys, st, executor)

        # Đang roll: bàn đã đủ quân thì roll tiếp ngay, việc đổi tướng/đặt thêm để sau loạt roll (bàn thiếu quân thì đặt
        # tướng trước, kẻo hết giờ chuẩn bị mà tướng vẫn nằm hàng chờ).
        short = max(st.board_units, self._board_est, len(self.board_names)) < (st.level or 0)
        if planning and self.cfg.place_units and (short or not self._must_roll(st)) \
                and (act := self._place(st, executor)):
            return act

        # Đang phải roll gấp (cứu máu, cửa sổ roll): bán all in rồi roll ngay sau khi mua và đưa tướng lên bàn. Xếp
        # lại vị trí, đổi tướng, ghép đồ để sau khi roll xong. Trận thử 14 vòng 4-6 (máu 11): giữa các lần roll bot
        # chen phát đồ 4 lần liền, mỗi lần 1–3 giây, hết giờ vẫn còn vàng.
        if self._must_roll(st):
            # còn vàng thì roll trước; chỉ bán all in ngay khi hàng chờ sắp đầy (dưới 2 ô trống, không còn chỗ mua).
            # Hết vàng roll thì luồng thường bên dưới bán all in lấy vàng rồi roll tiếp.
            crowded = bool(st.bench) and sum(1 for b in st.bench if not b) < 2
            if planning and crowded and (act := self._all_in_sell(st, cfg, executor)):
                return act
            if (act := self._spend(st, executor)) is not None:
                return act

        if planning and self.cfg.place_units and (act := self._reposition(st, executor)):
            return act

        if planning and self.cfg.swap_upgrades and (act := self._upgrade(st, executor)):
            return act

        if planning and (act := self._sell_unneeded(st, cfg, executor)):
            return act

        if planning and self.cfg.combine_items and (act := self._reclaim_items(st, image, executor)):
            return act

        if planning and self.cfg.combine_items and (act := self._items(st, image, executor)):
            return act

        if planning and (act := self._all_in_sell(st, cfg, executor)):
            return act

        if (act := self._spend(st, executor)) is not None:
            return act

        if planning:
            self._log_traits(st)
        return "wait"

    # ---- nhặt cầu ------------------------------------------------------------------------

    def _away(self, image: np.ndarray) -> bool:
        """Đang đánh ở sân khách: cầu ở đó không phải của mình, không bấm."""
        return self.bench_ref is not None and bool(self.bench_ref.edges) and not self.bench_ref.at_home(image)

    def _orb_fast(self, screen: Screen, image: np.ndarray, executor: Executor) -> str | None:
        """Nhịp nhanh trong lúc đang nhặt cầu: chỉ dò cầu trên ảnh, không đọc chữ (vàng, cấp, shop, máu).

        Trận thử 16: mỗi nhịp đọc đủ mọi thứ mất ~1 giây và giữa hai lần bấm cầu cách 1,6–7 giây. Trong lượt nhặt
        shop đã đóng (bấm vào sân làm shop đóng) nên không có gì để mua; vị trí tướng lấy theo lần đọc gần nhất.
        Trả về None khi lượt nhặt kết thúc: nhịp này đọc đủ như thường."""
        now = self.clock()
        assert self._orb_sweep_start is not None
        planning = screen is Screen.PLANNING
        if screen is not self._orb_sweep_screen or now - self._orb_sweep_start > ORB_SWEEP_MAX_S or self._away(image):
            self._end_sweep(now, planning, left=None)
            return None
        last = self.last_state or GameState()
        lite = GameState(round=last.round, shop_open=False, bench=list(last.bench), enemies=last.enemies)
        lite.board_bars = list(last.board_bars)
        return self._orb_step(screen, image, lite, executor, now, planning and last.enemies == 0)

    def _orb_step(self, screen: Screen, image: np.ndarray, st: GameState, executor: Executor, now: float,
                  planning: bool) -> str | None:
        """Nhặt cầu kiểu nối chuyến: bấm một quả, nhìn mỗi nhịp nhanh; quả đó biến mất (đã nhặt) là bấm ngay quả
        kế gần nhất. Quá thời gian chạy mà quả vẫn còn thì bấm lại (tối đa MAX_ORB_TAPS lần mỗi vòng)."""
        assert self.orbs is not None
        k = self.layout.scale
        # Chỉ đặt lại bộ đếm khi đọc được vòng MỚI: số vòng hay đọc chập chờn "4-6" <-> "?" làm bộ đếm
        # bị xóa liên tục nên giới hạn số lần bấm không có tác dụng.
        if st.round is not None and st.round != self._orb_round:
            # quả cầu bấm đủ số lần ở vòng trước: nếu sang vòng mới vẫn còn nằm đó thì không tới được, bỏ hẳn
            # tới hết trận (đã nhặt được ở lần bấm cuối thì ô đó không bị bỏ, ngọc rơi lại chỗ cũ vẫn nhặt)
            self._orb_suspect = {c for c, n in self._orb_taps.items() if n >= MAX_ORB_TAPS}
            self._orb_round, self._orb_taps = st.round, {}
        seen = [f.center for f in self.orbs.find(image)]
        if st.shop_open:
            # bảng shop che phần trên sân: thứ "giống quả cầu" ở đó là hình vẽ trên thẻ tướng
            top = SHOP_PANEL_BOTTOM * self.layout.size[1]
            seen = [c for c in seen if c[1] >= top]
        cells = {(c[0] // 30, c[1] // 30) for c in seen}
        if seen or not st.shop_open:
            self._orb_dead |= self._orb_suspect & cells
            self._orb_suspect = set()
        found = [c for c in seen if (cl := (c[0] // 30, c[1] // 30)) not in self._orb_dead
                 and self._orb_taps.get(cl, 0) < MAX_ORB_TAPS]
        self._orb_sweep_seen = max(self._orb_sweep_seen, len(seen))

        def close(a: tuple[int, int], b: tuple[int, int], px: float) -> bool:
            return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 <= (px * k) ** 2

        tgt = self._orb_target
        if tgt is not None:
            still = any(close(c, tgt, ORB_SAME_PX) for c in seen)
            if still and now - self._orb_target_at < self._orb_target_wait:
                self.next_tick_s = self.cfg.orb_tick_s
                return "orb_watch"      # linh thú đang chạy tới: chỉ nhìn, không bấm (bấm chỗ khác là nó quay đầu)
            if not still:
                self._orb_picked += 1
                self._orb_from = tgt    # linh thú đang đứng ở chỗ quả vừa nhặt
            self._orb_target = None

        held_out = (planning and self._orb_hold_round == st.round and st.round is not None
                    and now - self._orb_hold_start > ORB_HOLD_S)
        if not found or held_out:
            if self._orb_sweep_start is not None:
                self._end_sweep(now, planning, left=len(found))
            elif (planning and not seen and not st.shop_open and st.round is not None
                  and self._look_round == st.round and self._look_cleared != st.round
                  and now - self._look_at >= ORB_LOOK_SETTLE_S):
                # Hạ shop nhìn quanh mà sân không có cầu: mở shop lại ngay, không chờ hết LOOK_S.
                self._look_cleared = st.round
                self._reopen_shop_now(now)
            return None
        if self._orb_sweep_start is None:
            if now - self._last_orb < self.cfg.orb_interval_s:
                return None
            self._orb_sweep_start, self._orb_sweep_screen = now, screen
            self._orb_sweep_seen, self._orb_picked = len(seen), 0
            explain.info("[%s] Thấy %d quả cầu trên sân: đi nhặt", st.round_text, len(seen))

        target, dist = self._next_orb(found)
        cell = (target[0] // 30, target[1] // 30)
        if st.shop_open:
            wait = ORB_SHOP_TAP_WAIT_S   # cú bấm này có thể chỉ làm đóng shop: không tính vào số lần bấm
        else:
            self._orb_taps[cell] = self._orb_taps.get(cell, 0) + 1  # bấm mãi không nhặt được thì bỏ qua
            wait = min(ORB_WAIT_MAX_S, ORB_WAIT_BASE_S + dist / (ORB_SPEED_PX_S * k))
        self._orb_target, self._orb_target_at, self._orb_target_wait = target, now, wait
        self._last_orb = now
        executor.tap(*self._orb_tap_point(target, st), f"nhặt quả cầu ({len(found)} quả)")
        if planning:
            # bấm vào sân làm shop đóng: để shop đóng trong lúc linh thú chạy, có giới hạn mỗi vòng
            if self._orb_hold_round != st.round:
                self._orb_hold_round, self._orb_hold_start = st.round, now
            self._orb_hold_until = now + wait + 0.5
        self.next_tick_s = self.cfg.orb_tick_s
        return "pickup_orb"

    def _next_orb(self, found: list[tuple[int, int]]) -> tuple[tuple[int, int], float]:
        """Quả nhặt kế tiếp: quả ít bị bấm nhất, gần linh thú nhất. Có quả khác nằm xa hơn trên cùng đường chạy thì
        bấm quả xa đó: linh thú chạy ngang qua quả gần và nhặt luôn. Trả về (điểm, quãng đường ước tính)."""
        k = self.layout.scale
        w, h = self.layout.size
        start = self._orb_from
        p = start or (round(w * 0.3), round(h * 0.7))  # chưa biết linh thú ở đâu: góc dưới trái sân nhà

        def taps(c: tuple[int, int]) -> int:
            return self._orb_taps.get((c[0] // 30, c[1] // 30), 0)

        def d2(a: tuple[int, int], b: tuple[int, int]) -> float:
            return float((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2)

        near = min(found, key=lambda c: (taps(c), d2(c, p)))
        best = near
        if start is not None:
            for u in found:
                if u == near or taps(u) > taps(near) or d2(u, p) <= d2(best, p):
                    continue
                vx, vy = u[0] - p[0], u[1] - p[1]
                L2 = float(vx * vx + vy * vy)
                t = ((near[0] - p[0]) * vx + (near[1] - p[1]) * vy) / L2
                if not 0 < t < 1:
                    continue
                px, py = p[0] + t * vx, p[1] + t * vy
                if (near[0] - px) ** 2 + (near[1] - py) ** 2 <= (ORB_PASS_PX * k) ** 2:
                    best = u
        dist = d2(best, start)**0.5 if start is not None else 300.0 * k
        return best, dist

    def _end_sweep(self, now: float, planning: bool, left: int | None) -> None:
        """Kết thúc lượt nhặt: ghi thời gian nhặt (bảng chấm đo) và mở shop lại ngay nếu đang chuẩn bị."""
        start, self._orb_sweep_start, self._orb_target = self._orb_sweep_start, None, None
        if start is None:
            return
        rnd = self.last_state.round_text if self.last_state is not None else "?"
        if left == 0:
            explain.info("[%s] Nhặt hết cầu sau %.1f giây (%d quả)", rnd, now - start, self._orb_picked)
        else:
            explain.info("[%s] Dừng nhặt cầu sau %.1f giây, đã nhặt %d quả%s", rnd, now - start, self._orb_picked,
                         f", còn {left} quả" if left else "")
        if planning:
            self._reopen_shop_now(now)

    def _reopen_shop_now(self, now: float) -> None:
        """Cho phép mở shop ở nhịp kế (không chờ hết thời gian giữ shop đóng), nhịp kế tới sớm."""
        self._orb_hold_until = now
        self._last_open_shop = min(self._last_open_shop, now - self.cfg.open_shop_interval_s)
        self.next_tick_s = self.cfg.orb_tick_s

    def _orb_tap_point(self, orb: tuple[int, int], st: GameState) -> tuple[int, int]:
        """Điểm bấm để nhặt quả cầu. Cầu nằm sát một tướng của mình (trên bàn hay hàng chờ) thì bấm lệch ra phía
        xa tướng: bấm trúng tướng thì game mở bảng thông tin tướng chứ linh thú không chạy tới."""
        k = self.layout.scale
        bodies = [(b.center[0], b.center[1] + 40 * k) for b in st.board_bars]
        try:
            slots = self.layout.raw("bench.slots")
            bodies += [self.layout.ratio_to_point(slots[i]) for i, occ in enumerate(st.bench) if occ and i < len(slots)]
        except KeyError:
            pass
        if not bodies:
            return orb
        bx, by = min(bodies, key=lambda p: (p[0] - orb[0]) ** 2 + (p[1] - orb[1]) ** 2)
        dx, dy = orb[0] - bx, orb[1] - by
        dist = (dx * dx + dy * dy) ** 0.5
        if dist >= ORB_NEAR_UNIT_PX * k:
            return orb
        if dist < 1:
            dx, dy, dist = 0.0, -1.0, 1.0
        w, h = self.layout.size
        x = min(max(orb[0] + dx / dist * ORB_SHIFT_PX * k, 0), w - 1)
        y = min(max(orb[1] + dy / dist * ORB_SHIFT_PX * k, 0), h - 1)
        return round(x), round(y)

    def _look_around(self, st: GameState, executor: Executor, now: float) -> str | None:
        """Hạ bảng shop một lần mỗi vòng: bảng shop che nửa trên sân nên cầu rơi ở đó và bảng máu không thấy được.

        Chạm vào nền sân (`look_tap` trong layout) thì game đóng shop; các nhịp sau bot thấy cả sân để nhặt cầu,
        đọc máu. Đang ở giai đoạn chuẩn bị thì shop tự mở lại sau `open_shop_interval_s`."""
        if not self.cfg.look_around or not st.shop_open or st.round is None or st.round == self._look_round:
            return None
        pt = self._pt("look_tap")
        if pt is None:
            return None
        self._look_round = st.round
        self._look_at = now
        self._last_open_shop = now - self.cfg.open_shop_interval_s + LOOK_S  # để shop đóng một lúc cho bot nhìn
        executor.tap(*pt, "hạ shop để nhìn quanh sân")
        explain.info("[%s] Hạ shop để nhìn quanh sân (cầu rơi, bảng máu)", st.round_text)
        return "look_around"

    def _sell_unneeded(self, st: GameState, cfg: GameConfig, executor: Executor, for_orbs: bool = False) -> str | None:
        """Bán tướng dự bị không còn dùng (từ giai đoạn 3, hoặc sớm hơn khi hàng chờ chật), khi bàn đã đủ quân.

        Thứ tự bán: tướng ngoài bài; tướng chỉ dùng ở cấp đã qua hay tướng giữ chỗ khi hàng chờ chật; tướng 2 sao ngoài
        bài nằm hàng chờ (từ giai đoạn 4 hay khi chật). Giữ: tướng chưa rõ tên, tướng săn 3 sao chưa đủ 9 bản, tướng của
        đội hình cuối và đội hình cấp hiện tại/cấp kế, cặp sắp lên sao, tướng vừa mua. `for_orbs`: hàng chờ còn dưới 2 ô
        trống mà sắp nhặt cầu (cầu có thể ra tướng, hàng chờ đầy thì không nhận được). Trận thử 14, 16: hàng chờ đầy."""
        level = st.level or 0
        rnd = st.round or self._last_round
        stage = rnd[0] if rnd else 1
        if not st.bench or not st.bench_stars:
            return None
        used = sum(1 for b in st.bench if b)
        crowded = used > self.cfg.bench_cap or for_orbs
        if stage < 3 and not crowded:
            return None
        if max(st.board_units, self._board_est, len(self.board_names)) < level:
            return None  # bàn còn thiếu quân: tướng ở hàng chờ sẽ được đưa lên
        comp = self.comp
        keep_now = (set(comp.units) | set(comp.board_for(level)) | set(comp.board_for(level + 1))) if comp else set()
        holds = self._holds(st) if crowded else set()
        on_board = set(self.board_names.values())
        now = self.clock()
        best: tuple[tuple, int, str] | None = None
        for i, name in enumerate(self.roster.bench):
            if name is None or name == "?" or i >= len(st.bench) or not st.bench[i]:
                continue
            star = st.bench_stars[i] if i < len(st.bench_stars) else None
            if star is None or star >= 3:
                continue
            if name in cfg.three_star and self.roster.owned[name] < 9:
                continue  # đang săn 3 sao
            if now - self._bought_at.get(name, -1e9) < SELL_AFTER_BUY_S:
                continue  # vừa mua: không bán ngay (mua rồi bán quay vòng là mất vàng)
            if star == 2:
                if name in keep_now or name in on_board or not (stage >= 4 or crowded):
                    continue
                rank, why = 2, f"{name} 2 sao ngoài bài nằm hàng chờ"
            else:
                if name in cfg.wanted and name not in holds:
                    continue
                if self.roster.owned[name] % 3 == 2 and stage < 5:
                    continue  # còn 1 bản nữa là lên 2 sao: giữ tới hết giai đoạn 4
                if comp is not None and name in comp.stage_units and name not in keep_now:
                    rank, why = 1, f"{name} chỉ dùng ở đội hình cấp đã qua"
                elif name in holds:
                    rank, why = 1, f"{name} là tướng giữ chỗ, hàng chờ chật"
                else:
                    rank, why = 0, f"{name} là tướng ngoài bài"
            cost = self.champions[name].cost if name in self.champions else 9
            key = (rank, self.roster.owned[name], cost)
            if best is None or key < best[0]:
                best = (key, i, why)
        if best is None:
            return None
        tail = "chừa chỗ cho cầu rơi" if for_orbs else "bán lấy vàng và chỗ trống"
        return self._sell(best[1], executor, f"tướng dự bị không dùng: {best[2]}, bàn đã đủ quân: {tail}")

    def _all_in_sell(self, st: GameState, cfg: GameConfig, executor: Executor) -> str | None:
        """Máu ở mức all in (`economy.allin_hp`): bán tướng dự bị 1 sao ở hàng chờ lấy vàng roll.

        Giữ lại: tướng 2 sao, tướng chưa rõ tên, tướng còn thiếu 1 bản là lên sao, tướng của bài chưa có trên bàn
        (chờ thay lên)."""
        hp = self._hp_for_rules(st)
        allin = cfg.economy.allin_hp
        if hp is None or hp <= 0 or hp > allin or not st.bench:
            return None
        if max(st.board_units, self._board_est, len(self.board_names)) < (st.level or 0):
            return None  # bàn còn thiếu quân: tướng ở hàng chờ phải lên bàn trước đã
        on_board = set(self.board_names.values())
        for i, name in enumerate(self.roster.bench):
            if name is None or i >= len(st.bench) or not st.bench[i]:
                continue
            star = st.bench_stars[i] if i < len(st.bench_stars) else None
            if star is None or star >= 2:
                continue  # chưa đọc được sao thì không bán (có thể là tướng 2 sao)
            if name == "?":
                continue  # chưa rõ tên: có thể là tướng của bài, không bán
            if name in cfg.three_star and self.roster.owned[name] < 9:
                continue  # đang săn 3 sao
            if self.roster.owned[name] % 3 == 2:
                continue
            if name in cfg.wanted and name not in on_board:
                continue
            return self._sell(i, executor, f"máu {hp} <= {allin}: bán tướng dự bị lấy vàng roll all in")
        return None

    def _learn_bench_ref(self, st: GameState, image: np.ndarray) -> None:
        """Học mẫu nền ô trống ở giai đoạn 1 (hàng chờ gần như trống, đang ở sân nhà): ô không có thanh máu
        và sổ ghi không có tướng."""
        if self.bench_ref is None or not st.round or st.round[0] != 1 or not st.bench:
            return
        empty = [i for i, occ in enumerate(st.bench[:9]) if not occ and self.roster.bench[i] is None]
        before = len(self.bench_ref.refs)
        self.bench_ref.learn(image, empty)
        if len(self.bench_ref.refs) != before:
            log.info("Hàng chờ: đã có mẫu nền ô trống cho %d/9 ô", len(self.bench_ref.refs))

    def _bench_view(self, st: GameState, image: np.ndarray) -> list[bool] | None:
        """Ô hàng chờ nào có tướng, theo mẫu nền ô trống (None nếu chưa có mẫu hoặc đang ở sân khách).

        Thanh máu vẫn là bằng chứng chắc nhất khi nó hiện: có thanh máu mà mẫu bảo trống thì mẫu của ô đó
        sai, bỏ mẫu. Mẫu báo có tướng ở ô mà sổ ghi đang trống và không có thanh máu thì phải thấy 2 lần liền
        mới tin (linh thú hay quả cầu đi ngang qua ô trống)."""
        ref = self.bench_ref
        if ref is None or not st.bench:
            return None
        occ = ref.occupied(image)
        if occ is None:
            return None
        out: list[bool] = []
        for i, bar in enumerate(st.bench[:9]):
            known = i < len(self.roster.bench) and self.roster.bench[i] is not None
            o = occ[i] if i < len(occ) else None
            if o is False and bar:
                log.info("Hàng chờ: mẫu nền ô %d sai (có thanh máu mà mẫu báo trống), bỏ mẫu", i + 1)
                ref.drop(i)
                o = None
            if o is None:
                o = bar if st.enemies == 0 else known
            elif o and not bar and not known:
                self._occ_hits[i] = self._occ_hits.get(i, 0) + 1
                o = self._occ_hits[i] >= 2
            if not o or bar or known:
                self._occ_hits.pop(i, None)
            out.append(bool(o))
        return out

    def _carousel(self, image: np.ndarray, executor: Executor) -> str:
        assert self.carousel is not None
        units = self.carousel.scan(image)
        if not units:
            return "wait"
        unit = self.choose_carousel_unit(image, units)
        executor.tap(*unit.target, f"đi chợ: chạy tới tướng mang {unit.item or 'đồ chưa rõ'}")
        return "carousel"

    # ---- thao tác chi tiết -----------------------------------------------------------------

    def _pt(self, key: str) -> tuple[int, int] | None:
        try:
            return self.layout.point(key)
        except KeyError:
            return None

    def _track_round(self, st: GameState) -> None:
        if st.round and self._last_round and st.round < self._last_round and st.round[0] == 1:
            self.reset()  # vòng quay lại 1-x: trận mới mà bot không thấy màn hình hết trận
        if st.round:
            self._last_round = st.round

    def _buy(self, slots: list[int], st: GameState, executor: Executor) -> str:
        """Bấm mua mọi ô shop trong `slots` ngay trong một nhịp (không đọc lại màn hình giữa các lần bấm).

        `plan_buys` đã tính đủ vàng và đủ chỗ hàng chờ cho cả danh sách. Nhịp sau `_check_pending_buy` kiểm tra
        từng ô: ô nào vẫn còn nguyên tên tướng là mua hụt."""
        gold = st.gold
        snapshot = (st.gold, list(self.roster.bench), Counter(self.roster.owned), list(st.bench))
        done: list[tuple[int, str]] = []
        for k, slot in enumerate(slots):
            name = st.shop[slot]
            assert name is not None
            pt = self.layout.ratio_to_point(self.layout.raw("shop.buy")[slot])
            executor.tap(*pt, f"mua {name} (ô {slot + 1}, còn {gold} vàng)", quick=k < len(slots) - 1)
            explain.info("[%s] Mua %s: %s", st.round_text, name, self._buy_reason(name, st))
            self._bought_at[name] = self.clock()
            self._bought_since_roll.add(slot)
            if name in (self.active or self.cfg).three_star and self.roster.owned[name] == 9:
                explain.info("[%s] Lên 3 sao %s (đủ 9 bản)", st.round_text, name)
            self.roster.bought(name, st.bench)
            if gold is not None and name in self.champions:
                gold -= self.champions[name].cost
            done.append((slot, name))
        self._pending_buy = (*snapshot, done)
        self._forget("shop.", "ocr_regions.gold")  # ô shop và vàng sắp đổi: nhịp sau đọc lại, không dùng kết quả nhớ
        return "buy:" + "+".join(n for _, n in done)

    def _forget(self, *prefixes: str) -> None:
        """Bảo bộ đọc màn hình bỏ kết quả OCR đã nhớ của các vùng sắp đổi (xem `GameReader.forget`)."""
        forget = getattr(self.reader, "forget", None)
        if forget is not None:
            forget(*prefixes)

    def _holds(self, st: GameState) -> set[str]:
        """Tướng "giữ chỗ": có trong danh sách muốn mua nhưng không thuộc đội hình cuối, cũng không thuộc đội hình của
        cấp hiện tại (tướng giữ đầu trận, tướng của cấp sau). Mua về chưa lên bàn được, chỉ nằm hàng chờ."""
        comp = self.comp
        if comp is None:
            return set()
        level = st.level or self._max_level or 1
        keep = set(comp.units) | set(comp.board_for(level))
        return {n for n in (self.active or self.cfg).wanted if n not in keep}

    def _cap_bench(self, st: GameState, buys: list[int]) -> list[int]:
        """Giữ hàng chờ gọn: tướng giữ chỗ chỉ mua khi hàng chờ còn ít nhất `bench_free_for_holds` ô trống, và tướng
        lấp/ngoài bài không mua khi hàng chờ đã có từ `bench_cap` tướng. Bản thứ 3 (gộp lên sao, không tốn ô) và tướng
        của đội hình cuối hay đội hình cấp hiện tại thì không bị chặn. Trận thử 16: tới 2-3 hàng chờ đã 9/9."""
        if not st.bench or not buys:
            return buys
        comp = self.comp
        level = st.level or self._max_level or 1
        core = (set(comp.units) | set(comp.board_for(level))) if comp else set(self.cfg.wanted)
        holds = self._holds(st)
        used = sum(1 for b in st.bench if b)
        out = []
        for s in buys:
            name = st.shop[s]
            if self.roster.owned[name] % 3 == 2 or name in core:
                out.append(s)
                used += 0 if self.roster.owned[name] % 3 == 2 else 1
                continue
            limit = 9 - self.cfg.bench_free_for_holds if name in holds else self.cfg.bench_cap
            if used >= limit:
                continue
            out.append(s)
            used += 1
        return out

    def _unit_value(self, name: str, level: int, extra: int = 0) -> float:
        """Tướng này đáng giữ tới đâu (càng cao càng đáng): săn 3 sao > đội hình cuối (tướng chính hơn) > đội hình cấp
        hiện tại > đội hình cấp kế > danh sách muốn mua > còn lại. Sắp lên sao (có 2 bản) cộng thêm. `extra`: số bản
        sắp mua thêm (tướng trong shop)."""
        comp = self.comp
        cfg = self.active or self.cfg
        n = self.roster.owned[name] + extra
        if name in cfg.three_star and n <= 9:
            v = 6.0
        elif comp is not None and name in comp.units:
            v = 5.0 if comp.units[name].core or comp.units[name].role == "carry" else 4.0
        elif comp is not None and name in comp.board_for(level):
            v = 3.0
        elif comp is not None and name in comp.board_for(level + 1):
            v = 2.0
        elif name in cfg.wanted:
            v = 1.0
        else:
            v = 0.0
        if n % 3 == 2:
            v += 1.5  # thêm 1 bản là lên sao
        return v

    def _make_room_and_buy(self, st: GameState, cfg: GameConfig, executor: Executor) -> str | None:
        """Shop có tướng của bài (đội hình cuối hoặc đội hình cấp hiện tại) mà hàng chờ không còn chỗ: bán ngay tướng
        kém nhất ở hàng chờ rồi mua luôn trong cùng nhịp. Chỉ bán tướng 1 sao đã rõ tên mà đáng giữ KÉM HƠN tướng định
        mua (`_unit_value`), kể cả tướng "còn cần" như tướng giữ chỗ hay tướng của cấp kế. Trận thử 17: đang roll cứu
        máu, hàng chờ 8/9 toàn tướng "còn cần", bot roll ngang qua Mel (chủ lực), Thresh, Galio... mà không mua."""
        comp = self.comp
        if comp is None or not st.shop_open or st.gold is None or not st.bench or self._buy_blocked:
            return None
        level = st.level or self._max_level or 1
        core = set(comp.units) | set(comp.board_for(level))
        free = sum(1 for b in st.bench if not b)
        if free > 1:
            return None
        cands = [i for i, n in enumerate(st.shop) if n in core and n in self.champions
                 and self.roster.owned[n] % 3 != 2 and self.champions[n].cost <= st.gold
                 and (n in cfg.three_star or self.roster.owned[n] < 3)]
        if not cands:
            return None
        target = max(cands, key=lambda i: self._unit_value(st.shop[i], level, 1))  # type: ignore[arg-type]
        want = st.shop[target]
        assert want is not None
        want_v = self._unit_value(want, level, 1)
        stars = st.bench_stars or []
        spare, spare_v = None, want_v
        for i, name in enumerate(self.roster.bench):
            if name is None or name == "?" or name == want or i >= len(st.bench) or not st.bench[i]:
                continue
            if (stars[i] if i < len(stars) else None) != 1:
                continue
            v = self._unit_value(name, level)
            if v < spare_v:
                spare, spare_v = i, v
        if spare is None:
            return None
        gone = self.roster.bench[spare]
        if self._sell(spare, executor, f"hàng chờ đầy mà shop có {want} của bài: bán {gone} (kém cần hơn) để mua ngay") is None:
            return None
        st.bench[spare] = False
        if st.gold is not None and gone in self.champions:
            st.gold += self.champions[gone].cost
        return "sell+" + self._buy([target], st, executor)

    def _note_unbought(self, st: GameState, buys: list[int]) -> None:
        """Shop có tướng của bài (đội hình cuối hoặc cấp hiện tại) mà nhịp này không mua: ghi một dòng kèm lý do, mỗi tướng
        một lần mỗi vòng, để đo được vì sao bot chậm mua."""
        comp = self.comp
        if comp is None or not st.shop_open or st.gold is None:
            return
        level = st.level or self._max_level or 1
        core = set(comp.units) | set(comp.board_for(level))
        picked = {st.shop[s] for s in buys}
        for name in dict.fromkeys(n for n in st.shop if n in core and n not in picked and n in self.champions):
            key = (st.round, name)
            if key in self._seen_logged or self.roster.owned[name] % 3 == 2:
                continue
            self._seen_logged.add(key)
            cost = self.champions[name].cost
            free = sum(1 for b in st.bench if not b) if st.bench else 0
            if st.gold < cost:
                why = f"thiếu vàng (có {st.gold}, cần {cost})"
            elif self._buy_blocked:
                why = "đang tạm ngừng mua vài giây sau lần mua hụt"
            elif free <= 1:
                why = "hàng chờ đầy và không có tướng thừa nào bán được để lấy chỗ"
            else:
                why = "luật giữ vàng (mốc lãi) chặn"
            explain.info("[%s] Thấy %s (tướng của bài) nhưng chưa mua: %s", st.round_text, name, why)

    def _note_missed_upgrades(self, st: GameState, buys: list[int]) -> None:
        """Shop có bản thứ 3 của một tướng (mua là lên sao) mà nhịp này không mua: ghi một dòng kèm lý do.

        Trận thử 14: roll 27 lần ở 4-5/4-6, hai lần thấy bản thứ 3 của Kayn mà không mua, trong log không có dấu vết
        nào. Bảng chấm đếm các dòng này (trừ lý do thiếu vàng)."""
        if not st.shop_open or st.gold is None:
            return
        picked = {st.shop[s] for s in buys}
        missed = [n for n in dict.fromkeys(st.shop) if n and n not in picked and n in self.champions
                  and self.roster.owned[n] % 3 == 2]
        key = (st.round, tuple(st.shop))
        if not missed or key in self._missed_logged:
            return
        self._missed_logged.add(key)
        for name in missed:
            cost = self.champions[name].cost
            if st.gold < cost:
                why = f"thiếu vàng (có {st.gold}, cần {cost})"
            elif self._buy_blocked:
                why = "đang tạm ngừng mua vì lần mua trước không ăn"
            else:
                why = f"đủ vàng ({st.gold}) nhưng bị luật giữ vàng chặn"
            explain.info("[%s] Bỏ lỡ bản lên sao %s (đã có %d bản): %s", st.round_text, name,
                         self.roster.owned[name], why)

    def _buy_reason(self, name: str, st: GameState | None = None) -> str:
        why = self._buy_reason_base(name, st)
        if name in (self.active or self.cfg).three_star:
            why += f" | săn 3 sao {name}: có {self.roster.owned[name] + 1}/9 bản"
        return why

    def _buy_reason_base(self, name: str, st: GameState | None = None) -> str:
        comp = self.comp
        n = self.roster.owned[name]
        if comp and name in comp.units:
            role = {"carry": "chủ lực", "tank": "đỡ đòn", "support": "hỗ trợ"}[comp.units[name].role]
            return f"tướng {role} của bài {comp.name}" + (f", đã có {n} bản" if n else "")
        if comp and name in comp.stage_units:
            stage = next(s for s in ("early", "mid", "late") if name in comp.stage_names(s))
            tr = ", ".join(self.traits.of(name)) if self.traits else ""
            return f"tướng đội hình {STAGE_VI[stage]} của bài {comp.name}" + (f" (hệ {tr})" if tr else "")
        if comp and name in comp.early:
            return f"tướng giữ đầu trận của bài {comp.name}"
        if name in self.cfg.wanted:
            return "nằm trong danh sách muốn mua"
        if n:
            return f"đã có {n} bản, mua để lên sao"
        if self.traits:
            board = [b for b in self.board_names.values() if b != "?"]
            before, after = self.traits.active(board), self.traits.active([*board, name])
            new = [f"{t} {b}" for t, b in after.items() if before.get(t) != b]
            if new:
                return "tướng lấp cho đủ quân, kích thêm " + ", ".join(new)
        return "tướng lấp cho đủ quân trên bàn"

    def _check_pending_buy(self, st: GameState) -> None:
        """Mua mà vàng không giảm và tướng vẫn nằm trong shop = mua hụt (thường vì hàng chờ đầy).

        Khi đó hoàn lại sổ ghi và tạm ngừng mua tới khi hàng chờ có chỗ trống hoặc sang vòng mới,
        để không bấm mãi vào một ô shop."""
        # Chỉ mở lại khi sang vòng mới (hoặc sau khi bot tự bán/đưa tướng lên bàn, xem _sell/_place):
        # hàng chờ "trông trống" không đáng tin vì lúc đánh sân khách thanh máu hàng chờ bị ẩn.
        # Tạm ngừng mua chỉ vài giây (hoặc tới khi vàng/hàng chờ đổi, hoặc sang vòng mới), không cả vòng. Trận thử 16:
        # 5 lần ngừng mua cả vòng, tướng của bài như Renekton, Lillia nằm trong shop 24–25 giây mới được mua.
        if self._buy_blocked:
            gold0, free0 = self._buy_blocked_view or (st.gold, 0)
            free = sum(1 for b in st.bench if not b) if st.bench else 0
            changed = st.gold != gold0 or free > free0   # vàng đổi hoặc hàng chờ có thêm chỗ trống
            if (st.round is not None and st.round != self._buy_blocked_round) or changed \
                    or self.clock() - self._buy_blocked_at >= BUY_PAUSE_S:
                self._buy_blocked = False
        if self._pending_buy is None:
            return
        gold, bench, owned, occupied, done = self._pending_buy
        self._pending_buy = None
        if st.gold is None or gold is None or not st.shop_open:
            return
        failed = [(slot, name) for slot, name in done if slot < len(st.shop) and st.shop[slot] == name]
        if not failed:
            return
        if st.gold >= gold:
            failed = list(done)  # vàng không giảm: không lần mua nào ăn
        elif len(failed) == len(done):
            return  # vàng có giảm mà ô nào cũng còn tên: đọc chưa kịp đổi, coi như đã mua
        log.info("Mua %s không được (%s): tạm ngừng mua", ", ".join(n for _, n in failed),
                 "vàng không giảm" if st.gold >= gold else "tướng vẫn còn trong shop")
        # trả sổ về lúc trước khi mua rồi ghi lại các lần mua ăn
        self.roster.bench = bench
        self.roster.owned.clear()
        self.roster.owned.update(owned)
        for slot, name in done:
            if (slot, name) not in failed:
                self.roster.bought(name, occupied)
        self._buy_blocked = True
        self._buy_blocked_round = st.round
        self._buy_blocked_at = self.clock()
        self._buy_blocked_view = (st.gold, sum(1 for n in self.roster.bench if n is None))

    def _update_hp(self, st: GameState, image: np.ndarray, now: float, planning: bool = False) -> None:
        """Đọc máu của mình, thưa thôi (mỗi lần OCR cả bảng mất ~1 giây). Shop mở thì bảng bị che.

        `planning`: đang vòng chuẩn bị (chưa giao tranh), số máu là máu đầu vòng, dùng để suy chuỗi."""
        stale = now - self._hp_ok_at >= HP_STALE_S
        # Trận thử 12: mỗi vòng chỉ đọc được 1 lần (shop đóng vài giây), mà số máu phải đọc ra giống nhau 2–3
        # lần mới được nhận, nên từ 3-5 trở đi không lần nào được nhận và bot chết với 31 vàng. Đang có số
        # chưa xác nhận thì đọc lại ngay nhịp sau, không chờ 8 giây.
        interval = HP_RETRY_S if self._hp_pending() else HP_INTERVAL_S
        if now - self._last_hp_read < interval and not (stale and not st.shop_open):
            st.hp = self._hp_for_rules(st)
            return
        if self.own_name is None:
            # Nhãn tên trên linh thú không bị shop che. Chỉ học lúc không có quân địch (đang ở
            # bàn nhà), vì lúc đánh sân khách có cả linh thú đối thủ.
            if st.enemies == 0 and not st.shop_open:  # cần bảng người chơi (shop mở thì bị che)
                self._last_hp_read = now
                self.own_name = self.reader.find_own_name(image)
                if self.own_name:
                    log.info("Tên mình trong trận: %s", self.own_name)
                    self._save_name()
        elif not st.shop_open:  # shop mở thì che bảng người chơi
            self._last_hp_read = now
            hp = self.reader.read_hp(image, self.own_name)
            # OCR đôi khi đọc sót một chữ số (thấy thật: 100 thành 10 rồi 1, làm bot tưởng sắp chết
            # và roll cứu máu). Chỉ nhận số máu khi hai lần đọc được (bỏ qua lần bảng bị che) ra
            # cùng một số.
            if hp is not None:
                self._hp_ok_at, self._hp_round = now, st.round
                self._hp_raw_n = self._hp_raw_n + 1 if hp == self._hp_raw else 1
                self._hp_raw = hp
                # Trận thử 9: đọc nhầm máu 32 thành 6. Tụt mạnh bất thường thì cần đọc ra 3 lần như nhau.
                need = 3 if self.hp is not None and self.hp - hp > HP_BIG_DROP else 2
                if self._hp_raw_n >= need and hp != self.hp:
                    log.info("Máu: %s", hp)
                    self.hp = hp
                if planning and self._hp_raw_n >= need and self.hp == hp:
                    if (res := self.streak.observe(st.round, hp)) is not None:
                        explain.info("[%s] Vòng trước %s: %s", st.round_text, "thắng" if res == "win" else "thua", self.streak.text)
        st.hp = self._hp_for_rules(st)

    def _hp_pending(self) -> bool:
        """Vừa đọc được một số máu khác số đang tin mà chưa đủ lần đọc để xác nhận."""
        return self._hp_raw is not None and self._hp_raw != self.hp

    def _save_name(self) -> None:
        if self.name_file is None or not self.own_name:
            return
        try:
            self.name_file.parent.mkdir(parents=True, exist_ok=True)
            self.name_file.write_text(self.own_name, encoding="utf-8")
        except OSError as exc:
            log.warning("Không lưu được tên mình: %s", exc)

    def load_name(self) -> None:
        """Tên mình trong trận: `game.player_name` trong cấu hình nếu có; không thì tên đã lưu từ trận trước
        (linh thú hay chạy đi nhặt cầu nên khó học lại). Bản cũ lưu ở logs/instance<N>/own_name.txt nên
        cũng tìm ở đó (trận thử 10: đổi chỗ lưu làm bot mù máu cả trận)."""
        if self.cfg.player_name:
            self.own_name = self.cfg.player_name.strip()
            log.info("Dùng tên mình trong cấu hình: %s", self.own_name)
            return
        if self.name_file is None:
            return
        files = [self.name_file] + sorted(self.name_file.parent.glob("instance*/own_name.txt"))
        for f in files:
            if not f.exists():
                continue
            name = f.read_text(encoding="utf-8").strip()
            if name:
                self.own_name = name
                log.info("Dùng tên mình đã lưu (%s): %s", f.name if f == self.name_file else f, name)
                if f != self.name_file:
                    self._save_name()
                return

    def _hp_for_rules(self, st: GameState) -> int | None:
        """Máu dùng cho luật kinh tế. Trận thử 3: shop che bảng máu suốt giai đoạn 3–4, bot ôm 60 vàng
        mà chết. Từ giai đoạn 4, nếu đã nhiều vòng không đọc được máu thì coi như máu thấp để còn roll."""
        if st.round and st.round[0] >= 3:
            last = self._hp_round or (3, 1)
            blind = (st.round[0] - last[0]) * 7 + st.round[1] - last[1]
            if blind >= HP_BLIND_ROUNDS:
                low = self.cfg.economy.low_hp
                if self.hp is None:
                    return low
                # Không đọc được thì tính theo hướng xấu: mỗi vòng mù coi như thua một trận (trận thử 12:
                # máu thật tụt tới 0 mà bot vẫn tưởng còn 45 nên giữ 30 vàng).
                return max(1, min(low, self.hp - blind * HP_BLIND_LOSS.get(st.round[0], 15)))
        return self.hp

    def _must_roll(self, st: GameState) -> bool:
        """Luật kinh tế đang bảo roll ngay (cứu máu hoặc đang trong cửa sổ roll) và nút roll bấm được."""
        if not st.shop_open:
            return False
        eco = (self.active or self.cfg).economy
        decided = decide_spend_why(st, eco, self.roll_done, self._reroll_hunting(st), self.streak.streak)
        if decided is None or decided[0] != "roll":
            return False
        blocked = self._spend_blocked.get("roll", ())
        return not (blocked != () and blocked == st.round)

    def _spend(self, st: GameState, executor: Executor) -> str | None:
        """Mua XP hoặc roll theo luật kinh tế (M4)."""
        eco = (self.active or self.cfg).economy
        decided = decide_spend_why(st, eco, self.roll_done, self._reroll_hunting(st), self.streak.streak)
        if decided is None:
            return None
        kind, why = decided
        blocked_round = self._spend_blocked.get(kind, ())
        if blocked_round != () and blocked_round == st.round:
            return None
        self._spend_blocked.pop(kind, None)
        if kind == "buy_xp":
            if st.round != self._xp_round:
                self._xp_round, self._xp_buys = st.round, 0
            if self._xp_buys >= MAX_XP_PER_ROUND:
                return None  # trận thử 7: đọc cấp kẹt ở 7 nên bấm XP 15 lần liền
            self._xp_buys += 1
        if kind == "roll" and not self._roll_settled(st):
            self.next_tick_s = 0.15  # shop chưa đọc rõ sau lần roll trước: đọc lại ngay, chưa roll
            return "roll_wait"
        key = "buttons.buy_xp" if kind == "buy_xp" else "buttons.reroll"
        pt = self._pt(key)
        if pt is None:
            return None
        label = "mua XP" if kind == "buy_xp" else "roll"
        # sau roll chỉ nghỉ ngắn: nhịp sau đọc shop mới và mua luôn (người dùng: roll và quét phải thật nhanh)
        executor.tap(*pt, f"{label} (vàng {st.gold}, cấp {st.level}, vòng {st.round_text})", quick=kind == "roll")
        explain.info("[%s] %s: %s", st.round_text, label, why)
        assert st.gold is not None
        self._pending_spend = (kind, st.gold, list(st.shop))
        self._forget("shop.", "ocr_regions.")  # vàng, cấp, XP, shop sắp đổi: nhịp sau đọc lại từ đầu
        if kind == "roll":
            self._rolled_at, self._shop_before_roll, self._bought_since_roll = self.clock(), list(st.shop), set()
        return kind

    def _roll_settled(self, st: GameState) -> bool:
        """Shop sau lần roll trước đã đọc rõ chưa, để không roll ngang qua tướng cần (trận thử 17).

        Đọc ngay lúc thẻ mới còn lật thì ô ra trống hoặc vẫn là thẻ cũ: bot tưởng không có gì để mua và roll tiếp.
        Chỉ roll tiếp khi shop đã đổi so với trước lần roll và mọi ô chưa mua đều đọc ra tên, hoặc đã chờ đủ lâu."""
        if self._rolled_at is None:
            return True
        dt = self.clock() - self._rolled_at
        if dt < ROLL_MIN_S:
            return False
        unread = [i for i, n in enumerate(st.shop) if n is None and i not in self._bought_since_roll]
        changed = list(st.shop) != self._shop_before_roll
        return (changed and not unread) or dt >= ROLL_SETTLE_MAX_S

    def _check_pending_spend(self, st: GameState) -> None:
        """Bấm mua XP/roll mà vàng không giảm thì tạm ngừng loại đó tới hết vòng (tránh bấm mãi)."""
        if self._pending_spend is None:
            return
        kind, gold, shop = self._pending_spend
        self._pending_spend = None
        # Trận thử 11: có lượt roll miễn phí (lõi, phần thưởng) nên vàng không giảm mà shop vẫn đổi; coi là
        # bấm hỏng thì bot ngừng roll cả vòng và chết với 50 vàng. Roll ăn nếu vàng giảm HOẶC shop đổi.
        shop_changed = kind == "roll" and st.shop_open and any(st.shop) and list(st.shop) != shop
        if st.gold is not None and st.gold >= gold and not shop_changed:
            log.info("Bấm %s mà vàng không giảm: tạm ngừng tới vòng sau", kind)
            self._spend_blocked[kind] = st.round
            return
        eco = (self.active or self.cfg).economy
        win = roll_window(st.round, eco, self.roll_done, st.hp)
        if kind == "roll" and win is not None and st.gold is not None and st.gold - eco.roll_cost < win.floor:
            self.roll_done.add(win.key)
            log.info("Đã roll xuống %s vàng (cửa sổ roll %s): xong, không roll xuống nữa trận này", st.gold, win.key)

    def _bench_has_room(self, st: GameState) -> bool:
        return st.enemies == 0 and bool(st.bench) and not all(st.bench)

    def _sell_swapped(self, st: GameState, cfg: GameConfig, executor: Executor) -> str | None:
        """Bán tướng lấp 1 sao vừa bị tướng tốt hơn thay xuống hàng chờ (lấy lại vàng và chỗ trống).

        Kiểm tra trước khi bán: ô đó phải có tướng; nếu tướng đưa lên là 2 sao mà ô vẫn hiện 2 sao thì cú
        đổi chỗ đã trượt, khi đó trả sổ ghi về như cũ và không bán (kẻo bán nhầm tướng tốt)."""
        assert self._swap_sell is not None
        slot, out_name, incoming, inc_star, hex_, rnd = self._swap_sell
        self._swap_sell = None
        if rnd != st.round or self.roster.bench[slot] != out_name or slot >= len(st.bench) or not st.bench[slot]:
            return None
        star = st.bench_stars[slot] if slot < len(st.bench_stars) else None
        if inc_star >= 2 and (star or 0) >= 2:
            log.info("Đổi %s lên bàn không ăn (ô chờ %d vẫn 2 sao): không bán", incoming, slot + 1)
            self.roster.bench[slot] = incoming
            self.board_names[hex_] = out_name
            return None
        if out_name in cfg.wanted or (star or 1) >= 2:
            return None
        return self._sell(slot, executor, f"tướng lấp vừa được {incoming} thay trên bàn")

    def _sell(self, slot: int, executor: Executor, why: str | None = None) -> str | None:
        drop = self._pt("sell_drop")
        if drop is None:
            return None
        src = self.layout.ratio_to_point(self.layout.raw("bench.slots")[slot])
        executor.drag(*src, *drop, f"bán {self.roster.bench[slot]} (ô chờ {slot + 1})")
        comp = self.comp
        explain.info(
            "Bán %s: %s", self.roster.bench[slot],
            why or ("hàng chờ đầy, tướng chưa rõ tên, đọc rõ là 1 sao (không còn tướng nào khác để bán)"
                    if self.roster.bench[slot] == "?" else
                    "hàng chờ đầy, tướng này " + (f"không thuộc bài {comp.name}" if comp else "ít bản nhất")),
        )
        self.roster.sold(slot)
        self._buy_blocked = False  # vừa có chỗ trống thật
        return f"sell:{slot}"

    def _team_full_toast(self, image: np.ndarray) -> bool:
        read = getattr(self.reader, "read_toast", None)
        if read is None:
            return False
        text = read(image).lower()
        return "exceed" in text or "team size" in text

    def _check_pending_place(self, st: GameState, image: np.ndarray | None = None) -> None:
        if self._pending_place is None:
            return
        hex_, before, slot, name = self._pending_place
        self._pending_place = None
        # Bài kiểm tra đọc màn hình (trận 11): thanh máu trên bàn hay bị che hoặc chồng nhau nên đếm thiếu 1–2
        # tướng; chỉ dựa vào "số tướng trên bàn không tăng" thì lần đặt ăn cũng bị coi là hỏng, bot đặt tiếp
        # tới khi game báo quá số quân (45 lần kéo một trận). Thanh máu ở ô chờ nguồn thì không báo nhầm: còn
        # thanh máu ở đó nghĩa là tướng chưa đi. Chỉ coi là hỏng khi cả hai cùng nói vậy.
        still_there = st.enemies == 0 and slot < len(st.bench) and st.bench[slot]
        if image is not None and self._team_full_toast(image):
            # Game báo "You can't exceed the maximum team size": bàn đã đủ quân, tướng vừa kéo vẫn ở hàng chờ.
            log.info("Game báo bàn đã đủ quân: thôi đặt tướng trong vòng này (sổ bàn %d)", len(self.board_names) - 1)
            self.board_names.pop(hex_, None)
            self._blocked_hexes.discard(hex_)
            if name:
                self.roster.bench[slot] = name
            self._board_full_round = st.round or self._board_round
            self._board_est = max(self._board_est - 1, st.board_units, st.level or 0)
            return
        if st.board_units <= before and still_there:
            log.info("Đặt tướng lên ô %s không ăn (bàn vẫn %d tướng, ô chờ %d còn tướng)", hex_, st.board_units, slot + 1)
            self._blocked_hexes.add(hex_)
            self.board_names.pop(hex_, None)
            self._board_est = max(before, st.board_units)
            if name:
                self.roster.bench[slot] = name  # tướng vẫn ở hàng chờ: giữ tên, không để thành '?'

    def _place(self, st: GameState, executor: Executor) -> str | None:
        level = st.level or 0
        # Thanh máu hay bị che nên số tướng đếm được lúc lên lúc xuống; dùng số lớn nhất trong
        # vòng này cộng số lần đã kéo, để không kéo đè lên ô có tướng (game sẽ đổi chỗ hai tướng).
        # Bot không tự rút tướng khỏi bàn, nên số tướng bot đã đặt thành công cũng là số tối thiểu trên bàn
        # (trận thử: thanh máu bị che, bot kéo 10 lần liền ở cấp 7).
        if not st.bench or max(st.board_units, self._board_est, len(self.board_names)) >= level:
            return None
        if self._board_full_round is not None and self._board_full_round == (st.round or self._board_round):
            return None  # game vừa báo bàn đã đủ quân
        try:
            hexes = self.layout.raw("board.hexes")
        except KeyError:
            return None
        pick = self._pick_place(st)
        if pick is None:
            return None
        slot, target = pick
        r, c = target
        src = self.layout.ratio_to_point(self.layout.raw("bench.slots")[slot])
        dst = self.layout.ratio_to_point(hexes[r][c])
        executor.drag(*src, *dst, f"đưa tướng ô chờ {slot + 1} lên bàn (hàng {r + 1}, cột {c + 1})")
        self._blocked_hexes.add(target)  # ô này giờ đã có tướng
        name = self.roster.bench[slot]
        if name:
            self.board_names[target] = name
        self._pending_place = (target, st.board_units, slot, name)
        self._board_est = max(st.board_units, self._board_est) + 1
        self.roster.moved_to_board(slot)
        self._buy_blocked = False  # vừa có chỗ trống thật
        return f"place:{slot}->{r},{c}"

    def _reroll_hunting(self, st: GameState) -> str | None:
        """Bài reroll (có `requires`) đang săn 3 sao: có từ 3 tới 8 bản một tướng chính, hoặc đã tới 3-5."""
        comp = self.comp
        if comp is None or not comp.requires:
            return None
        for name in comp.star3 or comp.core:
            n = self.roster.owned[name]
            if 3 <= n < 9:
                return f"{n} bản {name}"
        if st.round and st.round >= (3, 5):
            return "đã tới 3-5"
        return None

    def _prune_board_names(self) -> None:
        """Đủ 3 bản thì game gộp thành 1 tướng: bỏ các ô thừa trong sổ bàn cờ, để số tướng tối thiểu trên
        bàn không bị đếm dư (đếm dư thì bot tưởng bàn đã đủ người và không đưa tướng lên nữa)."""
        for name in {n for n in self.board_names.values() if n != "?"}:
            owned = self.roster.owned[name]
            if not owned:
                continue
            units = owned // 9 + (owned // 3) % 3 + owned % 3  # số tướng thật (3 sao, 2 sao, 1 sao)
            on_bench = sum(1 for n in self.roster.bench if n == name)
            hexes = [h for h, n in self.board_names.items() if n == name]
            extra = len(hexes) - max(units - on_bench, 1)
            for h in sorted(hexes, key=lambda h: len(self.given.get(name, [])))[:max(extra, 0)]:
                del self.board_names[h]
                self._blocked_hexes.discard(h)

    def _pick_place(self, st: GameState) -> tuple[int, tuple[int, int]] | None:
        """(ô hàng chờ, ô bàn cờ) cho tướng nên lên bàn tiếp theo.

        Chọn tướng: đội hình của giai đoạn hiện tại (đầu/giữa/cuối trận theo cấp) trước, rồi tướng đội hình cuối,
        rồi tướng của giai đoạn khác trong bài, rồi tướng lấp kích thêm nhiều hệ nhất với các tướng đang đứng trên
        bàn; bản trùng tên với tướng đã ở trên bàn xếp sau cùng (không thêm hệ nào).
        Chọn ô: vị trí `pos` của bài nếu có, không thì theo hàng đứng của tướng (xem `_target_hex`)."""
        occupied = [i for i, occ in enumerate(st.bench) if occ]
        if not occupied:
            return None
        free = [h for h in PLACE_ORDER if h not in self._blocked_hexes]
        if not free:
            return None
        comp = self.comp
        level = st.level or self._max_level or 1
        stage_board = comp.board_for(level) if comp else []
        on_board = [n for n in self.board_names.values() if n != "?"]

        def rank(i: int) -> tuple[int, float, int]:
            name = self.roster.bench[i] if i < len(self.roster.bench) else None
            if name is None or name == "?":
                return (4, 0.0, i)
            if name in on_board:
                return (5, 0.0, i)
            if self._tier(name, level) >= 3:
                return (0, -1.0, i)  # chủ lực / tướng chính của bài lên bàn trước tiên
            if name in stage_board:
                return (0, float(stage_board.index(name)), i)
            if comp is not None and name in comp.units:
                return (1, 0.0, i)
            if comp is not None and name in comp.stage_units:
                return (2, 0.0, i)
            return (3, -self.traits.gain(on_board, name) if self.traits else 0.0, i)

        slot = min(occupied, key=rank)
        name = self.roster.bench[slot] if slot < len(self.roster.bench) else None
        return slot, self._target_hex(name, free)

    def _pos(self, name: str | None) -> tuple[int, int] | None:
        """Ô [hàng, cột] của tướng trong đội hình cuối, nếu lúc này nên đứng đúng ô đó.

        Vị trí của trang meta là của đội hình cuối (cấp 8+). Đầu/giữa trận, tướng có ô cuối trái với vai thật của
        nó (vd. Classical Thresh: Nasus đứng hàng 3 cạnh Vladimir khi đủ đội, nhưng ở cấp 4 Nasus là tướng đỡ đòn
        chính) thì xếp theo vai; tướng có ô cuối hợp vai thì đứng luôn ô cuối để khỏi phải dời về sau."""
        comp = self.comp
        u = comp.units.get(name) if comp is not None and name else None
        if u is None or u.pos is None:
            return None
        if self._max_level >= 8 or not self.traits or name == "?":
            return u.pos
        if (u.pos[0] >= 3) == (self.traits.line(name) == "back"):
            return u.pos
        return None

    def _line(self, name: str | None) -> str:
        """Hàng đứng của tướng: "front" (đỡ đòn), "melee" (cận chiến), "back" (đánh xa)."""
        comp = self.comp
        u = comp.units.get(name) if comp is not None and name else None
        pos = self._pos(name)
        if pos is not None:
            return "back" if pos[0] >= 3 else "front"
        if u is not None and u.role == "tank":
            return "front"
        if self.traits and name and name != "?":
            return self.traits.line(name)
        return "front"  # chưa rõ là ai: đứng trước đỡ đòn, không chiếm chỗ hàng sau

    def _target_hex(self, name: str | None, free: list[tuple[int, int]]) -> tuple[int, int]:
        """Ô nên đặt tướng: ô `pos` của bài nếu còn trống; không thì theo hàng đứng: đỡ đòn ở giữa hàng đầu,
        cận chiến ở hàng đầu lệch cánh, đánh xa ở hàng cuối (hàng đầy thì lùi sang hàng kế)."""
        comp = self.comp
        u = comp.units.get(name) if comp is not None and name else None
        pos = self._pos(name)
        if u is not None and pos is not None:
            want = (pos[0] - 1, pos[1] - 1)
            return want if want in free else self._near(pos, u.role, free)
        r0, c0 = LINE_ANCHOR[self._line(name)]
        return min(free, key=lambda h: (abs(h[0] - r0) * 4 + abs(h[1] - c0), free.index(h)))

    def _reposition(self, st: GameState, executor: Executor) -> str | None:
        """Tướng của bài đang đứng sai ô `pos`: kéo về đúng ô (game đổi chỗ nếu ô đó có tướng khác)."""
        comp = self.comp
        if not self.board_names:
            return None
        if st.round != self._moved_round:
            self._moved_round, self._moved = st.round, set()
        if comp is None:
            return self._fix_lines(st, executor)
        for hex_, name in list(self.board_names.items()):
            u = comp.units.get(name)
            pos = self._pos(name)
            if u is None or pos is None or name in self._moved:
                continue
            want = (pos[0] - 1, pos[1] - 1)
            if want == hex_:
                continue
            other = self.board_names.get(want)
            if other is not None and self._pos(other) == (want[0] + 1, want[1] + 1):
                continue  # ô đó đã có đúng tướng của nó
            hexes = self.layout.raw("board.hexes")
            src = self.layout.ratio_to_point(hexes[hex_[0]][hex_[1]])
            dst = self.layout.ratio_to_point(hexes[want[0]][want[1]])
            executor.drag(*src, *dst, f"xếp {name} về ô hàng {want[0] + 1}, cột {want[1] + 1}")
            explain.info("[%s] Xếp %s về vị trí của bài (hàng %d, cột %d)", st.round_text, name, want[0] + 1, want[1] + 1)
            self._moved.add(name)
            del self.board_names[hex_]
            if other is not None:
                self.board_names[hex_] = other  # hai tướng đổi chỗ
            else:
                self._blocked_hexes.discard(hex_)
            self.board_names[want] = name
            self._blocked_hexes.add(want)
            return f"move:{hex_[0]},{hex_[1]}->{want[0]},{want[1]}"
        return self._fix_lines(st, executor)

    def _fix_lines(self, st: GameState, executor: Executor) -> str | None:
        """Tướng không có ô riêng trong bài (tướng lấp, tướng đầu/giữa trận) đang đứng sai hàng thì tự chỉnh:
        tướng đỡ đòn/cận chiến đang ở hai hàng sau thì lên hàng đầu; tướng đánh xa đang ở hai hàng đầu thì lùi
        về hàng cuối. Chỉ kéo sang ô trống, mỗi tướng tối đa một lần mỗi vòng."""
        if not self.traits:
            return None
        # Sổ bàn có thể thiếu một tướng chưa rõ tên: ô nào có thanh máu của quân mình thì cũng coi là có quân,
        # kẻo kéo vào đó thành đổi chỗ hai tướng mà sổ lại ghi là chuyển sang ô trống.
        seen = {self._bar_hex(b.center) for b in st.board_bars}
        free = [h for h in PLACE_ORDER
                if h not in self._blocked_hexes and h not in self.board_names and h not in seen]
        for hex_, name in list(self.board_names.items()):
            if name == "?" or name in self._moved:
                continue
            if self._pos(name) is not None:
                continue
            line = self._line(name)
            if not ((line == "back" and hex_[0] <= 1) or (line != "back" and hex_[0] >= 2)):
                continue
            rows = (3, 2) if line == "back" else (0, 1)
            cands = [h for h in free if h[0] in rows]
            if not cands:
                continue
            want = min(cands, key=lambda h: (rows.index(h[0]), abs(h[1] - hex_[1])))
            hexes = self.layout.raw("board.hexes")
            src = self.layout.ratio_to_point(hexes[hex_[0]][hex_[1]])
            dst = self.layout.ratio_to_point(hexes[want[0]][want[1]])
            where = "hàng sau" if line == "back" else "hàng đầu"
            role = {"front": "tướng đỡ đòn", "melee": "tướng cận chiến", "back": "tướng đánh xa"}[line]
            executor.drag(*src, *dst, f"xếp {name} về {where} (hàng {want[0] + 1}, cột {want[1] + 1})")
            explain.info("[%s] Xếp %s về %s (hàng %d, cột %d): %s đang đứng sai hàng", st.round_text, name, where,
                         want[0] + 1, want[1] + 1, role)
            self._moved.add(name)
            del self.board_names[hex_]
            self._blocked_hexes.discard(hex_)
            self.board_names[want] = name
            self._blocked_hexes.add(want)
            return f"move:{hex_[0]},{hex_[1]}->{want[0]},{want[1]}"
        return None

    @staticmethod
    def _near(pos: tuple[int, int] | None, role: str, free: list[tuple[int, int]]) -> tuple[int, int]:
        """Ô trống gần vị trí mong muốn nhất; không ghi vị trí thì tank đứng trước, chủ lực đứng sau."""
        if pos is None:
            # tank đứng giữa hàng đầu; chủ lực ở góc sau (không đứng giữa hàng sau: dễ bị mọi phía với tới)
            pos = (1, 4) if role == "tank" else (4, 7) if role == "carry" else (4, 2)
        r0, c0 = pos[0] - 1, pos[1] - 1
        return min(free, key=lambda h: (abs(h[0] - r0) * 2 + abs(h[1] - c0), free.index(h)))

    def _bar_hex(self, center: tuple[int, int]) -> tuple[int, int] | None:
        """Ô bàn cờ của tướng có thanh máu ở `center`: ô gần nhất nằm dưới thanh 10–75 px (ở 1280 rộng)."""
        hexes = self.layout.raw("board.hexes")
        k = self.layout.scale
        best: tuple[float, tuple[int, int]] | None = None
        for r, row in enumerate(hexes):
            for c, p in enumerate(row):
                x, y = self.layout.ratio_to_point(p)
                dy = y - center[1]
                if not 10 * k <= dy <= 75 * k:
                    continue
                d = abs(x - center[0])
                if d <= 45 * k and (best is None or d < best[0]):
                    best = (d, (r, c))
        return best[1] if best else None

    def _upgrade(self, st: GameState, executor: Executor) -> str | None:
        """Bàn đã đủ người: đưa tướng tốt hơn ở hàng chờ lên thay tướng yếu nhất trên bàn (game tự đổi chỗ).

        - Tướng 2 sao thay tướng 1 sao.
        - Tướng thuộc bài (chưa có trên bàn) thay tướng lấp ngoài bài có cùng số sao hoặc ít sao hơn. Đây là
          bước "tìm được tướng đúng bài thì thay vào": trước đây tướng của bài nằm mãi ở hàng chờ.
        Tướng lấp 1 sao bị thay xuống sẽ được bán ở nhịp sau (`_sell_swapped`)."""
        level = st.level or 0
        if not st.bench_stars or not st.board_bars or max(st.board_units, self._board_est) < level:
            return None
        if st.round != self._swap_round:
            self._swap_round, self._swapped = st.round, set()
        comp = self.comp
        core = set(comp.core) if comp else set()
        on_board = set(self.board_names.values())
        board_now = [n for n in self.board_names.values() if n != "?"]

        def tier(name: str | None) -> int:
            return self._tier(name, level)

        cands = []
        for i, n in enumerate(st.bench_stars):
            name = self.roster.bench[i] if i < len(self.roster.bench) else None
            if not n or name is None:
                continue
            if n >= 2 or (tier(name) > 0 and name not in on_board):
                cands.append(i)
        # tướng của bài (đội hình giai đoạn hiện tại và đội hình cuối) trước, nhiều sao trước
        cands.sort(key=lambda i: (-tier(self.roster.bench[i]), -(st.bench_stars[i] or 0)))
        for slot in cands:
            incoming = self.roster.bench[slot]
            inc_star = st.bench_stars[slot] or 1
            targets = []
            carry_in = tier(incoming) >= 3
            for bar in st.board_bars:
                if not bar.stars:
                    continue
                hex_ = self._bar_hex(bar.center)
                if hex_ is None or hex_ in self._swapped:
                    continue
                name = self.board_names.get(hex_)
                if bar.stars > inc_star:
                    # Chủ lực / tướng chính của bài được thay cả tướng lấp ngoài bài nhiều sao hơn (tới 2 sao): chủ
                    # lực nằm hàng chờ thì cả đội không có sát thương (người dùng: damage chính không cho vào sân).
                    if not (carry_in and bar.stars <= 2 and tier(name) <= 1 and name not in core):
                        continue
                elif bar.stars == inc_star:
                    # cùng số sao: chỉ thay bằng tướng có bậc cao hơn trong bài (tướng lấp < tướng giai đoạn khác
                    # < tướng của giai đoạn hiện tại/đội hình cuối)
                    if tier(incoming) <= tier(name):
                        continue
                elif tier(name) >= 2 and tier(incoming) < 2:
                    # không thay tướng của bài bằng tướng ngoài bài / chưa rõ tên chỉ vì nhiều sao hơn (trận thử 17:
                    # "? 2 sao" đẩy Lucian của bài xuống hàng chờ)
                    continue
                if (self.given.get(name or "", []) or self.given.get(unit_key(name, hex_), [])) and not (
                        carry_in and tier(name) <= 1):
                    continue  # tướng đang cầm đồ: giữ lại, trừ khi nhường chỗ cho chủ lực (đồ tạm tháo sau)
                unknown = name is None or name == "?"
                cost = self.champions[name].cost if name in self.champions else 0
                # trong các tướng cùng bậc: thay tướng mà bỏ đi thì đội còn kích được nhiều hệ nhất
                rest = [n for n in board_now if n != name]
                kept = self.traits.score([*rest, incoming]) if self.traits and incoming and incoming != "?" else 0.0
                targets.append(((tier(name), name in core, bar.stars, unknown, -kept, cost), hex_, name))
            if not targets:
                continue
            targets.sort(key=lambda t: t[0])
            _, hex_, out_name = targets[0]
            src = self.layout.ratio_to_point(self.layout.raw("bench.slots")[slot])
            dst = self.layout.ratio_to_point(self.layout.raw("board.hexes")[hex_[0]][hex_[1]])
            label = f"{incoming} {inc_star} sao" if inc_star >= 2 else f"{incoming} (tướng của bài)"
            executor.drag(*src, *dst, f"đổi {label} lên bàn thay {out_name or 'tướng chưa rõ'}")
            explain.info(
                "[%s] Đưa %s lên bàn thay %s (%s), cho %s xuống hàng chờ", st.round_text, label,
                out_name or "tướng chưa rõ",
                "nhiều sao hơn" if inc_star >= 2 else "tướng đúng bài thay tướng lấp", out_name or "tướng chưa rõ",
            )
            self._swapped.add(hex_)
            self.board_names[hex_] = incoming or "?"
            self.roster.bench[slot] = out_name or "?"
            if out_name and out_name != "?":
                self._swap_sell = (slot, out_name, incoming, inc_star, hex_, st.round)
            return f"swap:{slot}->{hex_[0]},{hex_[1]}"
        return None

    def _items(self, st: GameState, image: np.ndarray, executor: Executor) -> str | None:
        """Ghép đồ cho tướng của bài: kéo lần lượt 2 mảnh lên cùng một tướng, kiểm tra mảnh đã rời bệ."""
        # Vòng đọc ra '?' (st.round None) thì dùng vòng cuối đọc được, để vẫn chặn được trong vòng đó.
        cur_round = st.round or self._board_round
        if self.item_bench is None or (cur_round and cur_round == self._items_blocked_round):
            return None
        if self.clock() < self._item_retry_at:
            return None  # vừa gắn hỏng: chờ bệ đồ xếp lại rồi đọc lại và gắn lại
        bench = self.item_bench.read(image)
        n_bench = sum(1 for x in bench if x)
        if n_bench != self._bench_items_logged:
            self._bench_items_logged = n_bench
            log.info("Bệ đồ: %d món (%d chưa rõ)", n_bench, bench.count("?"))  # bảng chấm đọc dòng này
        if not bench:
            return None
        if self._pending_item is not None:
            key, before, second = self._pending_item
            self._pending_item = None
            if bench.count(key) >= before and key == "?" and self._unknown_target:
                # tướng đó có lẽ đã đủ 3 món: vòng này đưa món chưa rõ cho tướng khác
                log.info("Món chưa rõ không lên %s, thử tướng khác", self._unknown_target)
                self._unknown_rejects.add(self._unknown_target)
                self._full_units.add(self._unknown_target)
                self._full_round = st.round
                self._unknown_target = None
                return None
            if bench.count(key) >= before:
                log.info("Ghép đồ: mảnh %s không rời bệ", key)
                self._item_failed(cur_round, st, f"mảnh {key} không rời bệ")
                self._unknown_target = None
                if second:
                    self._half_fails += 1
                    if self._half_fails >= HALF_MAX_FAILS:
                        log.info("Mảnh 2 kéo hỏng %d lần: bỏ món ghép dở này", self._half_fails)
                        self._item_half, self._half_fails = None, 0
                else:
                    self._item_half = None
                return None
            if key == "?" and self._unknown_target:
                self.given.setdefault(self._unknown_target, []).append("?")
                self._unknown_target = None
            if second and self._item_half is not None:
                unit, item, _, _ = self._item_half
                self.given.setdefault(unit, []).append(item)
                explain.info("[%s] Ghép %s cho %s", st.round_text, item, unit)
                self._item_half, self._half_fails = None, 0
        if self._pending_pair is not None:
            unit, item, hex_, a, b, ca, cb = self._pending_pair
            self._pending_pair = None
            left_a = ca - bench.count(a) if a != b else 0
            left_b = cb - bench.count(b) if a != b else 0
            if a == b:
                left_a = min(ca - bench.count(a), 1)
                left_b = max(ca - bench.count(a) - 1, 0)
            if left_a > 0 and left_b > 0:
                self.given.setdefault(unit, []).append(item)
                explain.info("[%s] Ghép %s cho %s", st.round_text, item, unit)
            elif left_a > 0 or left_b > 0:
                self._item_half = (unit, item, hex_, b if left_a > 0 else a)  # còn thiếu 1 mảnh: kéo nốt
            else:
                log.info(
                    "Ghép đồ: mảnh không rời bệ (%s cho %s ở ô %s, điểm thả %s; sổ bàn cờ %s)",
                    item, unit, hex_, self.layout.ratio_to_point(self.layout.raw("board.hexes")[hex_[0]][hex_[1]]),
                    dict(self.board_names),
                )
                self._item_failed(cur_round, st, f"{item} cho {unit}: hai mảnh vẫn nằm trên bệ")
                # Trận thử 9: ghép Red Buff cho Viego hỏng hơn 10 lần, có lẽ sổ ghi sai ô của Viego.
                # Kéo hỏng 2 lần vào cùng một ô thì bỏ ô đó khỏi sổ bàn cờ (không ghép đồ vào đó nữa).
                self._item_fail_hex[hex_] = self._item_fail_hex.get(hex_, 0) + 1
                if self._item_fail_hex[hex_] >= 2 and hex_ in self.board_names:
                    log.info("Ghép đồ vào ô %s hỏng %d lần: bỏ ô này khỏi sổ bàn cờ", hex_, self._item_fail_hex[hex_])
                    del self.board_names[hex_]
                    self._item_fail_hex.pop(hex_, None)
                return None
        if self._item_half is not None:
            unit, item, hex_, need = self._item_half
            slot = next((i for i, x in enumerate(bench) if x == need), None)
            if slot is None:
                return None  # chờ mảnh còn lại (vd. bệ đồ đang xếp lại)
            return self._drag_item(slot, hex_, need, bench, True, f"mảnh 2 {need} cho {unit} ({item})", executor)
        on_board = {n: h for h, n in self.board_names.items() if n != "?"}
        move = plan_item(bench, self.comp, self.recipes, set(on_board), self.given)
        if move is not None:
            hex_, unit, item, first, second = on_board[move.unit], move.unit, move.item, move.first, move.second
        else:
            # Chủ lực chưa có hoặc thiếu mảnh: đồ nằm trên bệ là phí. Ghép tạm cho tướng đang trên bàn khi
            # bệ đã nhiều đồ, từ giai đoạn 4, hoặc khi máu xuống thấp.
            n_items = sum(1 for x in bench if x)
            stage = st.round[0] if st.round else 0
            low_hp = self.hp is not None and self.hp <= self.cfg.economy.low_hp
            if not (n_items >= self.cfg.items_hold_max or stage >= 4 or low_hp):
                return None
            # Tướng chưa rõ tên ('?') không nhận đồ tạm: có thể là tướng lấp sắp bị bán (Codex rà trận 16: Warmog cho ?@0,2).
            known = {h: n for h, n in self.board_names.items() if n and n != "?"}
            fb = plan_fallback(bench, self.comp, self.recipes, known, self.given, self._line)
            if fb is None:
                return self._give_unknown(st, bench, executor)
            hex_, item, first, second = fb
            unit = unit_key(self.board_names[hex_], hex_)
            role = {"tank": "đồ đỡ đòn cho tướng đỡ đòn", "bruiser": "đồ cận chiến cho tướng cận chiến",
                    "damage": "đồ sát thương cho tướng gây sát thương"}[item_kind(item, first and bench[first] or "",
                                                                                 bench[second] or "")]
            explain.info(
                "[%s] Ghép tạm %s cho %s (%s): %s", st.round_text, item, unit, role,
                "chủ lực của bài chưa lên bàn hoặc thiếu mảnh, bệ đồ đang có %d món" % n_items,
            )
        a, b = bench[first], bench[second]
        assert a is not None and b is not None
        # Kéo cả 2 mảnh trong cùng một nhịp cho nhanh. Kéo ô sau trước: nếu bệ đồ dồn lên khi một ô trống
        # thì ô phía trước vẫn giữ nguyên chỗ.
        hi, lo = (first, second) if first > second else (second, first)
        assert self.item_bench is not None
        dst = self.layout.ratio_to_point(self.layout.raw("board.hexes")[hex_[0]][hex_[1]])
        for slot in (hi, lo):
            executor.drag(*self.item_bench.slots()[slot], *dst, f"ghép đồ: {bench[slot]} cho {unit} ({item})")
        self._pending_pair = (unit, item, hex_, a, b, bench.count(a), bench.count(b))
        return f"item:{hi}+{lo}->{hex_[0]},{hex_[1]}"

    def _item_failed(self, cur_round: tuple[int, int] | None, st: GameState, what: str) -> None:
        """Gắn đồ hỏng (mảnh vẫn nằm trên bệ): chờ một chút rồi đọc lại bệ và gắn lại, tối đa ITEM_RETRIES lần mỗi
        vòng; quá số đó mới thôi tới vòng sau. Trước đây hỏng một lần là bỏ cả vòng (người dùng: gắn đồ thất bại
        mà không kiểm tra và gắn lại)."""
        if self._item_retry_round != cur_round:
            self._item_retry_round, self._item_retries = cur_round, 0
        self._item_retries += 1
        if self._item_retries <= ITEM_RETRIES:
            self._item_retry_at = self.clock() + ITEM_RETRY_S
            explain.info("[%s] Gắn đồ hỏng (%s): kiểm tra lại bệ đồ và gắn lại (lần %d/%d)", st.round_text, what,
                         self._item_retries, ITEM_RETRIES)
        else:
            self._items_blocked_round = cur_round
            explain.info("[%s] Gắn đồ hỏng (%s) %d lần trong vòng: thôi tới vòng sau", st.round_text, what,
                         self._item_retries)

    def _reclaim_items(self, st: GameState, image: np.ndarray, executor: Executor) -> str | None:
        """Tháo đồ tạm: chủ lực của bài đã lên sân mà đồ đang nằm trên tướng giữ tạm ngoài bài, thì dùng
        Magnetic Remover nếu bệ có, không thì bán tướng giữ tạm (game trả đồ về bệ). Các bước ghép đồ sau
        đưa đồ cho chủ lực. Mỗi vòng tháo một tướng."""
        comp = self.comp
        if st.round == self._reclaim_round:
            return None
        if (act := self._remove_misfits(st, image, executor)) is not None:
            return act
        if comp is None:
            return None
        names = set(self.board_names.values())
        carry = next((c for c in comp.carries if c in names), None)
        if carry is None or len(self.given.get(carry, [])) >= 3:
            return None
        holders = [
            (len(self.given.get(unit_key(n, h), [])), h, n) for h, n in self.board_names.items()
            if n not in comp.units and self.given.get(unit_key(n, h))
        ]
        if not holders:
            return None
        _, hex_, name = max(holders)
        key = unit_key(name, hex_)
        dst = self.layout.ratio_to_point(self.layout.raw("board.hexes")[hex_[0]][hex_[1]])
        bench = self.item_bench.read(image) if self.item_bench is not None else []
        if "magnetic_remover" in bench:
            assert self.item_bench is not None
            items = self.given.pop(key, [])
            executor.drag(*self.item_bench.slots()[bench.index("magnetic_remover")], *dst, f"tháo đồ của {name}")
            explain.info(
                "[%s] Dùng Magnetic Remover tháo %s khỏi %s để ghép lại cho chủ lực %s",
                st.round_text, ", ".join(items), name, carry,
            )
            self._reclaim_round = st.round
            return f"remove:{hex_[0]},{hex_[1]}"
        drop = self._pt("sell_drop")
        if drop is None:
            return None
        items = self.given.pop(key, [])
        src = dst
        executor.drag(*src, *drop, f"bán {name} để tháo đồ tạm")
        explain.info(
            "[%s] Bán %s (tướng giữ đồ tạm) để lấy lại %s cho chủ lực %s", st.round_text, name, ", ".join(items), carry,
        )
        del self.board_names[hex_]
        self._blocked_hexes.discard(hex_)
        if name in self.roster.owned and self.roster.owned[name] > 0:
            self.roster.owned[name] -= 1
        self._reclaim_round = st.round
        self._board_est = max(0, self._board_est - 1)
        return f"reclaim:{hex_[0]},{hex_[1]}"

    def _misfits(self, name: str, hex_: tuple[int, int]) -> list[str]:
        """Đồ đã gắn cho tướng mà sai vai: đồ đỡ đòn trên tướng đánh xa, đồ sát thương trên tướng đỡ đòn."""
        if name == "?":
            return []
        line = self._line(name)
        u = self.comp.units.get(name) if self.comp else None
        if u is not None and u.role == "carry" and line != "front":
            line = "back" if line == "back" else "melee"
        out = []
        for item in self.given.get(unit_key(name, hex_), []):
            if item == "?" or item not in self.recipes:
                continue
            if u is not None and item in u.items:
                continue  # đồ đúng kế hoạch của bài
            a, b = self.recipes[item]
            if line not in KIND_LINES[item_kind(item, a, b)]:
                out.append(item)
        return out

    def _remove_misfits(self, st: GameState, image: np.ndarray, executor: Executor) -> str | None:
        """Có Magnetic Remover (nam châm tháo đồ) trên bệ mà một tướng đang mang đồ sai vai (vd. giáp trên tướng
        đánh xa hàng cuối) thì dùng nam châm tháo hết đồ của tướng đó; các nhịp sau bot ghép lại cho đúng vai.
        Không bán tướng chỉ vì đồ sai vai. Trận thử 16: Gnar (Trickshot) đứng hàng 4 mà mang đồ giáp."""
        if self.item_bench is None:
            return None
        wrong = [(len(m), h, n, m) for h, n in self.board_names.items() if (m := self._misfits(n, h))]
        if not wrong:
            return None
        bench = self.item_bench.read(image)
        if "magnetic_remover" not in bench:
            return None
        _, hex_, name, items = max(wrong)
        dst = self.layout.ratio_to_point(self.layout.raw("board.hexes")[hex_[0]][hex_[1]])
        removed = self.given.pop(unit_key(name, hex_), [])
        executor.drag(*self.item_bench.slots()[bench.index("magnetic_remover")], *dst, f"tháo đồ sai vai của {name}")
        role = {"front": "tướng đỡ đòn", "melee": "tướng cận chiến", "back": "tướng đánh xa"}[self._line(name)]
        explain.info("[%s] Dùng nam châm tháo %s khỏi %s: %s là %s, mang %s không đúng vai (ghép lại cho tướng hợp vai)",
                     st.round_text, ", ".join(removed), name, name, role, ", ".join(items))
        self._reclaim_round = st.round
        return f"remove:{hex_[0]},{hex_[1]}"

    def _give_unknown(self, st: GameState, bench: list[str | None], executor: Executor) -> str | None:
        """Món '?' trên bệ (đồ hoàn chỉnh, ấn, máy nhân bản tướng) để không thì phí: từ giai đoạn 3 đưa cho
        tướng chủ lực của bài, hoặc tướng hàng sau ít đồ nhất. Trận thử 4: bệ có 9 món '?' tới cuối trận."""
        if not st.round or st.round[0] < 3 or not self.board_names:
            return None
        slot = next((i for i, x in enumerate(bench) if x == "?"), None)
        if slot is None:
            return None
        units = self.comp.units if self.comp else {}
        # Món '?' bị 2 tướng khác nhau từ chối thì có lẽ không gắn thẳng lên tướng được (máy nhân bản, búa rèn, ấn
        # không hợp...): thôi thử tới khi bệ đồ đổi. Trận thử 17: một món ở ô 4 bị kéo thử 16 lần qua 2 vòng.
        sig = tuple(bench)
        if sig != self._unknown_bench_sig:
            self._unknown_bench_sig, self._unknown_rejects = sig, set()
        if len(self._unknown_rejects) >= 2:
            return None
        if st.round != self._full_round:
            self._full_units, self._full_round = set(), st.round
        hexes = [h for h in self.board_names if unit_key(self.board_names[h], h) not in self._full_units]
        if not hexes:
            return None

        def rank(h: tuple[int, int]) -> tuple:
            name = self.board_names[h]
            u = units.get(name)
            n = len(self.given.get(unit_key(name, h), []))
            return (n >= 3, u is None or u.role != "carry", u is None, n, -h[0])

        hex_ = min(hexes, key=rank)
        unit = unit_key(self.board_names[hex_], hex_)
        if len(self.given.get(unit, [])) >= 3:
            return None
        self._item_half = None
        explain.info("[%s] Đưa món chưa rõ ở bệ đồ (ô %d) cho %s để không bỏ phí", st.round_text, slot + 1, unit)
        self._unknown_target = unit
        return self._drag_item(slot, hex_, "?", bench, False, f"món chưa rõ cho {unit}", executor)

    def _drag_item(
        self, slot: int, hex_: tuple[int, int], key: str, bench: list[str | None], second: bool,
        label: str, executor: Executor,
    ) -> str:
        assert self.item_bench is not None
        src = self.item_bench.slots()[slot]
        dst = self.layout.ratio_to_point(self.layout.raw("board.hexes")[hex_[0]][hex_[1]])
        executor.drag(*src, *dst, f"ghép đồ: {label}")
        self._pending_item = (key, bench.count(key), second)
        return f"item:{slot}->{hex_[0]},{hex_[1]}"

    def identify_item(self, image: np.ndarray, unit: CarouselUnit) -> ItemInfo | None:
        """So biểu tượng đồ của một tướng ở vòng đi chợ với ảnh mẫu đồ thành phần."""
        assert self.item_matcher is not None
        crop = unit.item_rect.crop(image)
        if crop.size == 0:
            return None
        best: tuple[float, ItemInfo] | None = None
        for it in self.items:
            if not it.template or not self.item_matcher.available(it.template):
                continue
            tpl = self.item_matcher._load(it.template)
            tpl = cv2.resize(tpl, (crop.shape[1], crop.shape[0]), interpolation=cv2.INTER_AREA)
            score = float(cv2.matchTemplate(crop, tpl, cv2.TM_CCOEFF_NORMED).max())
            if score >= 0.6 and (best is None or score > best[0]):
                best = (score, it)
        return best[1] if best else None

    def _carousel_priority(self, it: ItemInfo | None) -> float:
        """Mảnh đồ bài đang theo cần (theo thứ tự `components`) đứng trước; còn lại theo priority chung."""
        if it is None:
            return 99
        comp = self.comp
        if comp and it.key in comp.components:
            return -10 + comp.components.index(it.key)
        return it.priority

    def choose_carousel_unit(self, image: np.ndarray, units: list[CarouselUnit]) -> CarouselUnit:
        """Chọn tướng mang đồ ưu tiên nhất; không nhận ra đồ nào thì chọn tướng gần giữa nhất."""
        h, w = image.shape[:2]
        cx, cy = w / 2, h * 0.45

        def dist(u: CarouselUnit) -> float:
            return ((u.target[0] - cx) ** 2 + (u.target[1] - cy) ** 2) ** 0.5

        scored = []
        for u in units:
            it = self.identify_item(image, u)
            labeled = CarouselUnit(u.item_rect, u.target, it.name if it else None)
            scored.append(((self._carousel_priority(it), dist(u)), labeled))
        scored.sort(key=lambda x: x[0])
        return scored[0][1]
