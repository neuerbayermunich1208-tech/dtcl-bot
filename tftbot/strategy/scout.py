"""Soi sân đối thủ: đoán đối thủ đang chơi bài nào để biết bài mình có bị tranh không.

Phần này chỉ là suy luận từ dữ liệu đã đọc được (tên tướng hoặc hệ đang kích trên sân một đối thủ). Việc đọc sân đối
thủ từ màn hình (bấm vào người chơi ở bảng bên phải, đọc tướng/hệ của họ) chưa có: cần ảnh thật lúc xem sân đối thủ
ở giai đoạn chuẩn bị để đo vị trí. Khi có, bộ đọc chỉ việc gọi `count_contested` rồi `CompPlanner.set_contested`.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping

from tftbot.strategy.comps import Comp
from tftbot.strategy.traits import TraitTable

MIN_UNIT_SHARE = 0.5    # đối thủ có từ bấy nhiêu phần tướng đội hình cuối của một bài thì coi là chơi bài đó
MIN_TRAIT_SHARE = 0.6   # hoặc kích được từ bấy nhiêu phần các mốc hệ của bài đó


def match_by_units(seen: Iterable[str], comps: Iterable[Comp]) -> Comp | None:
    """Bài mà đối thủ đang chơi, đoán từ tên các tướng thấy trên sân họ (None nếu không bài nào khớp rõ).

    Khớp khi họ có mọi tướng chủ lực của bài, hoặc có từ một nửa đội hình cuối trong đó ít nhất một chủ lực."""
    names = set(seen)
    best: tuple[float, Comp] | None = None
    for comp in comps:
        carries = [u.name for u in comp.units.values() if u.role == "carry"]
        if not carries or not comp.units:
            continue
        have_carries = sum(1 for c in carries if c in names)
        share = sum(1 for u in comp.units if u in names) / len(comp.units)
        if have_carries == len(carries) or (have_carries and share >= MIN_UNIT_SHARE):
            score = share + have_carries / len(carries)
            if best is None or score > best[0]:
                best = (score, comp)
    return best[1] if best else None


def match_by_traits(seen: Mapping[str, int], comps: Iterable[Comp], table: TraitTable) -> Comp | None:
    """Bài mà đối thủ đang chơi, đoán từ các hệ họ đang kích (`{tên hệ: số tướng}`).

    Mỗi bài có "chữ ký" là các hệ kích được ở đội hình cuối; đối thủ khớp khi hệ chính của bài (hệ nhiều tướng
    nhất) đã kích và tổng phần trùng đạt `MIN_TRAIT_SHARE`."""
    best: tuple[float, Comp] | None = None
    for comp in comps:
        sig = table.active(list(comp.units))
        if not sig:
            continue
        main = max(sig, key=lambda t: sig[t])
        if seen.get(main, 0) < table.breaks[main][0]:
            continue
        share = sum(min(seen.get(t, 0), n) for t, n in sig.items()) / sum(sig.values())
        if share >= MIN_TRAIT_SHARE and (best is None or share > best[0]):
            best = (share, comp)
    return best[1] if best else None


def count_contested(
    boards: Iterable[Iterable[str]] = (), comps: Iterable[Comp] = (),
    trait_boards: Iterable[Mapping[str, int]] = (), table: TraitTable | None = None,
) -> dict[str, int]:
    """Số đối thủ đang chơi từng bài: `{khóa bài: số người}`. `boards`: tên tướng trên sân từng đối thủ;
    `trait_boards`: hệ đang kích của từng đối thủ (dùng khi chỉ đọc được bảng hệ)."""
    comps = list(comps)
    out: Counter = Counter()
    for names in boards:
        if (comp := match_by_units(names, comps)) is not None:
            out[comp.key] += 1
    if table:
        for traits in trait_boards:
            if (comp := match_by_traits(traits, comps, table)) is not None:
                out[comp.key] += 1
    return dict(out)
