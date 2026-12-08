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
