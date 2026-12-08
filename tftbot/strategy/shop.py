"""Luật mua, bán tướng cơ bản (M3) và sổ theo dõi tướng bot đã mua.

Phần này không đụng tới màn hình hay ADB nên test được hoàn toàn bằng dữ liệu giả.
M4 sẽ thay phần giữ vàng/roll/lên cấp; M5 lấy danh sách tướng muốn mua từ đội hình meta.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import logging
from collections import Counter
from collections.abc import Collection
from dataclasses import dataclass, field

from tftbot.strategy.economy import keep_gold
from tftbot.utils.config_loader import GameConfig
from tftbot.vision.game_reader import Champion, GameState

log = logging.getLogger(__name__)

UNKNOWN = "?"  # ô hàng chờ có tướng nhưng bot không biết là ai (vd. tướng lấy ở vòng đi chợ)


@dataclass
class Roster:
    """Sổ ghi tướng của mình: số bản đã mua theo tên, và tên ở từng ô hàng chờ."""

    bench_size: int = 9
    owned: Counter = field(default_factory=Counter)
    bench: list[str | None] = field(default_factory=list)

    empty_hits: list[int] = field(default_factory=list)  # số lần liền thấy ô trống mà sổ còn tên

    EMPTY_READS = 2  # ô phải trông trống bấy nhiêu lần liền mới xóa tên

    def __post_init__(self) -> None:
        if not self.bench:
            self.bench = [None] * self.bench_size
        self.empty_hits = [0] * self.bench_size

    def reset(self) -> None:
        """Xóa sổ khi sang trận mới."""
        self.owned.clear()
        self.bench = [None] * self.bench_size
        self.empty_hits = [0] * self.bench_size

    def sync(self, occupied: list[bool]) -> None:
        """Khớp sổ với hàng chờ nhìn thấy: ô trống thì xóa tên, ô có tướng lạ thì ghi '?'.

        Trận thử 9: thanh máu hàng chờ hay đọc hụt một ô (9/9 -> 8/9 -> 9/9); xóa tên ngay thì tên mất dần
        và tướng thành '?' rồi bị bán. Nên ô phải trông trống `EMPTY_READS` lần liền mới xóa tên (ô bot tự
        bán hay kéo lên bàn thì đã xóa sẵn)."""
        for i, occ in enumerate(occupied[: self.bench_size]):
            if not occ:
                if self.bench[i] is None:
                    continue
                self.empty_hits[i] += 1
                if self.empty_hits[i] >= self.EMPTY_READS:
                    self.bench[i] = None
                    self.empty_hits[i] = 0
            else:
                self.empty_hits[i] = 0
                if self.bench[i] is None:
                    self.bench[i] = UNKNOWN

    def bought(self, name: str, occupied: list[bool]) -> None:
        """Ghi một lần mua (`occupied` là hàng chờ nhìn thấy trước khi mua).

        Đủ 3 bản 1 sao thì game tự ghép: hai bản cũ biến mất. Nếu cả hai bản cũ ở hàng chờ thì
        tướng 2 sao nằm ở ô của bản đầu tiên; nếu một bản đang ở bàn cờ thì tướng ghép ở bàn cờ.
        """
        self.owned[name] += 1
        if self.owned[name] % 3 == 0:
            slots = [i for i, n in enumerate(self.bench) if n == name][:2]
            for i in slots:
                self.bench[i] = None
            if len(slots) == 2:
                self.bench[slots[0]] = name
            return
        for i, occ in enumerate(occupied[: self.bench_size]):
            if not occ and self.bench[i] is None:
                self.bench[i] = name
                return

    def moved_to_board(self, slot: int) -> None:
        """Một tướng ở hàng chờ đã được kéo lên bàn cờ."""
        self.bench[slot] = None

    def sold(self, slot: int) -> None:
        """Đã bán tướng ở ô hàng chờ này."""
        name = self.bench[slot]
        if name and name != UNKNOWN and self.owned[name] > 0:
            self.owned[name] -= 1
        self.bench[slot] = None


def bench_free(state: GameState) -> int:
    """Số ô trống ở hàng chờ."""
    return sum(1 for b in state.bench if not b) if state.bench else 0


def plan_buys(
    state: GameState,
    roster: Roster,
    cfg: GameConfig,
    champions: dict[str, Champion],
    roll_done: Collection[str] = (),
    on_board: Collection[str] = (),
    traits: "TraitTable | None" = None,
) -> list[int]:
    """Chọn các ô shop nên mua, theo thứ tự ưu tiên.

    Giữ máu là việc cơ bản nhất: bàn phải luôn đủ quân theo cấp. Thiếu quân (bàn + hàng chờ < cấp) thì mua
    tướng lấp ở mọi giai đoạn, cấp càng cao càng được mua tướng đắt hơn (`fill_cost_cap`), và được tụt
    một mốc lãi. Tướng lấp đang đứng trên bàn (`on_board`) còn thiếu đúng 1 bản để lên 2 sao thì cũng mua.
    Khi tìm được tướng đúng bài, bộ não đổi tướng đó lên bàn và bán tướng lấp (xem `InGameBrain._upgrade`).

    - Tướng trong `cfg.wanted` trước, rồi tướng đã có bản (để lên sao), rồi tướng rẻ để lấp
      bàn cờ ở đầu trận.
    - Giữ vàng theo kinh tế (M4): tướng lấp bàn không được làm tụt mốc lãi; tướng muốn mua và
      tướng để lên sao được tụt một mốc (10 vàng). Luôn giữ ít nhất `cfg.reserve_gold`.
    - Hàng chờ chỉ còn 1 ô thì chỉ mua bản thứ 3 (game tự ghép, không tốn ô).
    - Có bảng hệ (`traits`): trong các tướng lấp, ưu tiên tướng kích thêm hệ với các tướng đang đứng trên bàn
      (một tướng lấp kích được hệ đáng hơn một tướng lấp đắt hơn một bậc mà đứng lẻ).
    """
    if state.gold is None or not state.shop_open:
        return []
    keep = max(cfg.reserve_gold, keep_gold(state, cfg.economy, roll_done))
    keep_core = max(cfg.reserve_gold, keep - 10)
    gold = state.gold
    free = bench_free(state)
    stage = state.round[0] if state.round else 1
    level = state.level or 1
    units = state.board_units + sum(1 for b in state.bench if b)
    counts = Counter(roster.owned)
    wanted = set(cfg.wanted)
    star3 = set(cfg.three_star)
    key_units = set(cfg.key_units)

    board = [n for n in on_board if n and n != UNKNOWN]
    slow3: set[str] = set()   # tướng của bài đã 2 sao, mua thêm để gom dần lên 3 sao (không tụt mốc lãi)

    def gain(name: str) -> float:
        return traits.gain(board, name) if traits else 0.0

    def rank(slot: int) -> tuple[int, float] | None:
        name = state.shop[slot]
        if not name:
            return None
        cost = champions[name].cost if name in champions else 99
        if name in star3:
            # tướng săn 3 sao: mua mọi bản tới đủ 9, trước cả tướng khác của bài
            return (0, cost - 1) if counts[name] < 9 else None
        if name in key_units and counts[name] < 3:
            return (0, cost - 2)  # chủ lực / tướng chính: trước mọi tướng khác
        if counts[name] >= 9:
            return None
        if counts[name] >= 3:
            # Đã có 2 sao. Tướng của bài mà rẻ thì gom tiếp lên 3 sao (3 con 2 sao = 1 con 3 sao) khi hàng chờ rộng
            # và không phải tụt mốc lãi; tướng khác thì thôi, bản nữa chỉ chật hàng chờ.
            cheap = cost <= (3 if level >= 7 else 2)
            if name in wanted and cheap and (free >= 3 or counts[name] % 3 == 2):
                slow3.add(name)
                return (1, cost)
            return None
        if name in wanted:
            return (0, cost)
        if cfg.buy_pairs and name in board and counts[name] % 3 != 0:
            # Tướng đang đứng trên bàn: bản thứ 2, thứ 3 là để lên sao (3 con 1 sao = 1 con 2 sao), ở mọi giai đoạn.
            return (1, cost)
        if cfg.buy_pairs and counts[name] > 0 and (not wanted or stage <= cfg.pairs_any_until_stage):
            return (1, cost)
        if cfg.buy_pairs and counts[name] % 3 == 2:
            # đã có 2 bản (trên bàn hay hàng chờ): bản này là lên 2 sao ngay, luôn đáng mua. Trận thử 14: nhiều
            # lần roll ra bản thứ ba mà bot bỏ qua vì tướng đó không thuộc bài.
            return (0, cost + 0.5)
        if cfg.fill_board and stage <= cfg.fill_until_stage and units < level + 1 and cost <= cfg.fill_max_cost:
            return (2, cost - 2 * gain(name))  # đầu trận: tướng rẻ trước, tướng kích hệ được ưu tiên
        if cfg.fill_board and units < level and cost <= fill_cost_cap(level, cfg.fill_max_cost):
            return (2, -cost - 2 * gain(name))  # bàn thiếu quân: tướng mạnh nhất mua nổi, kích hệ càng tốt
        return None

    ranked = sorted((r, i) for i in range(len(state.shop)) if (r := rank(i)) is not None)
    # bản thứ 3 gộp với bản ở hàng chờ làm trống ra một ô: mua trước, để tướng xếp sau nó có chỗ ngay trong nhịp này
    ranked.sort(key=lambda x: not (counts[state.shop[x[1]]] % 3 == 2 and state.shop[x[1]] in roster.bench))
    picks: list[int] = []
    for (tier, _), slot in ranked:
        name = state.shop[slot]
        assert name is not None
        cost = champions[name].cost if name in champions else 99
        if tier == 2 and units >= level + (1 if stage <= cfg.fill_until_stage else 0):
            continue  # các lần mua phía trước đã lấp đủ bàn
        completes = counts[name] % 3 == 2
        # bản lên 2 sao không bị mốc lãi chặn (chỉ giữ `reserve_gold`); thiếu quân trên bàn thì tướng lấp cũng
        # được tụt một mốc lãi: mất máu đắt hơn mất 1 vàng lãi
        key = name in key_units and counts[name] < 3
        floor = (cfg.reserve_gold if completes or key else keep if name in slow3
                 else keep_core if tier < 2 or units < level else keep)
        if gold - cost < floor:
            continue
        # Luôn chừa 1 ô trống ở hàng chờ: nếu mua cho đầy thì nhịp sau bot lại bán chính tướng
        # vừa mua (ít bản nhất), thành vòng mua-bán mất vàng.
        if free <= 1 and not completes and not (key and free == 1):
            continue  # (chủ lực thì được lấy ô cuối: nhịp sau bot bán tướng kém cần hơn)
        picks.append(slot)
        gold -= cost
        counts[name] += 1
        units += 0 if completes else 1
        if not completes:
            free -= 1
        elif name in roster.bench:
            free += 1  # bản thứ 3 gộp với bản đang nằm ở hàng chờ: ô đó trống ra, mua tiếp được ngay trong nhịp này
    return picks


def fill_cost_cap(level: int, base: int = 2) -> int:
    """Giá cao nhất của tướng lấp bàn theo cấp: cấp <= 4 tới `base` vàng (2), cấp 5–6 thêm 1, từ cấp 7 thêm 2."""
    return base + (0 if level <= 4 else 1 if level <= 6 else 2)


def pick_sell(
    roster: Roster, cfg: GameConfig, champions: dict[str, Champion], stars: list[int | None] | None = None
) -> int | None:
    """Chọn ô hàng chờ nên bán khi hàng chờ đầy: tướng không nằm trong danh sách muốn,
    ít bản nhất, rẻ nhất. Tướng lạ ('?') chỉ bán khi không còn lựa chọn nào khác và đã đọc rõ là 1 sao.
    Không bán tướng từ 2 sao trở lên (thường là tướng vừa bị đổi xuống hoặc nhặt ở vòng đi chợ)."""
    best: tuple[tuple[int, int, int], int] | None = None
    for i, name in enumerate(roster.bench):
        if name is None or name in cfg.wanted:
            continue
        star = stars[i] if stars and i < len(stars) else None
        if (star or 0) >= 2:
            continue
        if name == UNKNOWN:
            if stars and star != 1:
                continue  # chưa rõ tên mà cũng chưa đọc được sao: có thể là tướng 2 sao của bài, không bán
            key = (1, 0, 0)
        else:
            key = (0, roster.owned[name], champions[name].cost if name in champions else 9)
        if best is None or key < best[0]:
            best = (key, i)
    return best[1] if best else None
