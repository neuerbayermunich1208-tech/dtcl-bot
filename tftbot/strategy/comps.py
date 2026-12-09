"""Đội hình meta (M5): nạp từ `data/comps/*.yaml`, chấm điểm theo tướng đang có, chọn và đổi bài.

Mỗi trận bot không cố định một bài: ở mỗi vòng mới, bộ chọn chấm điểm mọi đội hình dựa trên số
bản tướng bot đã có (tướng chính nặng điểm hơn), tướng chính đang có trong shop, và hạng đội hình.
Bài mới phải hơn bài đang theo một khoảng `margin` mới được đổi, khoảng này tăng dần theo giai đoạn
(đầu trận đổi dễ, cuối trận gần như khóa bài). Mọi lần chọn/đổi đều ghi lý do vào nhật ký giải thích.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from tftbot.utils.config_loader import ConfigError, EconomyProfile, load_yaml, resolve_path

log = logging.getLogger(__name__)
explain = logging.getLogger("tftbot.explain")

TIER_BONUS = {"S": 2.0, "A": 1.0, "B": 0.0, "C": -1.0}
ROLES = ("carry", "tank", "support")
STAGES = ("early", "mid", "late")
STAGE_VI = {"early": "đầu trận", "mid": "giữa trận", "late": "cuối trận"}


def stage_of(level: int) -> str:
    """Giai đoạn của đội hình theo cấp: tới cấp 5 là đầu trận, cấp 6–7 giữa trận, từ cấp 8 cuối trận."""
    return "early" if level <= 5 else "mid" if level <= 7 else "late"


@dataclass(frozen=True)
class CompUnit:
    """Một tướng trong đội hình."""

    name: str
    role: str = "support"
    core: bool = False
    pos: tuple[int, int] | None = None  # (hàng 1..4, cột 1..7); hàng 1 gần địch
    items: tuple[str, ...] = ()


@dataclass(frozen=True)
class Comp:
    """Một đội hình meta."""

    key: str
    name: str
    tier: str
    profile: str
    units: dict[str, CompUnit]
    early: tuple[str, ...] = ()
    components: tuple[str, ...] = ()
    augments: tuple[str, ...] = ()
    requires: dict[str, int] = field(default_factory=dict)
    plan: EconomyProfile | None = None  # lịch vận hành riêng của bài (mốc cấp, lúc roll); None = dùng hồ sơ `profile`
    source: str = ""                    # trang meta/hướng dẫn làm nguồn cho bài này
    updated: str = ""                   # ngày cập nhật gần nhất (YYYY-MM-DD)
    # Đội hình theo giai đoạn. Khóa là cấp ("4".."8": đội hình đúng cấp đó, như bảng "early boards" của trang
    # meta) hoặc tên giai đoạn (tên tướng theo thứ tự ưu tiên, cấp N dùng N tướng đầu): "early" cấp 4–5,
    # "mid" cấp 6–7, "late" cấp 8 (không ghi thì lấy 8 tướng đầu của `units`); cấp 9+ là `units`.
    boards: dict[str, tuple[str, ...]] = field(default_factory=dict)
    three_star: tuple[str, ...] = ()    # tướng cần lên 3 sao (bài reroll); không ghi thì lấy các tướng trong `requires`

    @property
    def star3(self) -> list[str]:
        """Tướng săn 3 sao: gặp là mua mọi bản, không bán bản nào khi chưa đủ 9."""
        return list(self.three_star) if self.three_star else list(self.requires)

    @property
    def core(self) -> list[str]:
        """Tướng chính phải có."""
        return [u.name for u in self.units.values() if u.core]

    @property
    def carries(self) -> list[str]:
        """Tướng chủ lực nhận đồ, theo thứ tự trong file."""
        return [u.name for u in self.units.values() if u.role == "carry"]

    def board_for(self, level: int) -> list[str]:
        """Đội hình nên đứng trên bàn ở cấp này (tối đa `level` tướng), theo giai đoạn đầu/giữa/cuối của bài."""
        stage = stage_of(level)
        if str(level) in self.boards:
            names = list(self.boards[str(level)])
        elif stage == "late":
            late = list(self.boards.get("late") or ())
            if level <= 8 and late:
                names = late
            else:
                names = list(self.units) + [n for n in late if n not in self.units]
        elif self.boards.get(stage):
            names = list(self.boards[stage])
        else:
            # không ghi đúng cấp này: lấy đội hình của cấp gần nhất trong cùng giai đoạn (cấp 3 dùng đội cấp 4)
            near = sorted(
                (int(k) for k in self.boards if k.isdigit() and stage_of(int(k)) == stage),
                key=lambda k: (abs(k - level), k),
            )
            names = list(self.boards[str(near[0])]) if near else []
        return names[: max(level, 0)]

    def board_span(self, name: str) -> int:
        """Tướng có mặt trong đội hình của bao nhiêu cấp (4–9); tướng của đội hình cuối tính là nhiều cấp."""
        if name in self.units:
            return 9
        return sum(1 for lv in range(4, 10) if name in self.board_for(lv))

    def stage_names(self, stage: str) -> list[str]:
        """Mọi tướng của một giai đoạn (đội hình ghi theo tên giai đoạn lẫn theo cấp)."""
        names = list(self.boards.get(stage) or ())
        for key in sorted(k for k in self.boards if k.isdigit() and stage_of(int(k)) == stage):
            names += [n for n in self.boards[key] if n not in names]
        return names

    @property
    def stage_units(self) -> set[str]:
        """Mọi tướng có mặt trong đội hình của một giai đoạn nào đó."""
        return {n for names in self.boards.values() for n in names}

    def wanted(self, stage: int, level: int | None = None) -> list[str]:
        """Tướng nên mua lúc này: đội hình cuối, cộng tướng chuyển tiếp đang cần.

        Tướng chuyển tiếp (đội hình đầu/giữa trận, không có trong đội hình cuối) chỉ mua khi thuộc đội hình của
        cấp hiện tại hoặc cấp kế tiếp: mua về là lên bàn được ngay. Trận thử 14: bot mua mọi tướng "giữ đầu trận"
        rồi để chật hàng chờ tới giai đoạn 4, nhiều tướng không bao giờ lên bàn. Qua giai đoạn rồi thì tướng
        chuyển tiếp không còn nằm trong danh sách, bộ não sẽ thay và bán dần.
        Không biết cấp (`level` None, cách gọi cũ) thì giai đoạn 2–3 lấy cả đội hình đầu và giữa trận."""
        names = list(self.units)
        names += [n for n in self.stage_names("late") if n not in names]
        if level is None:
            groups = (self.stage_names("early"), self.stage_names("mid")) if stage <= 3 else ()
        elif level < 8:
            # Đội hình cấp sau: chỉ lấy tướng còn dùng lâu (có ở từ 2 cấp trở lên). Trận thử 16: đội hình mỗi cấp của
            # Ahri Alune gần như khác hẳn nhau, bot ôm tướng của 2–3 đội hình cùng lúc nên hàng chờ đầy 9/9 ở 2-3.
            later = [n for n in self.board_for(level + 1) if self.board_span(n) >= 2]
            groups = (self.board_for(level), later)
        else:
            groups = ()
        for group in groups:
            names += [n for n in group if n not in names]
        if stage <= 2 or (level is None and stage <= 3):
            names += [n for n in self.early if n not in names]  # tướng giữ đầu trận: chỉ lúc vàng chưa quan trọng
        return names

    def item_plan(self) -> list[tuple[str, str]]:
        """(tướng, đồ) theo thứ tự ưu tiên: tướng chủ lực trước, rồi tank, rồi còn lại."""
        order = {"carry": 0, "tank": 1, "support": 2}
        units = sorted(self.units.values(), key=lambda u: (order.get(u.role, 3), not u.core))
        return [(u.name, it) for u in units for it in u.items]


def _comp_from_dict(key: str, data: dict, champions: Iterable[str], items: Iterable[str], profiles: Iterable[str]) -> Comp:
    champs = set(champions)
    item_names = set(items)
    errors: list[str] = []
    name = str(data.get("name") or key)
    tier = str(data.get("tier", "B")).upper()
    if tier not in TIER_BONUS:
        errors.append(f"tier '{tier}' phải là S/A/B/C")
    profile = str(data.get("profile", "fast8"))
    if profiles and profile not in profiles:
        errors.append(f"profile '{profile}' không có trong game.economy.profiles")
    units: dict[str, CompUnit] = {}
    for uname, u in (data.get("units") or {}).items():
        uname = str(uname)
        u = u or {}
        if champs and uname not in champs:
            errors.append(f"tướng '{uname}' không có trong data/champions.yaml")
        role = str(u.get("role", "support"))
        if role not in ROLES:
            errors.append(f"{uname}: role '{role}' phải là {'/'.join(ROLES)}")
        pos = u.get("pos")
        if pos is not None:
            if not (isinstance(pos, list) and len(pos) == 2 and 1 <= pos[0] <= 4 and 1 <= pos[1] <= 7):
                errors.append(f"{uname}: pos {pos} phải là [hàng 1-4, cột 1-7]")
                pos = None
            else:
                pos = (int(pos[0]), int(pos[1]))
        its = tuple(str(i) for i in (u.get("items") or []))
        for it in its:
            if item_names and it not in item_names:
                errors.append(f"{uname}: đồ '{it}' không có trong data/items.yaml (completed)")
        units[uname] = CompUnit(uname, role, bool(u.get("core", False)), pos, its)
    if not units:
        errors.append("chưa có tướng nào trong units")
    early = tuple(str(n) for n in (data.get("early") or []))
    for n in early:
        if champs and n not in champs:
            errors.append(f"early: tướng '{n}' không có trong data/champions.yaml")
    boards: dict[str, tuple[str, ...]] = {}
    for stage, names in (data.get("boards") or {}).items():
        stage = str(stage)
        if stage not in STAGES and not (stage.isdigit() and 1 <= int(stage) <= 10):
            errors.append(f"boards: '{stage}' phải là {'/'.join(STAGES)} hoặc một cấp 1-10")
            continue
        names = tuple(str(n) for n in (names or []))
        if stage.isdigit() and len(names) > int(stage):
            errors.append(f"boards.{stage}: {len(names)} tướng nhiều hơn số ô của cấp {stage}")
        for n in names:
            if champs and n not in champs:
                errors.append(f"boards.{stage}: tướng '{n}' không có trong data/champions.yaml")
        if len(set(names)) != len(names):
            errors.append(f"boards.{stage}: có tướng ghi hai lần")
        boards[str(stage)] = names
    requires = {str(k): int(v) for k, v in (data.get("requires") or {}).items()}
    three_star = tuple(str(n) for n in (data.get("three_star") or []))
    for n in three_star:
        if n not in units:
            errors.append(f"three_star: '{n}' phải là một tướng trong units")
    plan = None
    if data.get("plan"):
        try:
            plan = EconomyProfile(**data["plan"])
        except Exception as exc:  # pydantic ValidationError: báo gọn theo tên bài
            errors.append(f"plan: {exc}")
    if errors:
        raise ConfigError(f"Đội hình {key}:\n  - " + "\n  - ".join(errors))
    return Comp(
        key, name, tier, profile, units, early,
        tuple(str(c) for c in (data.get("components") or [])),
        tuple(str(a) for a in (data.get("augments") or [])),
        requires, plan, str(data.get("source") or ""), str(data.get("updated") or ""), boards, three_star,
    )


def load_comps(
    folder: str | Path = "data/comps",
    champions: Iterable[str] = (),
    items: Iterable[str] = (),
    profiles: Iterable[str] = (),
) -> list[Comp]:
    """Nạp mọi đội hình trong thư mục, kiểm tra tên tướng/đồ/hồ sơ kinh tế."""
    root = resolve_path(folder)
    champions, items, profiles = list(champions), list(items), list(profiles)
    comps = [
        _comp_from_dict(p.stem, load_yaml(p), champions, items, profiles) for p in sorted(root.glob("*.yaml"))
    ]
    log.info("Đã nạp %d đội hình: %s", len(comps), ", ".join(c.name for c in comps))
    return comps


def find_comp(comps: Iterable[Comp], key: str) -> Comp:
    """Tìm đội hình theo khóa file hoặc tên (không phân biệt hoa thường, dấu cách/gạch dưới như nhau)."""
    comps = list(comps)

    def norm(text: str) -> str:
        return "".join(c for c in text.lower() if c.isalnum())

    want = norm(key)
    exact = [c for c in comps if want in (norm(c.key), norm(c.name))]
    part = exact or [c for c in comps if want and (want in norm(c.key) or want in norm(c.name))]
    if len(part) != 1:
        have = ", ".join(f"{c.key} ({c.name})" for c in comps)
        problem = "không có" if not part else "khớp nhiều hơn một"
        raise ConfigError(f"Đội hình '{key}': {problem} trong danh sách. Các đội hình đang có: {have}")
    return part[0]


@dataclass(frozen=True)
class CompScore:
    """Điểm của một đội hình và các lý do chính."""

    comp: Comp
    score: float
    reasons: tuple[str, ...]


def score_comp(comp: Comp, owned: Counter, shop: Iterable[str | None], stage: int) -> CompScore:
    """Chấm điểm một đội hình theo tướng đã có, tướng chính trong shop và hạng đội hình."""
    reasons: list[str] = []
    for name, need in comp.requires.items():
        if owned[name] < need:
            return CompScore(comp, float("-inf"), (f"cần {need} {name}, mới có {owned[name]}",))
    score = TIER_BONUS[comp.tier]
    for u in comp.units.values():
        n = min(owned[u.name], 3)
        if n:
            score += n * (3.0 if u.core else 1.5)
            reasons.append(f"có {owned[u.name]} {u.name}")
    if stage <= 3:
        opener = list(dict.fromkeys([*comp.stage_names("early"), *comp.stage_names("mid"), *comp.early]))
        for name in opener:
            if name not in comp.units and owned[name]:
                score += min(owned[name], 3) * 1.0
                reasons.append(f"có {owned[name]} {name} (giữ đầu trận)")
    for name in shop:
        if name and name in comp.units and comp.units[name].core:
            score += 0.5
            reasons.append(f"shop có {name}")
    return CompScore(comp, score, tuple(reasons))


@dataclass
class CompPlanner:
    """Chọn đội hình theo trận và đổi bài khi bài khác hợp hơn hẳn."""

    comps: list[Comp]
    margins: dict[int, float] = field(default_factory=lambda: {2: 2.0, 3: 3.0, 4: 6.0})
    lock_stage: int = 5  # từ giai đoạn này không đổi bài nữa
    lose_lock: int = 3   # từ giai đoạn 3, thua liền bấy nhiêu trận thì chốt bài đang theo (không đổi qua lại)
    current: Comp | None = None
    pinned: Comp | None = None  # đội hình người chơi chọn trước trận: theo bài này, chỉ đổi khi bị tranh
    contest_limit: int = 2       # từ bấy nhiêu đối thủ chơi cùng bài thì coi là bị tranh: đổi bài
    contest_penalty: float = 3.0  # điểm trừ cho mỗi đối thủ đang chơi một bài, khi chấm bài để chọn
    contested: dict[str, int] = field(default_factory=dict)  # khóa bài -> số đối thủ đang chơi bài đó (soi sân)
    _last_round: tuple[int, int] | None = None
    _unpinned: bool = False      # trận này đã bỏ bài chọn trước vì bị tranh
    _contest_dirty: bool = False

    def reset(self) -> None:
        """Sang trận mới: chưa chọn bài."""
        self.current = None
        self._last_round = None
        self.contested = {}
        self._unpinned = False
        self._contest_dirty = False

    def set_contested(self, counts: Mapping[str, int]) -> None:
        """Ghi kết quả soi sân: mỗi bài đang có bao nhiêu đối thủ chơi (xem `strategy.scout.count_contested`)."""
        counts = {k: n for k, n in counts.items() if n > 0}
        if counts != self.contested:
            self.contested = counts
            self._contest_dirty = True

    def _pivot_if_contested(self, scores: list[CompScore], stage: int, rnd_text: str) -> bool:
        """Bài đang theo bị từ `contest_limit` đối thủ tranh (trước giai đoạn chốt bài): đổi sang bài điểm cao nhất
        không bị tranh, kể cả khi bài đang theo là bài người chơi chọn trước trận. Tướng của bài cũ sẽ bị thay dần
        và bán như tướng lấp. Từ giai đoạn chốt bài thì giữ bài: đổi lúc đó không kịp lên đội hình mới."""
        cur = self.current
        if cur is None or stage >= self.lock_stage:
            return False
        rivals = self.contested.get(cur.key, 0)
        if rivals < self.contest_limit:
            return False
        options = [s for s in scores if s.comp.key != cur.key and s.score != float("-inf")
                   and self.contested.get(s.comp.key, 0) < self.contest_limit]
        if not options:
            explain.info("[%s] Bài %s đang bị %d người chơi khác tranh nhưng không có bài nào khác chơi được: giữ bài",
                         rnd_text, cur.name, rivals)
            return False
        best = options[0]
        explain.info("[%s] Bài %s đang bị %d người chơi khác tranh: đổi sang %s (điểm %.1f%s)", rnd_text, cur.name,
                     rivals, best.comp.name, best.score, ": " + ", ".join(best.reasons) if best.reasons else "")
        self.current = best.comp
        self._unpinned = True
        return True

    def pin(self, key: str | None) -> Comp | None:
        """Chốt đội hình theo khóa file (vd. `ahri_alune`) hoặc tên hiển thị; None hoặc "auto" để bot tự chọn."""
        if not key or key.strip().lower() == "auto":
            self.pinned = None
            return None
        self.pinned = find_comp(self.comps, key)
        return self.pinned

    def margin(self, stage: int) -> float:
        """Khoảng điểm bài mới phải hơn bài hiện tại để được đổi."""
        if stage >= self.lock_stage:
            return float("inf")
        return self.margins.get(stage, min(self.margins.values()) if stage < min(self.margins) else 6.0)

    def update(
        self, rnd: tuple[int, int] | None, owned: Counter, shop: Iterable[str | None], streak: int = 0
    ) -> Comp | None:
        """Gọi mỗi nhịp; chỉ chấm lại khi sang vòng mới (hoặc chưa có bài).

        `streak` < 0 là chuỗi thua. Flowchart của người chơi giỏi: đang thua chuỗi thì chốt một bài mạnh,
        không đổi qua lại (đổi bài lúc thua chuỗi tốn vàng và máu)."""
        if not self.comps:
            return None
        pinned = self.pinned is not None and not self._unpinned
        if pinned and self.current is not self.pinned:
            self.current = self.pinned
            assert self.pinned is not None
            explain.info("Chơi bài %s: người chơi đã chọn trước trận, chỉ đổi khi bị tranh bài", self.pinned.name)
        dirty, self._contest_dirty = self._contest_dirty, False
        if not dirty and (pinned or (self.current is not None and rnd == self._last_round)):
            return self.current
        self._last_round = rnd
        stage = rnd[0] if rnd else 1
        shop = list(shop)

        def scored(c: Comp) -> CompScore:
            s = score_comp(c, owned, shop, stage)
            rivals = self.contested.get(c.key, 0)
            if not rivals or s.score == float("-inf"):
                return s
            return CompScore(c, s.score - self.contest_penalty * rivals, (*s.reasons, f"{rivals} người khác đang chơi"))

        scores = sorted((scored(c) for c in self.comps), key=lambda s: (s.score, TIER_BONUS[s.comp.tier]), reverse=True)
        rnd_text = f"{rnd[0]}-{rnd[1]}" if rnd else "?"
        if self._pivot_if_contested(scores, stage, rnd_text) or pinned:
            return self.current
        best = scores[0]
        if best.score == float("-inf"):
            return self.current
        if self.current is None:
            self.current = best.comp
            why = ", ".join(best.reasons) or "chưa có tướng nào, chọn bài hạng cao"
            explain.info("[%s] Chọn bài %s (điểm %.1f): %s", rnd_text, best.comp.name, best.score, why)
            return self.current
        cur = next(s for s in scores if s.comp.key == self.current.key)
        locked = stage >= 3 and self.lose_lock > 0 and -streak >= self.lose_lock
        if best.comp.key != self.current.key and locked:
            if best.score > cur.score + self.margin(stage):
                explain.info("[%s] Thua chuỗi %d: chốt bài %s, không đổi sang %s", rnd_text, -streak,
                             self.current.name, best.comp.name)
            return self.current
        if best.comp.key != self.current.key and best.score > cur.score + self.margin(stage):
            explain.info(
                "[%s] Đổi bài %s (%.1f) -> %s (%.1f): %s",
                rnd_text, self.current.name, cur.score, best.comp.name, best.score, ", ".join(best.reasons),
            )
            self.current = best.comp
        return self.current


MAX_ECON_AUGMENTS = 2  # hướng dẫn: đừng lấy toàn lõi kinh tế, cân bằng với lõi chiến đấu
ECON_RANK = 2.5  # lõi cho vàng chưa có trong danh sách: xếp ngay sau 3 lõi chung mạnh nhất


def is_econ(title: str) -> bool:
    """Lõi cho vàng (vd. "Gain 28 Gold", "Silver Destiny+") đáng giữ dù chưa có trong danh sách."""
    t = title.lower()
    return "gold" in t or "destiny" in t


def pick_augment(
    titles: list[str | None], comp: Comp | None, generic: Iterable[str], econ_taken: int = 0
) -> tuple[int, str]:
    """Chọn 1 trong 3 lõi: ưu tiên lõi của bài đang theo, rồi danh sách chung; không biết thì chọn giữa.

    `titles`: tên đã đọc (đã sửa theo danh sách tên lõi biết trước), None nếu đọc không ra.
    Trả về (vị trí 0..2, lý do).
    """
    generic = list(generic)
    best: tuple[tuple[int, int], int, str] | None = None
    for i, t in enumerate(titles):
        if not t:
            continue
        if is_econ(t) and econ_taken >= MAX_ECON_AUGMENTS:
            continue  # đã đủ lõi cho vàng, kể cả lõi vàng có trong danh sách chung hay của bài
        if comp and t in comp.augments:
            key = (0, comp.augments.index(t))
            why = f"lõi hợp bài {comp.name}"
        elif t in generic:
            key = (1, generic.index(t))
            why = "lõi mạnh chung cho mọi bài"
        elif is_econ(t) and econ_taken < MAX_ECON_AUGMENTS:
            key = (1, ECON_RANK)
            why = "lõi cho vàng"
        else:
            continue
        if best is None or key < best[0]:
            best = (key, i, f"{t}: {why}")
    if best is None:
        known = ", ".join(t for t in titles if t) or "không đọc được tên"
        return 1, f"không có lõi nào trong danh sách ({known}): chọn thẻ giữa"
    return best[1], best[2]


def augment_decision(
    titles: list[str | None],
    comp: Comp | None,
    generic: Iterable[str],
    rerolled: set[int],
    good_generic: int = 20,
    econ_taken: int = 0,
) -> tuple[str, int, str]:
    """Chọn lõi, hoặc quay lại một thẻ chưa hợp: trả về ("pick" | "reroll", vị trí thẻ, lý do).

    Có lõi của bài đang theo thì chọn luôn. Không có thì quay thẻ tệ nhất (tên lạ, hoặc lõi chung xếp sau
    `good_generic`) mà chưa quay; mỗi thẻ quay tối đa một lần. Hết thẻ để quay thì chọn như `pick_augment`.
    """
    generic = list(generic)
    if comp and any(t in comp.augments for t in titles if t):
        idx, why = pick_augment(titles, comp, generic, econ_taken)
        return "pick", idx, why
    if not any(titles):
        idx, why = pick_augment(titles, comp, generic, econ_taken)
        return "pick", idx, why

    def badness(i: int) -> float:
        t = titles[i]
        if t and is_econ(t) and econ_taken < MAX_ECON_AUGMENTS:
            return ECON_RANK
        if not t or t not in generic:
            return 1000
        return generic.index(t)

    cands = [i for i in range(len(titles)) if i not in rerolled and badness(i) >= good_generic]
    if cands:
        i = max(cands, key=badness)
        return "reroll", i, f"quay thẻ {i + 1} ({titles[i] or 'không đọc được'}): không hợp bài và không nằm trong nhóm lõi mạnh"
    idx, why = pick_augment(titles, comp, generic, econ_taken)
    return "pick", idx, why
