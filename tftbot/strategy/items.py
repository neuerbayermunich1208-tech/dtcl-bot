"""Ghép đồ đúng tướng (M5): chọn món nào đưa cho tướng nào theo đội hình đang theo."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from tftbot.strategy.comps import Comp

MAX_ITEMS = 3


@dataclass(frozen=True)
class ItemMove:
    """Kéo hai mảnh ở bệ đồ (ô `first` rồi ô `second`) lên tướng `unit` để ghép thành `item`."""

    unit: str
    item: str
    first: int
    second: int


def plan_item(
    bench: list[str | None],
    comp: Comp | None,
    recipes: Mapping[str, tuple[str, str]],
    on_board: set[str],
    given: Mapping[str, list[str]],
) -> ItemMove | None:
    """Món đầu tiên trong kế hoạch đồ của bài mà bệ đồ đủ 2 mảnh và tướng nhận đang ở trên bàn.

    Kế hoạch đồ đi theo thứ tự `Comp.item_plan()`: tướng chủ lực trước, rồi tank, rồi còn lại.
    Tướng đã đủ 3 món, hoặc đã có món đó rồi, thì bỏ qua.
    """
    if comp is None:
        return None
    for unit, item in comp.item_plan():
        if unit not in on_board:
            continue
        have = given.get(unit, [])
        if len(have) >= MAX_ITEMS or item in have:
            continue
        parts = recipes.get(item)
        if not parts:
            continue
        a, b = parts
        first = next((i for i, x in enumerate(bench) if x == a), None)
        if first is None:
            continue
        second = next((i for i, x in enumerate(bench) if x == b and i != first), None)
        if second is None:
            continue
        return ItemMove(unit, item, first, second)
    return None


def load_recipes(data: Mapping) -> dict[str, tuple[str, str]]:
    """`completed:` trong data/items.yaml -> {tên đồ: (mảnh 1, mảnh 2)}."""
    out: dict[str, tuple[str, str]] = {}
    for name, parts in (data.get("completed") or {}).items():
        if isinstance(parts, list) and len(parts) == 2:
            out[str(name)] = (str(parts[0]), str(parts[1]))
    return out


DEFENSIVE = {"chain_vest", "negatron_cloak", "giants_belt"}
EMBLEM_PARTS = {"spatula", "frying_pan"}  # ghép ra ấn: chỉ ghép khi bài ghi rõ


def unit_key(name: str | None, hex_: tuple[int, int]) -> str:
    """Khóa để nhớ đồ đã ghép: tên tướng, hoặc '?@hàng,cột' nếu không biết tên."""
    return name if name and name != "?" else f"?@{hex_[0]},{hex_[1]}"


def plan_fallback(
    bench: list[str | None],
    comp: Comp | None,
    recipes: Mapping[str, tuple[str, str]],
    board: Mapping[tuple[int, int], str],
    given: Mapping[str, list[str]],
) -> tuple[tuple[int, int], str, int, int] | None:
    """Ghép đồ tạm khi kế hoạch của bài chưa làm được: món nào đủ 2 mảnh thì ghép cho tướng hợp nhất trên bàn.

    Đồ thủ (cả 2 mảnh là giáp/áo choàng/đai) cho tướng đỡ đòn: tank của bài, rồi tướng đứng hàng đầu.
    Đồ công cho tướng chủ lực của bài, rồi tướng khác của bài, rồi tướng đứng hàng sau.
    Trả về (ô bàn cờ, tên đồ, ô mảnh 1, ô mảnh 2).
    """
    if not board:
        return None
    units = comp.units if comp else {}

    def has_room(hex_: tuple[int, int]) -> bool:
        return len(given.get(unit_key(board[hex_], hex_), [])) < MAX_ITEMS

    hexes = [h for h in board if has_room(h)]
    if not hexes:
        return None
    comp_items = {it for u in units.values() for it in u.items}
    best: tuple[tuple, tuple[tuple[int, int], str, int, int]] | None = None
    for order, (item, (a, b)) in enumerate(recipes.items()):
        if a in EMBLEM_PARTS or b in EMBLEM_PARTS:
            continue
        first = next((i for i, x in enumerate(bench) if x == a), None)
        second = next((i for i, x in enumerate(bench) if x == b and i != first), None)
        if first is None or second is None:
            continue
        defensive = a in DEFENSIVE and b in DEFENSIVE
        mixed = not defensive and (a in DEFENSIVE or b in DEFENSIVE)

        def rank(h: tuple[int, int], defensive: bool = defensive) -> tuple:
            u = units.get(board[h])
            role = u.role if u else None
            if defensive:
                return (role != "tank", u is None, h[0])          # tank, rồi tướng hàng đầu
            return (role != "carry", role == "tank", u is None, -h[0])  # chủ lực, tránh tank, rồi hàng sau

        target = min(hexes, key=rank)
        if item in given.get(unit_key(board[target], target), []):
            continue
        u = units.get(board[target])
        key = (not (u and item in u.items), item not in comp_items, mixed, order)
        if best is None or key < best[0]:
            best = (key, (target, item, first, second))
    return best[1] if best else None
