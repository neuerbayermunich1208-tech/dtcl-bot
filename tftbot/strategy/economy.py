"""Kinh tế (M4): giữ vàng ăn lãi, lên cấp theo mốc vòng đấu, roll đúng lúc.

Toàn bộ là hàm thuần trên `GameState` + cấu hình, không đụng màn hình, nên test được bằng dữ liệu giả.

Cách bot tiêu vàng mỗi nhịp:
1. Đang dưới cấp mục tiêu của vòng hiện tại (`level_plan`) → mua XP.
2. Đang ở vòng roll (`roll_down`, ví dụ 4-2 roll tới còn 20 vàng) → roll.
3. Vàng dư quá mức lãi tối đa (`interest_cap`) → dùng phần dư: chưa tới `max_level` thì mua XP,
   tới rồi thì roll.
4. Từ cấp `late_roll_level` trở lên → roll phần vàng trên `late_keep_gold`.
Ngoài các trường hợp trên, bot giữ vàng theo mốc 10 để ăn lãi; mua tướng cũng không làm tụt mốc lãi
(trừ tướng muốn mua hoặc tướng để lên sao, được phép tụt một mốc).
"""

from __future__ import annotations

from typing import Literal

from tftbot.utils.config_loader import EconomyConfig
from tftbot.vision.game_reader import GameState

Spend = Literal["buy_xp", "roll"]


def interest(gold: int) -> int:
    """Tiền lãi cuối vòng: 1 vàng cho mỗi 10 vàng, tối đa 5."""
    return min(5, max(0, gold) // 10)


def parse_round_key(key: str) -> tuple[int, int]:
    """'4-2' -> (4, 2)."""
    a, b = key.split("-")
    return int(a), int(b)


def target_level(rnd: tuple[int, int] | None, cfg: EconomyConfig) -> int | None:
    """Cấp nên đạt ở vòng hiện tại theo `level_plan` (mốc cuối cùng đã qua)."""
    if rnd is None:
        return None
    best: tuple[tuple[int, int], int] | None = None
    for key, lvl in cfg.level_plan.items():
        r = parse_round_key(key)
        if r <= rnd and (best is None or r > best[0]):
            best = (r, lvl)
    return best[1] if best else None


def roll_floor(rnd: tuple[int, int] | None, cfg: EconomyConfig) -> int | None:
    """Nếu vòng này là vòng roll thì trả về số vàng roll xuống tới; không thì None."""
    if rnd is None:
        return None
    key = f"{rnd[0]}-{rnd[1]}"
    return cfg.roll_down.get(key)


def keep_gold(st: GameState, cfg: EconomyConfig) -> int:
    """Số vàng muốn giữ lại khi mua tướng thường: mốc lãi hiện tại (tối đa `interest_cap`),
    hoặc mức roll nếu đang ở vòng roll."""
    if not cfg.enabled or st.gold is None:
        return 0
    floor = roll_floor(st.round, cfg)
    if floor is not None:
        return min(floor, st.gold)
    return min(cfg.interest_cap, (st.gold // 10) * 10)


def decide_spend(st: GameState, cfg: EconomyConfig) -> Spend | None:
    """Nhịp này nên mua XP, roll, hay giữ vàng."""
    if not cfg.enabled or st.gold is None:
        return None
    gold = st.gold
    level = st.level
    can_roll = st.shop_open
    max_level = cfg.max_level

    if level is not None and level < max_level:
        target = target_level(st.round, cfg)
        if target is not None and level < target and gold - cfg.xp_cost >= cfg.xp_keep_gold:
            return "buy_xp"

    floor = roll_floor(st.round, cfg)
    if floor is not None and can_roll and gold - cfg.roll_cost >= floor:
        return "roll"

    if gold - cfg.xp_cost >= cfg.interest_cap + cfg.excess_buffer:
        if level is not None and level < max_level:
            return "buy_xp"
        if can_roll:
            return "roll"

    if (
        can_roll
        and level is not None
        and level >= cfg.late_roll_level
        and gold - cfg.roll_cost >= cfg.late_keep_gold
        and gold > cfg.late_keep_gold
    ):
        return "roll"
    return None
