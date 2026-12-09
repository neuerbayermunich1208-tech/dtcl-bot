"""Soi sân: đoán bài của đối thủ và đổi bài khi bị tranh."""

from __future__ import annotations

from collections import Counter

from tftbot.strategy.comps import CompPlanner, load_comps
from tftbot.strategy.scout import count_contested, match_by_traits, match_by_units
from tftbot.strategy.traits import load_traits
from tftbot.utils.config_loader import EconomyConfig, load_yaml
from tftbot.vision.game_reader import load_champions

CHAMPS = load_champions("data/champions.yaml")
TRAITS = load_traits("data/traits.yaml", CHAMPS)
COMPS = load_comps("data/comps", CHAMPS, (load_yaml("data/items.yaml").get("completed") or {}).keys(),
                   EconomyConfig().profiles)
BY_KEY = {c.key: c for c in COMPS}


def test_every_comp_is_recognised_from_its_own_final_board() -> None:
    for comp in COMPS:
        assert match_by_units(comp.units, COMPS) is comp, comp.key
        seen = TRAITS.active(list(comp.units))
        assert match_by_traits(seen, COMPS, TRAITS) is not None, comp.key


def test_random_early_board_matches_no_comp() -> None:
    assert match_by_units(["Zoe", "Garen", "Bard"], COMPS) is None
    assert match_by_traits({"Bodyguard": 2}, COMPS, TRAITS) is None


def test_count_contested_counts_opponents_per_comp() -> None:
    ahri = list(BY_KEY["ahri_alune"].units)
    jhin = list(BY_KEY["classical_jhin"].units)
    counts = count_contested([ahri, ahri[:6], jhin, ["Zoe"]], COMPS)
    assert counts.get("ahri_alune") == 2 and counts.get("classical_jhin") == 1


def planner(pin: str | None = None) -> CompPlanner:
    p = CompPlanner(list(COMPS))
    if pin:
        p.pin(pin)
    return p


def test_pinned_comp_is_kept_until_two_opponents_contest_it() -> None:
    p = planner("ahri_alune")
    owned = Counter({"Jhin": 2})
    assert p.update((3, 1), owned, []).key == "ahri_alune"  # type: ignore[union-attr]
    p.set_contested({"ahri_alune": 1})
    assert p.update((3, 1), owned, []).key == "ahri_alune"  # type: ignore[union-attr]   # một người tranh: vẫn giữ
    p.set_contested({"ahri_alune": 2})
    new = p.update((3, 1), owned, [])
    assert new is not None and new.key == "classical_jhin"   # hai người tranh: đổi sang bài đang có tướng nhất
    assert p.update((3, 2), owned, []).key != "ahri_alune"  # type: ignore[union-attr]   # không quay lại bài bị tranh


def test_no_pivot_after_lock_stage_or_into_another_contested_comp() -> None:
    p = planner("ahri_alune")
    p.update((5, 1), Counter(), [])
    p.set_contested({"ahri_alune": 3})
    assert p.update((5, 1), Counter(), []).key == "ahri_alune"  # type: ignore[union-attr]   # giai đoạn 5: giữ bài
    q = planner("ahri_alune")
    q.update((3, 1), Counter({"Jhin": 2}), [])
    q.set_contested({"ahri_alune": 2, "classical_jhin": 2})
    new = q.update((3, 1), Counter({"Jhin": 2}), [])
    assert new is not None and new.key not in ("ahri_alune", "classical_jhin")


def test_auto_pick_avoids_contested_comp_and_new_game_forgets() -> None:
    p = planner()
    first = p.update((2, 1), Counter(), [])
    assert first is not None
    p.set_contested({first.key: 2})
    second = p.update((2, 1), Counter(), [])
    assert second is not None and second.key != first.key
    p.reset()
    assert p.contested == {} and p.update((2, 1), Counter(), []).key == first.key  # type: ignore[union-attr]
