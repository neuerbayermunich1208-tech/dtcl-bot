"""Hệ tộc: tướng nào thuộc hệ nào, đội hình đang kích những hệ gì, tướng đứng hàng trước hay hàng sau.

Dữ liệu ở `data/traits.yaml` (đổi mùa/patch chỉ sửa file đó). Bot dùng bảng này để:
- biết đội hình của từng giai đoạn kích hệ gì (in trong `python -m tftbot comps` và trong nhật ký giải thích);
- khi phải mua/đặt tướng ngoài bài để lấp bàn thì chọn tướng kích thêm hệ với các tướng đang đứng trên bàn;
- xếp tướng không có vị trí riêng trong bài vào đúng hàng: đỡ đòn hàng đầu, đánh xa hàng sau.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from tftbot.utils.config_loader import ConfigError, load_yaml, resolve_path

LINES = ("front", "melee", "back")
NEAR_BONUS = 0.25  # còn thiếu đúng 1 tướng là tới mốc kế tiếp: đáng một phần điểm (dễ kích ở lượt mua sau)


@dataclass(frozen=True)
class TraitTable:
    """Bảng hệ tộc của mùa hiện tại."""

    breaks: dict[str, tuple[int, ...]] = field(default_factory=dict)   # hệ -> các mốc kích
    members: dict[str, frozenset[str]] = field(default_factory=dict)   # hệ -> tướng
    by_stars: frozenset[str] = frozenset()                              # hệ đếm theo tổng số sao (K/DA)
    lines: dict[str, str] = field(default_factory=dict)                 # tướng -> front/melee/back (ghi đè)
    front_traits: frozenset[str] = frozenset()
    melee_traits: frozenset[str] = frozenset()

    def __bool__(self) -> bool:
        return bool(self.breaks)

    def of(self, name: str) -> list[str]:
        """Các hệ (có mốc kích) của một tướng."""
        return [t for t, m in self.members.items() if name in m]

    def counts(self, names: Iterable[str], stars: Mapping[str, int] | None = None) -> dict[str, int]:
        """Số tướng khác nhau của mỗi hệ (hệ đếm theo sao thì cộng số sao)."""
        uniq = {n for n in names if n and n != "?"}
        out: dict[str, int] = {}
        for trait, mem in self.members.items():
            have = uniq & mem
            if not have:
                continue
            if trait in self.by_stars:
                out[trait] = sum((stars or {}).get(n, 1) for n in have)
            else:
                out[trait] = len(have)
        return out

    def active(self, names: Iterable[str], stars: Mapping[str, int] | None = None) -> dict[str, int]:
        """Hệ đang kích -> mốc đang đạt (vd. {"Classical": 2, "Bodyguard": 2})."""
        out: dict[str, int] = {}
        for trait, n in self.counts(names, stars).items():
            reached = [b for b in self.breaks[trait] if n >= b]
            if reached:
                out[trait] = reached[-1]
        return out

    def score(self, names: Iterable[str], stars: Mapping[str, int] | None = None) -> float:
        """Điểm hệ tộc của một đội: mỗi mốc đạt được 1 điểm, hệ thiếu 1 tướng nữa là tới mốc được thêm một ít."""
        total = 0.0
        for trait, n in self.counts(names, stars).items():
            br = self.breaks[trait]
            total += sum(1 for b in br if n >= b)
            if any(b == n + 1 for b in br):
                total += NEAR_BONUS
        return total

    def gain(self, board: Iterable[str], name: str, stars: Mapping[str, int] | None = None) -> float:
        """Thêm `name` vào đội thì điểm hệ tộc tăng bao nhiêu (0 nếu tướng đã có trên bàn)."""
        board = [n for n in board if n and n != "?"]
        if name in board:
            return 0.0
        return self.score([*board, name], stars) - self.score(board, stars)

    def describe(self, names: Iterable[str], stars: Mapping[str, int] | None = None) -> str:
        """Chuỗi các hệ đang kích, mốc cao trước: "Juggernaut 4, Trickshot 3, Renegade 2"."""
        act = self.active(names, stars)
        if not act:
            return "chưa kích hệ nào"
        return ", ".join(f"{t} {b}" for t, b in sorted(act.items(), key=lambda kv: (-kv[1], kv[0])))

    def line(self, name: str | None) -> str:
        """Hàng đứng của tướng: front (đỡ đòn), melee (cận chiến gây sát thương), back (đánh xa)."""
        if not name:
            return "front"  # chưa rõ tên: cho đứng trước đỡ đòn, không chiếm chỗ hàng sau
        if name in self.lines:
            return self.lines[name]
        traits = set(self.of(name))
        if traits & self.front_traits:
            return "front"
        if traits & self.melee_traits:
            return "melee"
        return "back"


def load_traits(path: str | Path = "data/traits.yaml", champions: Iterable[str] = ()) -> TraitTable:
    """Nạp bảng hệ tộc; thiếu file thì trả bảng rỗng (bot vẫn chạy, chỉ không tính hệ)."""
    file = resolve_path(path)
    if not Path(file).exists():
        return TraitTable()
    data = load_yaml(file)
    champs = set(champions)
    errors: list[str] = []
    breaks: dict[str, tuple[int, ...]] = {}
    members: dict[str, frozenset[str]] = {}
    by_stars: set[str] = set()
    for trait, info in (data.get("traits") or {}).items():
        trait = str(trait)
        info = info or {}
        br = tuple(int(b) for b in (info.get("breaks") or []))
        units = [str(u) for u in (info.get("units") or [])]
        if not br or list(br) != sorted(br):
            errors.append(f"{trait}: breaks {list(br)} phải là dãy số tăng dần")
        for u in units:
            if champs and u not in champs:
                errors.append(f"{trait}: tướng '{u}' không có trong data/champions.yaml")
        breaks[trait], members[trait] = br, frozenset(units)
        if info.get("by_stars"):
            by_stars.add(trait)
    lines: dict[str, str] = {}
    for line, names in (data.get("lines") or {}).items():
        if line not in LINES:
            errors.append(f"lines: '{line}' phải là {'/'.join(LINES)}")
            continue
        for n in names or []:
            if champs and n not in champs:
                errors.append(f"lines.{line}: tướng '{n}' không có trong data/champions.yaml")
            lines[str(n)] = line
    for key in ("front_traits", "melee_traits"):
        for t in data.get(key) or []:
            if t not in breaks:
                errors.append(f"{key}: hệ '{t}' không có trong traits")
    if errors:
        raise ConfigError("Bảng hệ tộc data/traits.yaml:\n  - " + "\n  - ".join(errors))
    return TraitTable(
        breaks, members, frozenset(by_stars), lines,
        frozenset(str(t) for t in data.get("front_traits") or []),
        frozenset(str(t) for t in data.get("melee_traits") or []),
    )
