"""Bảng chấm các bước cơ bản của một trận, đọc từ file log chính (`logs/<instance>/<ngày>.log`).

Bảng xếp theo đúng 9 bước cơ bản người chơi nêu (2026-12-08): mua, bán, kiểm tra máu, nâng cấp, hệ/tộc,
ghép đồ hợp đội hình, ghép đồ tạm giữ máu, bán tướng khi không cần, xếp vị trí theo vai trò. Mỗi bước có
một hay nhiều mục nhỏ; bước đạt khi MỌI mục nhỏ đều chấm được và đạt (còn mục chưa chấm được thì bước để "?").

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
# giờ ở đầu dòng: log file có mili giây ("19:00:00,123"), log màn hình lưu lại thì chỉ tới giây ("21:32:45 [INFO]")
STAMP = re.compile(r"(\d\d):(\d\d):(\d\d)(?:[,.](\d{3}))?")
TRAITS = re.compile(r"Hệ đang kích trên bàn \((\d+) tướng: (.*)\)")
LINES = re.compile(r"Vị trí trên bàn: .*\| sai hàng (\d+)")
STEPS = {
    1: "Mua", 2: "Bán", 3: "Kiểm tra máu", 4: "Nâng cấp lv", 5: "Hệ/tộc của mùa hiện tại",
    6: "Ghép đồ phù hợp với đội hình", 7: "Ghép đồ tạm giữ máu", 8: "Bán tướng khi không cần",
    9: "Xếp vị trí theo vai trò",
}
BENCH_ITEMS = re.compile(r"Bệ đồ: (\d+) món")
KEY_UNITS = re.compile(r"Chủ lực của bài .*?: (.+)$")
SHOP_NAMES = re.compile(r"\| shop: (.+)$")
UNITS_LINE = re.compile(r"Quân: bàn (.*) \| chờ (.*)$")
# cấp tối thiểu nên có khi kết thúc vòng (mốc lỏng, đúng cho mọi hồ sơ kể cả bài reroll)
LEVEL_MIN: dict[Round, int] = {(2, 5): 4, (3, 2): 5, (4, 2): 7, (5, 1): 8}


@dataclass
class Check:
    name: str
    ok: bool | None  # None = không đủ dữ liệu để chấm
    detail: str
    step: int = 0    # thuộc bước cơ bản nào (1..9, xem STEPS); 0 = ngoài 9 bước


@dataclass
class RoundStats:
    level: int = 0
    board: int = 0        # số tướng trên bàn nhiều nhất thấy được lúc không có địch
    bench: int = 0        # hàng chờ lúc đó
    planning: bool = False
    bench_full: bool = False   # có lúc chuẩn bị hàng chờ đầy
    bench_items: int = 0       # số món nhiều nhất nằm trên bệ đồ trong vòng
    traits: int | None = None  # số hệ đang kích ở dòng ghi cuối của vòng
    wrong_line: int | None = None  # số tướng đứng sai hàng ở dòng ghi cuối của vòng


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

    def step_ok(self, step: int) -> bool | None:
        """Một bước chưa đạt khi có mục nhỏ chưa đạt; đạt khi mọi mục nhỏ đều chấm được và đạt; còn lại là None
        (còn mục chưa chấm được: chưa đủ căn cứ để nói bước đó đạt)."""
        marks = [c.ok for c in self.checks if c.step == step]
        if any(m is False for m in marks):
            return False
        return True if marks and all(marks) else None

    @property
    def steps_passed(self) -> int:
        return sum(1 for s in STEPS if self.step_ok(s))

    def render(self) -> str:
        rnd = f"{self.last_round[0]}-{self.last_round[1]}" if self.last_round else "?"
        graded = [c for c in self.checks if c.ok is not None]
        lines = [
            f"Bảng chấm 9 bước cơ bản (trận tới vòng {rnd}): đạt {self.steps_passed}/{len(STEPS)} bước"
            f" ({self.passed}/{len(graded)} mục nhỏ)"
        ]

        def mark(ok: bool | None) -> str:
            return "ĐẠT " if ok else "CHƯA" if ok is False else " ?  "

        for step, title in STEPS.items():
            lines.append(f"{step}. [{mark(self.step_ok(step))}] {title}")
            for c in self.checks:
                if c.step == step:
                    lines.append(f"     [{mark(c.ok)}] {c.name}: {c.detail}")
        extra = [c for c in self.checks if c.step == 0]
        if extra:
            lines.append("Ngoài 9 bước:")
            lines += [f"     [{mark(c.ok)}] {c.name}: {c.detail}" for c in extra]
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


def _stamp(line: str) -> float | None:
    """Giây trong ngày của dòng log (đủ để đo khoảng cách giữa hai thao tác gần nhau)."""
    m = STAMP.search(line[:40])
    if not m:
        return None
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4) or 0) / 1000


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
    buys = comp_buys = buy_fail = 0
    temp_items = sold_filler = sold_allin = looks = orb_taps = 0
    roll_at: float | None = None
    roll_gaps: list[float] = []
    roll_open = False          # vừa roll, chưa mua gì từ shop đó
    rolls_with_buy = 0
    missed_up = missed_poor = 0
    orb_sweeps: list[float] = []   # giây cho mỗi lượt nhặt hết cầu
    orb_left = 0                   # lượt nhặt dừng giữa chừng vẫn còn cầu
    hunt: dict[str, int] = {}      # tướng săn 3 sao -> số bản cao nhất đã có
    key_units: set[str] = set()    # chủ lực / tướng chính của bài (dòng "Chủ lực của bài ...")
    key_seen: dict[tuple, int] = {}   # (vòng, tướng) -> vàng lúc thấy trong shop
    key_bought: dict[str, int] = {}   # tướng -> số bản đã mua
    key_bought_round: set[tuple] = set()
    carry_benched: set[tuple] = set()  # (vòng, tướng): chủ lực nằm hàng chờ mà không có trên bàn
    three_done: list[str] = []
    new_log = False            # log của bản có ghi hệ/vị trí/bỏ lỡ bản lên sao (từ 84f3bac)
    for line in lines:
        if m := KEY_UNITS.search(line):
            key_units = {n.strip() for n in m.group(1).split(",") if n.strip()}
        if key_units and cur is not None:
            if (m := STATE.search(line)) and (sm := SHOP_NAMES.search(line)) and sm.group(1) != "đóng":
                gold_now = _num(m.group(2))
                here = _round(m.group(1)) or cur
                for n in (x.strip() for x in sm.group(1).split(",")):
                    if n in key_units and gold_now is not None and key_bought.get(n, 0) < 3:
                        key_seen[(here, n)] = max(key_seen.get((here, n), 0), gold_now)
            elif m := re.search(r"\[(\S+)\] Mua (.+?):", line):
                n = m.group(2)
                key_bought[n] = key_bought.get(n, 0) + 1
                key_bought_round.add((_round(m.group(1)) or cur, n))
            elif (m := UNITS_LINE.search(line)) and cur[0] >= 2:
                board_n = {x.strip() for x in m.group(1).split(",")}
                for n in (x.strip() for x in m.group(2).split(",")):
                    if n in key_units and n not in board_n:
                        carry_benched.add((cur, n))
                carry_benched -= {(cur, n) for n in board_n}
        if m := re.search(r"săn 3 sao (.+?): có (\d+)/9 bản", line):
            hunt[m.group(1)] = max(hunt.get(m.group(1), 0), int(m.group(2)))
        if ": Chạm " in line or ": Kéo " in line:
            t = _stamp(line)
            if roll_at is not None and t is not None and 0 <= t - roll_at <= 15:
                roll_gaps.append(t - roll_at)  # từ lúc bấm roll tới thao tác kế tiếp (mua hoặc roll tiếp)
            roll_at = t if "Chạm roll (" in line else None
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
                    rs.bench_full = rs.bench_full or bench >= int(m.group(8))
                    if board >= rs.board:
                        rs.board, rs.bench = board, bench
            continue
        if m := HP.search(line):
            hp_reads.append((cur, int(m.group(1))))
        elif "Chạm roll (" in line:
            rolls += 1
            roll_open = True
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
        elif re.search(r"explain: \[\S+\] Ghép tạm", line):
            temp_items += 1
        elif re.search(r"explain: \[\S+\] Mua ", line):
            buys += 1
            comp_buys += "của bài" in line
            rolls_with_buy += roll_open
            roll_open = False
        elif m := re.search(r"\] Lên 3 sao (.+?) \(", line):
            three_done.append(m.group(1))
        elif m := re.search(r"Nhặt hết cầu sau ([\d.,]+) giây", line):
            orb_sweeps.append(float(m.group(1).replace(",", ".")))
        elif re.search(r"Dừng nhặt cầu sau .*, còn \d+ quả", line):
            orb_left += 1
        elif "Bỏ lỡ bản lên sao" in line:
            new_log = True
            if "thiếu vàng" in line:
                missed_poor += 1
            else:
                missed_up += 1
        elif re.search(r"brain: Mua .* không được", line):
            buy_fail += 1
        elif "explain: Bán " in line:
            sold_filler += "tướng lấp vừa được" in line
            sold_allin += "all in" in line
        elif m := TRAITS.search(line):
            new_log = True
            if cur is not None:
                text = m.group(2)
                rounds.setdefault(cur, RoundStats()).traits = 0 if "chưa kích" in text else len(text.split(", "))
        elif m := LINES.search(line):
            if cur is not None:
                rounds.setdefault(cur, RoundStats()).wrong_line = int(m.group(1))
        elif "Hạ shop để nhìn quanh sân" in line and "explain" in line:
            looks += 1
        elif "Chạm nhặt quả cầu" in line:
            orb_taps += 1
        elif "không rời bệ" in line:
            items_fail += 1
        elif m := BENCH_ITEMS.search(line):
            bench_items = int(m.group(1))
            if cur is not None:
                rs = rounds.setdefault(cur, RoundStats())
                rs.bench_items = max(rs.bench_items, bench_items)
        elif "explain: Chọn lõi" in line:
            aug_picks += 1
            aug_blind += "không có lõi nào trong danh sách" in line
        elif "Vòng trước " in line:
            streak_lines += 1
        elif "Kéo đưa tướng ô chờ" in line:
            places += 1
        elif "Đặt tướng lên ô" in line and "không ăn" in line:
            place_fail += 1
        elif "về vị trí của bài" in line or ("explain" in line and "đang đứng sai hàng" in line):
            repositions += 1
        elif "Kéo đổi " in line:
            swaps += 1

    card = Scorecard(last_round=cur)
    add = card.checks.append
    played = sorted(r for r in rounds if r[0] >= 2)
    reached4 = cur is not None and cur >= (4, 1)
    med = sorted(roll_gaps)[len(roll_gaps) // 2] if roll_gaps else None

    # ---- 1. Mua ----
    pvp = [r for r in played if r[1] != 4 and rounds[r].planning and rounds[r].level]
    short = [r for r in pvp if rounds[r].board < rounds[r].level]
    if pvp:
        worst = ", ".join(
            f"{_rt(r)} bàn {rounds[r].board}/cấp {rounds[r].level} (chờ {rounds[r].bench})" for r in short[:4]
        )
        add(Check(
            "Bàn đủ quân theo cấp", len(short) <= 0.2 * len(pvp),
            f"thiếu quân {len(short)}/{len(pvp)} vòng" + (f": {worst}" if short else ""), 1,
        ))
    else:
        add(Check("Bàn đủ quân theo cấp", None, "không có dòng trạng thái lúc chuẩn bị", 1))
    if buys:
        add(Check(
            "Mua tướng của bài", comp_buys >= 0.5 * buys and buy_fail <= 3,
            f"{buys} lần mua, {comp_buys} lần là tướng của bài, {buy_fail} lần bấm mua không ăn", 1,
        ))
    else:
        add(Check("Mua tướng của bài", False if played else None, "không mua tướng nào", 1))
    if med is not None and len(roll_gaps) >= 5:
        add(Check("Mua nhanh lúc roll", med <= 1.0,
                  f"từ lúc bấm roll tới thao tác kế tiếp: trung vị {med:.1f} giây ({len(roll_gaps)} lần đo)", 1))
    elif rolls >= 5:
        add(Check("Mua nhanh lúc roll", None,
                  f"có {rolls} lần roll nhưng log không có giờ của từng thao tác nên không đo được", 1))
    else:
        add(Check("Mua nhanh lúc roll", None, f"mới roll {rolls} lần, chưa đủ để đo", 1))
    # Roll là để mua: roll nhiều mà gần như không mua gì là roll bừa hoặc bỏ lỡ tướng (trận thử 14: 27 lần roll ở
    # 4-5/4-6 chỉ mua 1 tướng, hai lần bỏ qua bản thứ 3 của Kayn).
    if rolls >= 10:
        add(Check("Roll có mua được tướng", rolls_with_buy >= 0.25 * rolls,
                  f"{rolls} lần roll, {rolls_with_buy} lần có mua tướng ngay sau đó", 1))
    else:
        add(Check("Roll có mua được tướng", True if played else None, f"mới roll {rolls} lần", 1))
    if new_log:
        add(Check("Không bỏ lỡ bản lên sao", missed_up <= 1,
                  f"{missed_up} lần thấy bản thứ 3 trong shop, đủ vàng mà không mua; {missed_poor} lần vì thiếu vàng", 1))
    else:
        add(Check("Không bỏ lỡ bản lên sao", None, "log chưa có dòng 'Bỏ lỡ bản lên sao' (bản cũ)", 1))

    # ---- ngoài 9 bước: nhặt cầu ----
    if orb_sweeps or orb_left:
        om = sorted(orb_sweeps)[len(orb_sweeps) // 2] if orb_sweeps else None
        add(Check(
            "Nhặt cầu nhanh", om is not None and om <= 6.0 and orb_left <= 2,
            (f"{len(orb_sweeps)} lượt nhặt hết cầu, trung vị {om:.1f} giây" if om is not None else "không lượt nào nhặt hết")
            + (f"; {orb_left} lượt dừng khi còn cầu" if orb_left else ""), 0,
        ))

    if hunt or three_done:
        best = ", ".join(f"{n} {k}/9" for n, k in sorted(hunt.items(), key=lambda x: -x[1]))
        add(Check("Lên 3 sao", bool(three_done),
                  (f"lên 3 sao: {', '.join(three_done)}" if three_done else "chưa lên 3 sao tướng nào")
                  + (f"; số bản gom được: {best}" if best else ""), 0))

    if key_units:
        # thấy chủ lực trong shop với từ 5 vàng (đủ mua mọi tướng tới 5 vàng) mà cả vòng không mua bản nào
        missed_key = sorted({(r, n) for (r, n), g in key_seen.items() if g >= 5 and (r, n) not in key_bought_round})
        add(Check("Mua chủ lực", not missed_key,
                  f"{len(missed_key)} vòng thấy chủ lực trong shop, đủ vàng mà không mua"
                  + (": " + ", ".join(f"{n} ({_rt(r)})" for r, n in missed_key[:5]) if missed_key else ""), 1))
        benched = sorted(carry_benched)
        add(Check("Chủ lực trên bàn", len(benched) <= 1,
                  f"{len(benched)} vòng chủ lực nằm hàng chờ mà không có trên bàn"
                  + (": " + ", ".join(f"{n} ({_rt(r)})" for r, n in benched[:5]) if benched else ""), 9))

    # ---- 2. Bán ----
    add(Check("Không bán tướng chưa rõ tên", sold_unknown <= 2, f"bán '?' {sold_unknown} lần trên {sold} lần bán", 2))

    # ---- 3. Kiểm tra máu ----
    if hp_reads:
        last_rnd, last_hp = hp_reads[-1]
        late = last_rnd is not None and cur is not None and (cur[0] - last_rnd[0]) * 7 + cur[1] - last_rnd[1] <= 3
        add(Check(
            "Đọc máu", len(hp_reads) >= 4 and late,
            f"{len(hp_reads)} lần, lần cuối {last_hp} máu ở vòng {_rt(last_rnd) if last_rnd else '?'}", 3,
        ))
    else:
        add(Check("Đọc máu", False, "cả trận không đọc được máu lần nào", 3))
    # Mỗi vòng đánh (trừ vòng đi chợ x-4) phải biết thắng hay thua; cho phép hụt khoảng 40% (vòng đầu, lúc bảng bị che).
    fights = [r for r in played if r[1] != 4]
    need_streak = max(3, -(-6 * (len(fights) - 1) // 10))
    add(Check("Biết chuỗi thắng/thua", streak_lines >= need_streak if played else None,
              f"ghi được {streak_lines} kết quả trên {len(fights)} vòng đánh (cần ít nhất {need_streak})", 3))

    # ---- 4. Nâng cấp lv (và tiêu vàng đúng lúc) ----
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
        add(Check("Lên cấp đúng mốc", not lv_fail, "; ".join(lv_fail) if lv_fail else ", ".join(lv_seen), 4))
    else:
        add(Check("Lên cấp đúng mốc", None, "trận chưa tới mốc nào", 4))
    if reached4:
        add(Check("Có roll tìm tướng", rolls >= 8, f"{rolls} lần roll, {xp_buys} lần mua XP", 4))
    else:
        add(Check("Có roll tìm tướng", None, f"{rolls} lần roll (trận chưa tới giai đoạn 4)", 4))
    add(Check(
        "Roll/XP không bị chặn nhầm", roll_blocked <= 2 and xp_blocked <= 2,
        f"roll bị chặn {roll_blocked} lần, XP bị chặn {xp_blocked} lần", 4,
    ))
    if last_gold is None:
        add(Check("Tiêu hết vàng trước khi bị loại", None, "không đọc được vàng", 4))
    else:
        add(Check("Tiêu hết vàng trước khi bị loại", last_gold <= 10, f"còn {last_gold} vàng ở lần đọc cuối", 4))

    # ---- 5. Hệ/tộc ----
    with_traits = [r for r in played if rounds[r].traits is not None]
    if with_traits:
        # từ giai đoạn 2 phải kích ít nhất 1 hệ, từ giai đoạn 3 ít nhất 2, từ giai đoạn 4 ít nhất 3
        need = {2: 1, 3: 2}
        weak = [r for r in with_traits if (rounds[r].traits or 0) < need.get(r[0], 3)]
        last = with_traits[-1]
        add(Check(
            "Kích hệ theo giai đoạn", len(weak) <= 0.2 * len(with_traits),
            f"{len(weak)}/{len(with_traits)} vòng kích thiếu hệ; vòng {_rt(last)} đang kích {rounds[last].traits} hệ"
            + (": thiếu ở " + ", ".join(_rt(r) for r in weak[:5]) if weak else ""), 5,
        ))
    else:
        add(Check("Kích hệ theo giai đoạn", None, "log chưa có dòng 'Hệ đang kích trên bàn' (bản cũ)", 5))

    # ---- 6. Ghép đồ phù hợp với đội hình ----
    if items_ok or items_fail:
        add(Check(
            "Ghép đồ", items_ok >= 3 and items_fail <= items_ok + 2,
            f"ghép được {items_ok} món của bài, kéo hỏng {items_fail} lần", 6,
        ))
    else:
        add(Check("Ghép đồ", False if reached4 else None, "không ghép được món nào", 6))

    # ---- 7. Ghép đồ tạm giữ máu ----
    if bench_items is not None:
        idle = [r for r in played if r[0] >= 3 and rounds[r].bench_items >= 3]
        add(Check(
            "Đồ không nằm phí trên bệ", bench_items <= 2 and len(idle) <= 3,
            f"còn {bench_items} món trên bệ ở lần đọc cuối; {len(idle)} vòng (từ giai đoạn 3) có từ 3 món nằm chờ; "
            f"ghép tạm {temp_items} lần", 7,
        ))
    else:
        add(Check("Đồ không nằm phí trên bệ", None, "log chưa có dòng 'Bệ đồ' (bản cũ)", 7))

    # ---- 8. Bán tướng khi không cần ----
    full = [r for r in pvp if rounds[r].bench_full]
    if pvp:
        add(Check(
            "Hàng chờ không bị đầy", len(full) <= 0.25 * len(pvp),
            f"hàng chờ đầy ở {len(full)}/{len(pvp)} vòng; bán {sold_filler} tướng lấp sau khi thay, "
            f"bán {sold_allin} tướng để all in", 8,
        ))
    else:
        add(Check("Hàng chờ không bị đầy", None, "không có dòng trạng thái lúc chuẩn bị", 8))

    # ---- 9. Xếp vị trí theo vai trò ----
    # Kéo tướng: một trận chỉ cần khoảng 15–25 lần đưa tướng lên bàn; nhiều hơn hẳn là kéo đi kéo lại
    add(Check(
        "Đưa tướng lên bàn không lặp", places <= 30 and place_fail <= 5,
        f"{places} lần đưa lên ({place_fail} lần không ăn), {repositions} lần xếp lại vị trí, {swaps} lần đổi tướng", 9,
    ))
    with_lines = [r for r in played if rounds[r].wrong_line is not None]
    if with_lines:
        bad = [r for r in with_lines if rounds[r].wrong_line]
        add(Check(
            "Tướng đứng đúng hàng", len(bad) <= 0.2 * len(with_lines),
            f"{len(bad)}/{len(with_lines)} vòng còn tướng đứng sai hàng (đỡ đòn ở sau hoặc đánh xa ở trước)", 9,
        ))
    else:
        add(Check("Tướng đứng đúng hàng", None, "log chưa có dòng 'Vị trí trên bàn' (bản cũ)", 9))

    # ---- Ngoài 9 bước ----
    if aug_picks:
        add(Check("Chọn lõi có căn cứ", aug_blind <= 1, f"{aug_picks} lõi, {aug_blind} lần chọn thẻ giữa vì không biết lõi nào"))
    else:
        add(Check("Chọn lõi có căn cứ", None, "không thấy dòng chọn lõi"))
    add(Check("Nhặt ngọc", None, f"{orb_taps} lần bấm nhặt, {looks} lần hạ shop nhìn quanh sân"))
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
