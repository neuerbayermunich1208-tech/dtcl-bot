"""Bảng chấm các bước cơ bản của một trận, đọc từ file log chính (`logs/<instance>/<ngày>.log`).

Mục đích: sau mỗi trận thấy ngay bước cơ bản nào chưa chạy (đọc máu, đủ quân trên bàn, lên cấp, roll,
tiêu vàng trước khi bị loại, ghép đồ, bán nhầm tướng, chọn lõi), thay vì dò từng lỗi trong log. Chỉ khi
bảng này đạt hết mới nên thêm chiến thuật mới.

Chạy: `python -m tftbot scorecard` (trận cuối trong log mới nhất), `--game 2` (trận thứ 2 trong file),
`--log <file>`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

Round = tuple[int, int]

NEW_GAME = "Bộ não: bắt đầu trận mới"
STATE = re.compile(
    r"Trạng thái: vòng (\S+) \| vàng (\S+) \| cấp (\S+) \| xp .*? \| máu (\S+) \| bàn (\d+) \| địch (\d+) \| chờ (\d+)/(\d+)"
    r"(?:.*\| sổ bàn (\d+))?"
)
HP = re.compile(r"brain: Máu: (\d+)")
BENCH_ITEMS = re.compile(r"Bệ đồ: (\d+) món")
# cấp tối thiểu nên có khi kết thúc vòng (mốc lỏng, đúng cho mọi hồ sơ kể cả bài reroll)
LEVEL_MIN: dict[Round, int] = {(2, 5): 4, (3, 2): 5, (4, 2): 7, (5, 1): 8}


@dataclass
class Check:
    name: str
    ok: bool | None  # None = không đủ dữ liệu để chấm
    detail: str


@dataclass
class RoundStats:
    level: int = 0
    board: int = 0        # số tướng trên bàn nhiều nhất thấy được lúc không có địch
    bench: int = 0        # hàng chờ lúc đó
    planning: bool = False


@dataclass
class Scorecard:
    last_round: Round | None = None
    checks: list[Check] = field(default_factory=list)

    @property
    def passed(self) -> int:
        return sum(1 for c in self.checks if c.ok)

    @property
    def failed(self) -> list[Check]:
        return [c for c in self.checks if c.ok is False]

    def render(self) -> str:
        rnd = f"{self.last_round[0]}-{self.last_round[1]}" if self.last_round else "?"
        graded = [c for c in self.checks if c.ok is not None]
        lines = [f"Bảng chấm bước cơ bản (trận tới vòng {rnd}): đạt {self.passed}/{len(graded)}"]
        for c in self.checks:
            mark = "ĐẠT " if c.ok else "CHƯA" if c.ok is False else " ?  "
            lines.append(f"  [{mark}] {c.name}: {c.detail}")
        return "\n".join(lines)


def split_games(lines: list[str]) -> list[list[str]]:
    """Cắt log thành từng trận theo dòng 'bắt đầu trận mới'; bỏ các đoạn không có vòng đấu nào."""
    games: list[list[str]] = [[]]
    for line in lines:
        if NEW_GAME in line:
            games.append([])
        games[-1].append(line)
    return [g for g in games if any(STATE.search(x) and _round(STATE.search(x).group(1)) for x in g)]  # type: ignore[union-attr]


def _round(text: str) -> Round | None:
    m = re.fullmatch(r"(\d)-(\d)", text)
    return (int(m.group(1)), int(m.group(2))) if m else None


def _num(text: str) -> int | None:
    return int(text) if text.isdigit() else None


def _rt(rnd: Round) -> str:
    return f"{rnd[0]}-{rnd[1]}"


def score_game(lines: list[str]) -> Scorecard:
    """Chấm một trận từ các dòng log của trận đó."""
    rounds: dict[Round, RoundStats] = {}
    cur: Round | None = None
    level = 0
    last_gold: int | None = None
    hp_reads: list[tuple[Round | None, int]] = []
    rolls = xp_buys = roll_blocked = xp_blocked = 0
    sold_unknown = sold = 0
    items_ok = items_fail = 0
    bench_items: int | None = None
    aug_picks = aug_blind = 0
    streak_lines = 0
    places = place_fail = repositions = swaps = 0
    for line in lines:
        if m := STATE.search(line):
            rnd = _round(m.group(1))
            if rnd is not None and (cur is None or rnd >= cur):
                cur = rnd
            if (g := _num(m.group(2))) is not None:
                last_gold = g
            if (lv := _num(m.group(3))) is not None and 1 <= lv <= 10:
                level = max(level, lv)
            if cur is not None:
                rs = rounds.setdefault(cur, RoundStats())
                rs.level = max(rs.level, level)
                board, enemies, bench = int(m.group(5)), int(m.group(6)), int(m.group(7))
                book = int(m.group(9)) if m.group(9) else 0
                if enemies == 0 and board > 0:
                    board = max(board, book)  # thanh máu hay đếm thiếu khi bị che: lấy thêm sổ ghi của bot
                    rs.planning = True
                    if board >= rs.board:
                        rs.board, rs.bench = board, bench
            continue
        if m := HP.search(line):
            hp_reads.append((cur, int(m.group(1))))
        elif "Chạm roll (" in line:
            rolls += 1
        elif "Chạm mua XP (" in line:
            xp_buys += 1
        elif "Bấm roll mà vàng không giảm" in line:
            roll_blocked += 1
        elif "Bấm buy_xp mà vàng không giảm" in line:
            xp_blocked += 1
        elif "Kéo bán " in line:
            sold += 1
            sold_unknown += "Kéo bán ? " in line or "Kéo bán None " in line
        elif re.search(r"explain: \[\S+\] Ghép (?!tạm)", line):
            items_ok += 1
        elif "không rời bệ" in line:
            items_fail += 1
        elif m := BENCH_ITEMS.search(line):
            bench_items = int(m.group(1))
        elif "explain: Chọn lõi" in line:
            aug_picks += 1
            aug_blind += "không có lõi nào trong danh sách" in line
        elif "Vòng trước " in line:
            streak_lines += 1
        elif "Kéo đưa tướng ô chờ" in line:
            places += 1
        elif "Đặt tướng lên ô" in line and "không ăn" in line:
            place_fail += 1
        elif "về vị trí của bài" in line:
            repositions += 1
        elif "Kéo đổi " in line:
            swaps += 1

    card = Scorecard(last_round=cur)
    add = card.checks.append
    played = sorted(r for r in rounds if r[0] >= 2)
    reached4 = cur is not None and cur >= (4, 1)

    # 1. Đọc máu
    if hp_reads:
        last_rnd, last_hp = hp_reads[-1]
        late = last_rnd is not None and cur is not None and (cur[0] - last_rnd[0]) * 7 + cur[1] - last_rnd[1] <= 3
        add(Check(
            "Đọc máu", len(hp_reads) >= 4 and late,
            f"{len(hp_reads)} lần, lần cuối {last_hp} máu ở vòng {_rt(last_rnd) if last_rnd else '?'}",
        ))
    else:
        add(Check("Đọc máu", False, "cả trận không đọc được máu lần nào"))

    # 2. Bàn đủ quân theo cấp
    pvp = [r for r in played if r[1] != 4 and rounds[r].planning and rounds[r].level]
    short = [r for r in pvp if rounds[r].board < rounds[r].level]
    if pvp:
        worst = ", ".join(
            f"{_rt(r)} bàn {rounds[r].board}/cấp {rounds[r].level} (chờ {rounds[r].bench})" for r in short[:4]
        )
        add(Check(
            "Bàn đủ quân theo cấp", len(short) <= 0.2 * len(pvp),
            f"thiếu quân {len(short)}/{len(pvp)} vòng" + (f": {worst}" if short else ""),
        ))
    else:
        add(Check("Bàn đủ quân theo cấp", None, "không có dòng trạng thái lúc chuẩn bị"))

    # Kéo tướng: một trận chỉ cần khoảng 15–25 lần đưa tướng lên bàn; nhiều hơn hẳn là kéo đi kéo lại
    add(Check(
        "Đưa tướng lên bàn không lặp", places <= 30 and place_fail <= 5,
        f"{places} lần đưa lên ({place_fail} lần không ăn), {repositions} lần xếp lại vị trí, {swaps} lần đổi tướng",
    ))

    # 3. Lên cấp
    lv_fail, lv_seen = [], []
    for rnd, need in LEVEL_MIN.items():
        at = [r for r in rounds if r >= rnd and r[0] == rnd[0]]
        if not at:
            continue
        got = rounds[min(at)].level
        lv_seen.append(f"{_rt(rnd)} cấp {got}")
        if got < need:
            lv_fail.append(f"{_rt(rnd)} cấp {got} (cần {need})")
    if lv_seen:
        add(Check("Lên cấp đúng mốc", not lv_fail, "; ".join(lv_fail) if lv_fail else ", ".join(lv_seen)))
    else:
        add(Check("Lên cấp đúng mốc", None, "trận chưa tới mốc nào"))

    # 4. Roll
    if reached4:
        add(Check("Có roll tìm tướng", rolls >= 8, f"{rolls} lần roll, {xp_buys} lần mua XP"))
    else:
        add(Check("Có roll tìm tướng", None, f"{rolls} lần roll (trận chưa tới giai đoạn 4)"))
    add(Check(
        "Roll/XP không bị chặn nhầm", roll_blocked <= 2 and xp_blocked <= 2,
        f"roll bị chặn {roll_blocked} lần, XP bị chặn {xp_blocked} lần",
    ))

    # 5. Vàng còn lại
    if last_gold is None:
        add(Check("Tiêu hết vàng trước khi bị loại", None, "không đọc được vàng"))
    else:
        add(Check("Tiêu hết vàng trước khi bị loại", last_gold <= 10, f"còn {last_gold} vàng ở lần đọc cuối"))

    # 6. Bán nhầm tướng
    add(Check("Không bán tướng chưa rõ tên", sold_unknown <= 2, f"bán '?' {sold_unknown} lần trên {sold} lần bán"))

    # 7. Đồ
    if items_ok or items_fail:
        add(Check(
            "Ghép đồ", items_ok >= 3 and items_fail <= items_ok + 2,
            f"ghép được {items_ok} món, kéo hỏng {items_fail} lần",
        ))
    else:
        add(Check("Ghép đồ", False if reached4 else None, "không ghép được món nào"))
    if bench_items is not None:
        add(Check("Đồ không nằm phí trên bệ", bench_items <= 2, f"còn {bench_items} món trên bệ ở lần đọc cuối"))
    else:
        add(Check("Đồ không nằm phí trên bệ", None, "log chưa có dòng 'Bệ đồ' (bản cũ)"))

    # 8. Lõi
    if aug_picks:
        add(Check("Chọn lõi có căn cứ", aug_blind <= 1, f"{aug_picks} lõi, {aug_blind} lần chọn thẻ giữa vì không biết lõi nào"))
    else:
        add(Check("Chọn lõi có căn cứ", None, "không thấy dòng chọn lõi"))

    # 9. Chuỗi thắng/thua
    add(Check("Biết chuỗi thắng/thua", streak_lines >= 3 if played else None, f"ghi được {streak_lines} kết quả vòng"))
    return card


def latest_log(log_dir: Path) -> Path | None:
    """File log chính mới nhất (không lấy nhật ký giải thích)."""
    files = sorted(
        (p for p in log_dir.rglob("*.log") if not p.name.endswith("_giai_thich.log")),
        key=lambda p: p.stat().st_mtime, reverse=True,
    )
    for p in files:  # bỏ qua file log không có trận nào (vd. log của lệnh khác)
        if "Trạng thái: vòng" in p.read_text(encoding="utf-8", errors="replace"):
            return p
    return None


def score_file(path: Path, game: int = -1) -> Scorecard | None:
    """Chấm trận thứ `game` trong file (1 = trận đầu, -1 = trận cuối)."""
    games = split_games(path.read_text(encoding="utf-8", errors="replace").splitlines())
    if not games:
        return None
    idx = game - 1 if game > 0 else game
    if not -len(games) <= idx < len(games):
        return None
    return score_game(games[idx])
