"""Kinh tế (M4): giữ vàng ăn lãi, lên cấp theo mốc vòng đấu, roll đúng lúc.

Toàn bộ là hàm thuần trên `GameState` + cấu hình, không đụng màn hình, nên test được bằng dữ liệu giả.

Mốc cấp và cách roll lấy từ hồ sơ đang dùng (`economy.profile`, ví dụ fast8, fast9, reroll_5/6/7).
Thứ tự bot tiêu vàng mỗi nhịp:
1. Máu thấp (`panic_hp`, mặc định 30) → roll tới còn `panic_keep` (10) để cứu máu.
2. Đang dưới cấp mục tiêu của vòng (`level_plan`) → mua XP.
3. Đang trong cửa sổ roll (`roll_down`, ví dụ "4-2": 20 nghĩa là từ 4-2 tới hết giai đoạn 4) và
   chưa roll xong lần nào → roll tới khi còn 20 vàng. Roll xong (chạm sàn) một lần thì thôi, bộ
   não ghi lại trong `roll_done` cho tới hết trận. Nếu tới vòng bắt đầu + `roll_force_after`
   (mặc định 4-5) vẫn chưa đủ cấp thì roll luôn, không chờ lên cấp nữa.
4. Máu dưới `low_hp` (50) → roll phần vàng trên `low_hp_keep` (30).
5. Slow roll (hồ sơ reroll) → roll phần vàng trên `slow_roll.keep` (50) trong khoảng vòng đã định.
6. Vàng dư quá mức lãi tối đa (`interest_cap`) → dùng phần dư: chưa tới `max_level` thì mua XP,
   tới rồi thì roll.
7. Từ cấp `late_roll_level` trở lên → roll phần vàng trên `late_keep_gold`.
Chuỗi thắng từ `win_streak_min` trận (giai đoạn 2–3) thì mốc cấp ở bước 2 sớm hơn một cấp, xem `target_level`.
Ngoài các trường hợp trên, bot giữ vàng theo mốc 10 để ăn lãi; mua tướng cũng không làm tụt mốc lãi
(trừ tướng muốn mua hoặc tướng để lên sao, được phép tụt một mốc).
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import Literal

from tftbot.utils.config_loader import EconomyConfig
from tftbot.vision.game_reader import GameState

Spend = Literal["buy_xp", "roll"]
Round = tuple[int, int]


def interest(gold: int) -> int:
    """Tiền lãi cuối vòng: 1 vàng cho mỗi 10 vàng, tối đa 5."""
    return min(5, max(0, gold) // 10)


def parse_round_key(key: str) -> Round:
    """'4-2' -> (4, 2)."""
    a, b = key.split("-")
    return int(a), int(b)


def plan_level(rnd: Round | None, cfg: EconomyConfig) -> int | None:
    """Cấp theo `level_plan` của hồ sơ ở vòng `rnd` (mốc cuối cùng đã qua)."""
    if rnd is None:
        return None
    best: tuple[Round, int] | None = None
    for key, lvl in cfg.plan.level_plan.items():
        r = parse_round_key(key)
        if r <= rnd and (best is None or r > best[0]):
            best = (r, lvl)
    return best[1] if best else None


def target_level(rnd: Round | None, cfg: EconomyConfig, streak: int = 0) -> int | None:
    """Cấp nên đạt ở vòng hiện tại.

    Đang chuỗi thắng từ `win_streak_min` trận trở lên ở giai đoạn 2–3 thì lên sớm hơn hồ sơ một cấp
    (tối đa cấp 6, ví dụ cấp 6 ở 3-1) để giữ chuỗi, như hướng dẫn lên cấp của mobalytics. Hồ sơ không
    định lên 6 trong giai đoạn 3 (reroll tướng 1 vàng, dừng cấp 5) thì giữ nguyên.
    """
    base = plan_level(rnd, cfg)
    if base is None or rnd is None:
        return base
    if streak <= -2 and rnd[0] == 2 and base > 3:
        return base - 1  # đang thua chuỗi ở giai đoạn 2: lên cấp chậm một mốc, giữ vàng (4 ở 2-3, 5 ở 2-7)
    if cfg.win_streak_min <= 0 or streak < cfg.win_streak_min:
        return base
    if rnd >= (4, 1) or (plan_level((3, 7), cfg) or 0) < 6:
        return base
    return max(base, min(base + 1, 6))


@dataclass(frozen=True)
class RollWindow:
    """Cửa sổ roll đang mở: bắt đầu từ vòng `key`, roll tới khi còn `floor` vàng."""

    key: str
    floor: int
    forced: bool  # đã quá hạn chờ lên cấp: roll luôn


def roll_window(
    rnd: Round | None, cfg: EconomyConfig, roll_done: Collection[str] = (), hp: int | None = None
) -> RollWindow | None:
    """Cửa sổ roll chứa vòng `rnd` (từ vòng bắt đầu tới hết giai đoạn đó) mà chưa roll xong.

    Người chơi giỏi roll ở 4-2, nhưng roll sớm một vòng (4-1) khi đang gặp khó: máu <= `low_hp`.
    Chỉ dời sớm các cửa sổ từ giai đoạn 4 trở đi (mốc roll ở cấp 8/9), không dời cửa sổ của giai đoạn 2–3.
    Ở 4-1 hồ sơ fast8 vẫn lên cấp 7 trước (mốc 4-1), rồi roll ở cấp 7 tới sàn.
    """
    if rnd is None:
        return None
    plan = cfg.plan
    for key, floor in sorted(plan.roll_down.items(), key=lambda kv: parse_round_key(kv[0])):
        start = parse_round_key(key)
        if hp is not None and 0 < hp <= cfg.low_hp and start[0] >= 4 and start[1] > 1:
            start = (start[0], start[1] - 1)
        if key in roll_done or rnd[0] != start[0] or rnd[1] < start[1]:
            continue
        return RollWindow(key, floor, rnd[1] >= start[1] + plan.roll_force_after)
    return None


def roll_floor(
    rnd: Round | None, cfg: EconomyConfig, roll_done: Collection[str] = (), hp: int | None = None
) -> int | None:
    """Số vàng roll xuống tới nếu đang trong cửa sổ roll chưa xong; không thì None."""
    win = roll_window(rnd, cfg, roll_done, hp)
    return win.floor if win else None


def slow_roll_keep(rnd: Round | None, cfg: EconomyConfig) -> int | None:
    """Mức vàng giữ lại khi slow roll nếu vòng này nằm trong khoảng slow roll của hồ sơ."""
    sr = cfg.plan.slow_roll
    if sr is None or rnd is None or rnd < parse_round_key(sr.start):
        return None
    if sr.end is not None and rnd >= parse_round_key(sr.end):
        return None
    return sr.keep


def hp_keep(hp: int | None, cfg: EconomyConfig) -> int | None:
    """Mức vàng giữ lại theo luật máu: máu rất thấp thì `panic_keep`, thấp thì `low_hp_keep`."""
    if hp is None or hp <= 0:
        return None
    if hp <= cfg.panic_hp:
        return cfg.panic_keep
    if hp <= cfg.low_hp:
        return cfg.low_hp_keep
    return None


def keep_gold(st: GameState, cfg: EconomyConfig, roll_done: Collection[str] = ()) -> int:
    """Số vàng muốn giữ lại khi mua tướng thường: mốc lãi hiện tại (tối đa `interest_cap`), hạ xuống
    mức sàn nếu đang trong cửa sổ roll chưa xong, hoặc theo luật máu."""
    if not cfg.enabled or st.gold is None:
        return 0
    keep = min(cfg.interest_cap, (st.gold // 10) * 10)
    for low in (roll_floor(st.round, cfg, roll_done, st.hp), hp_keep(st.hp, cfg)):
        if low is not None:
            keep = min(keep, low, st.gold)
    return keep


def decide_spend(st: GameState, cfg: EconomyConfig, roll_done: Collection[str] = ()) -> Spend | None:
    """Nhịp này nên mua XP, roll, hay giữ vàng. `roll_done`: các cửa sổ roll đã roll xong trận này."""
    res = decide_spend_why(st, cfg, roll_done)
    return res[0] if res else None


def decide_spend_why(
    st: GameState,
    cfg: EconomyConfig,
    roll_done: Collection[str] = (),
    hunting: str | None = None,
    streak: int = 0,
) -> tuple[Spend, str] | None:
    """Như `decide_spend` nhưng kèm lý do bằng tiếng Việt (cho nhật ký giải thích)."""
    if not cfg.enabled or st.gold is None:
        return None
    plan = cfg.plan
    gold = st.gold
    level = st.level
    can_roll = st.shop_open
    max_level = cfg.max_level

    def roll_above(keep: int | None) -> bool:
        return keep is not None and can_roll and gold - cfg.roll_cost >= keep

    if st.hp is not None and 0 < st.hp <= cfg.allin_hp and roll_above(0):
        return "roll", f"máu {st.hp} <= {cfg.allin_hp}: roll hết vàng, không còn gì để giữ"
    if st.hp is not None and 0 < st.hp <= cfg.panic_hp and roll_above(cfg.panic_keep):
        return "roll", f"máu {st.hp} <= {cfg.panic_hp}: roll cứu máu, giữ {cfg.panic_keep} vàng"

    win = roll_window(st.round, cfg, roll_done, st.hp)
    forced_roll = win is not None and win.forced and roll_above(win.floor)
    if level is not None and level < max_level and not forced_roll:
        target = target_level(st.round, cfg, streak)
        # Trận thử 10: vào 4-2 với 27 vàng, bấm XP tới còn 2 vàng mà vẫn thiếu 44 xp để lên 8. Không đủ vàng
        # lên cấp ngay trong vòng này thì đừng bắt đầu mua XP: giữ vàng (lãi) hoặc để cửa sổ roll dùng.
        short = False
        if st.xp is not None and st.xp[1] > st.xp[0]:
            need = -(-(st.xp[1] - st.xp[0]) // 4) * cfg.xp_cost
            # BunnyMuffins (Set 19): từ cấp 6 trở lên chỉ lên cấp khi sau đó còn >= 30 vàng.
            keep = cfg.level_keep_gold if level >= 6 else cfg.xp_keep_gold
            if st.round is not None and st.round >= (4, 1):
                keep = cfg.xp_keep_gold  # phải ổn định chậm nhất ở 4-1 (trận thử 11: cấp 6 ở 4-1 với 63 vàng)
            short = gold - need < keep
        if target is not None and level < target and not short and gold - cfg.xp_cost >= cfg.xp_keep_gold:
            if target != plan_level(st.round, cfg):
                return "buy_xp", f"chuỗi thắng {streak}: lên cấp {target} sớm để giữ chuỗi"
            return "buy_xp", f"cấp {level} < cấp {target} nên có ở vòng này ({cfg.profile})"

    if win is not None and roll_above(win.floor):
        target = target_level(st.round, cfg, streak)
        if win.forced:
            why = "quá hạn chờ lên cấp"
        elif level is not None and target is not None and level < target:
            why = f"không đủ vàng lên cấp {target}"
        else:
            why = "đã đủ cấp"
        return "roll", f"cửa sổ roll từ {win.key}, {why}: roll tới còn {win.floor} vàng"

    if roll_above(keep := hp_keep(st.hp, cfg)):
        return "roll", f"máu {st.hp} thấp: không giữ lãi, roll tới còn {keep} vàng"

    if (keep := slow_roll_keep(st.round, cfg)) is not None:
        if hunting and roll_above(cfg.reroll_hunt_keep):
            return "roll", f"bài reroll đã có {hunting}: roll xuống còn {cfg.reroll_hunt_keep} vàng để lên 3 sao"
        if roll_above(keep):
            return "roll", f"slow roll ({cfg.profile}): roll phần vàng trên {keep}"

    if gold - cfg.xp_cost >= cfg.interest_cap + cfg.excess_buffer:
        if level is not None and level < max_level:
            return "buy_xp", f"vàng {gold} dư quá {cfg.interest_cap}: dùng phần dư lên cấp"
        if level is None:
            return None  # chưa đọc được cấp: chưa tiêu phần vàng dư
        if can_roll:
            return "roll", f"vàng {gold} dư quá {cfg.interest_cap} và đã cấp tối đa: roll phần dư"

    if (
        level is not None
        and level >= plan.late_roll_level
        and gold > cfg.late_keep_gold
        and roll_above(cfg.late_keep_gold)
    ):
        return "roll", f"cấp {level} cuối trận: roll phần vàng trên {cfg.late_keep_gold}"
    return None
