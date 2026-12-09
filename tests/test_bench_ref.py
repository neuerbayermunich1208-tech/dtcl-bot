"""Nhận ô hàng chờ có tướng bằng mẫu nền ô trống."""

from __future__ import annotations

import numpy as np

from tftbot.core.executor import DryRunExecutor
from tftbot.vision.bench_ref import BenchRef
from tftbot.vision.layout import load_layout
from tftbot.vision.screen_detector import Screen

LAYOUT = load_layout((1280, 720))


def home(units: tuple[int, ...] = (), seed: int = 0, noise: int = 6) -> np.ndarray:
    """Ảnh sân nhà giả: nền có vân cố định + nhiễu nhẹ, tướng là khối màu ở ô hàng chờ."""
    rng = np.random.default_rng(1)
    base = rng.integers(60, 120, (720, 1280, 3), dtype=np.uint8)
    img = base.astype(np.int16) + np.random.default_rng(seed + 100).integers(-noise, noise + 1, base.shape)
    img = np.clip(img, 0, 255).astype(np.uint8)
    for i in units:
        x, _ = LAYOUT.ratio_to_point(LAYOUT.raw("bench.slots")[i])
        img[575:650, x - 18:x + 18] = (30, 30, 230)
    return img


def away() -> np.ndarray:
    return np.random.default_rng(7).integers(140, 250, (720, 1280, 3), dtype=np.uint8)


def learned() -> BenchRef:
    ref = BenchRef(LAYOUT)
    ref.learn(home(seed=1), range(9))
    assert not ref.refs  # lần chụp đầu chỉ là mẫu chờ xác nhận
    ref.learn(home(seed=2), range(9))
    assert len(ref.refs) == 9 and ref.edges
    return ref


def test_occupied_matches_units_without_health_bars() -> None:
    ref = learned()
    assert ref.occupied(home(seed=3)) == [False] * 9
    occ = ref.occupied(home((0, 4, 8), seed=4))
    assert occ == [True, False, False, False, True, False, False, False, True]


def test_away_board_or_unlearned_returns_none() -> None:
    assert BenchRef(LAYOUT).occupied(home()) is None
    assert learned().occupied(away()) is None


def test_slot_with_moving_unit_is_not_learned() -> None:
    ref = BenchRef(LAYOUT)
    a, b = home(seed=1), home(seed=2)
    x, _ = LAYOUT.ratio_to_point(LAYOUT.raw("bench.slots")[3])
    a[575:650, x - 18:x + 5] = (30, 30, 230)   # tướng cử động: hai lần chụp khác nhau
    b[590:650, x - 5:x + 18] = (30, 230, 30)
    ref.learn(a, range(9))
    ref.learn(b, range(9))
    assert 3 not in ref.refs and len(ref.refs) == 8
    assert ref.occupied(home(seed=3))[3] is None  # type: ignore[index]
    ref.drop(0)
    assert ref.occupied(home(seed=3))[0] is None  # type: ignore[index]


def test_brain_uses_ref_when_bars_are_hidden_in_combat() -> None:
    from tests.test_m5 import brain, st

    s1 = st(round=(1, 2), bench=[False] * 9, board_units=1, level=1, gold=0, shop_open=True)
    b = brain(s1, [])
    b.own_name, b._hp_ok_at = "me", 1e12
    ex = DryRunExecutor()
    b(Screen.PLANNING, home(seed=1), ex, b.layout)
    b(Screen.PLANNING, home(seed=2), ex, b.layout)
    assert b.bench_ref is not None and len(b.bench_ref.refs) == 9
    # giao tranh ở sân nhà: thanh máu hàng chờ bị ẩn (bench đọc ra toàn False), sổ ghi có 2 tướng
    b.roster.bench[0], b.roster.bench[1] = "Zoe", "Vi"
    s2 = st(round=(2, 1), bench=[False] * 9, board_units=3, enemies=3, level=3, gold=0)
    b.reader.state = s2  # type: ignore[attr-defined]
    b(Screen.COMBAT, home((0, 1), seed=3), ex, b.layout)
    assert b.roster.bench[:2] == ["Zoe", "Vi"] and s2.bench[:3] == [True, True, False]
    # tướng ở ô 2 đã rời đi (2 lần liền thấy trống): sổ ghi cập nhật dù không có thanh máu
    for seed in (4, 5):
        s3 = st(round=(2, 1), bench=[False] * 9, board_units=3, enemies=3, level=3, gold=0)
        b.reader.state = s3  # type: ignore[attr-defined]
        b(Screen.COMBAT, home((0,), seed=seed), ex, b.layout)
    assert b.roster.bench[:2] == ["Zoe", None]
    # vật lạ lướt qua ô trống một nhịp (linh thú, quả cầu): chưa tính là có tướng
    s4 = st(round=(2, 1), bench=[False] * 9, board_units=3, enemies=3, level=3, gold=0)
    b.reader.state = s4  # type: ignore[attr-defined]
    b(Screen.COMBAT, home((0, 6), seed=6), ex, b.layout)
    assert s4.bench[6] is False and b.roster.bench[6] is None
    # sân khách: không dùng mẫu, giữ theo sổ ghi
    s5 = st(round=(2, 2), bench=[False] * 9, board_units=3, enemies=3, level=3, gold=0)
    b.reader.state = s5  # type: ignore[attr-defined]
    b(Screen.COMBAT, away(), ex, b.layout)
    assert b.roster.bench[0] == "Zoe"
