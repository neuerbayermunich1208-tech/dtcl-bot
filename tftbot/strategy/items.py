"""Ghép đồ đúng tướng (M5): chọn món nào đưa cho tướng nào theo đội hình đang theo."""

from __future__ import annotations

from collections.abc import Callable, Mapping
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


# Đồ hoàn chỉnh theo vai trò người mang (ghép tạm phải đúng vai: đồ đỡ đòn cho tướng đỡ đòn, đồ sát thương cho tướng
# gây sát thương). Trận thử 16: bot ghép đồ giáp cho Gnar (Trickshot, đánh xa) đứng hàng cuối.
TANK_ITEMS = {
    "Bramble Vest", "Gargoyle Stoneplate", "Sunfire Cape", "Dragon's Claw", "Evenshroud", "Warmog's Armor",
    "Spirit Visage", "Adaptive Helm", "Protector's Vow", "Steadfast Heart", "Crownguard", "Ionic Spark",
}
BRUISER_ITEMS = {"Sterak's Gage", "Titan's Resolve", "Edge of Night", "Bloodthirster", "Hand of Justice"}


def item_kind(item: str, a: str = "", b: str = "") -> str:
    """Vai của món đồ: "tank" (đỡ đòn), "bruiser" (cận chiến vừa đánh vừa chịu đòn) hoặc "damage" (gây sát thương).
    Món không có trong bảng: cả 2 mảnh là giáp/áo choàng/đai thì là đồ đỡ đòn, còn lại là đồ sát thương."""
    if item in TANK_ITEMS:
        return "tank"
    if item in BRUISER_ITEMS:
        return "bruiser"
    if a in DEFENSIVE and b in DEFENSIVE:
        return "tank"
    return "damage"


# Ai được nhận từng loại đồ tạm, theo hàng đứng của tướng (front = đỡ đòn, melee = cận chiến, back = đánh xa).
# Không có tướng hợp vai trên bàn thì để đồ trên bệ chờ, không gắn bừa.
KIND_LINES = {"tank": ("front",), "bruiser": ("melee", "front"), "damage": ("back", "melee")}


def plan_fallback(
    bench: list[str | None],
    comp: Comp | None,
    recipes: Mapping[str, tuple[str, str]],
    board: Mapping[tuple[int, int], str],
    given: Mapping[str, list[str]],
    line: Callable[[str], str] | None = None,
) -> tuple[tuple[int, int], str, int, int] | None:
    """Ghép đồ tạm khi kế hoạch của bài chưa làm được: món nào đủ 2 mảnh thì ghép cho tướng HỢP VAI nhất trên bàn.

    Đồ đỡ đòn chỉ cho tướng đỡ đòn (tank của bài, rồi tướng hàng đầu); đồ sát thương chỉ cho tướng gây sát thương
    (chủ lực của bài, rồi tướng đánh xa/cận chiến không phải tank); đồ cận chiến cho tướng cận chiến hay đỡ đòn.
    `line(tên)` cho hàng đứng theo vai của tướng; không truyền thì đoán theo ô đang đứng (hai hàng đầu là đỡ đòn).
    Trả về (ô bàn cờ, tên đồ, ô mảnh 1, ô mảnh 2).
    """
    if not board:
        return None
    units = comp.units if comp else {}

    def role_line(h: tuple[int, int]) -> str:
        name = board[h]
        u = units.get(name)
        if u is not None and u.role == "tank":
            return "front"
        if line is not None and name and name != "?":
            return line(name)
        return "front" if h[0] <= 1 else "back"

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
        kind = item_kind(item, a, b)
        lines = KIND_LINES[kind]
        fits = [h for h in hexes if role_line(h) in lines]
        fits = [h for h in fits if item not in given.get(unit_key(board[h], h), [])]
        if not fits:
            continue  # không có tướng hợp vai: để món này chờ

        def rank(h: tuple[int, int], kind: str = kind, lines: tuple[str, ...] = lines) -> tuple:
            u = units.get(board[h])
            role = u.role if u else None
            want = "tank" if kind == "tank" else "carry"
            return (role != want, u is None, lines.index(role_line(h)),
                    h[0] if kind != "damage" else -h[0])

        target = min(fits, key=rank)
        u = units.get(board[target])
        # món hợp vai nhất với người nhận trước (vd. tank nhận giáp hơn nhận đồ cận chiến)
        key = (not (u and item in u.items), item not in comp_items, lines.index(role_line(target)), order)
        if best is None or key < best[0]:
            best = (key, (target, item, first, second))
    return best[1] if best else None
