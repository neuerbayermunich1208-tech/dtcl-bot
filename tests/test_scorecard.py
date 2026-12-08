"""Bảng chấm bước cơ bản đọc từ log."""

from __future__ import annotations

from tftbot.tools.scorecard import score_file, score_game, split_games

P = "2026-12-08 19:00:00,000 [INFO] tftbot.core.brain: "
E = "2026-12-08 19:00:00,000 [INFO] tftbot.explain: "
X = "2026-12-08 19:00:00,000 [INFO] tftbot.core.executor: "


def state(rnd: str, gold: object, level: object, board: int, enemies: int = 0, bench: int = 3) -> str:
    return (f"{P}Trạng thái: vòng {rnd} | vàng {gold} | cấp {level} | xp (0, 10) | máu None | "
            f"bàn {board} | địch {enemies} | chờ {bench}/9 | shop: đóng")


def bad_game() -> list[str]:
    """Giống trận thử 11: bàn thiếu quân, roll bị chặn, chết còn 50 vàng."""
    lines = [P + "Bộ não: bắt đầu trận mới"]
    for rnd, gold, lv, board in [("2-1", 5, 3, 3), ("2-5", 20, 4, 4), ("3-2", 30, 5, 5), ("3-5", 26, 6, 5),
                                 ("4-1", 63, 6, 5), ("4-2", 60, 6, 5), ("4-5", 59, 7, 5), ("5-1", 50, 7, 5)]:
        lines.append(state(rnd, gold, lv, board))
    lines += [X + "Chạm roll (vàng 59, cấp 7, vòng 4-5) tại 100,600"] * 3
    lines += [P + "Bấm roll mà vàng không giảm: tạm ngừng tới vòng sau"] * 3
    lines += [X + "Kéo bán ? (ô chờ 3) 300,650 -> 1220,640"] * 4
    lines += [E + "Chọn lõi không có lõi nào trong danh sách (A, B, C): chọn thẻ giữa"] * 2
    return lines


def good_game() -> list[str]:
    lines = [P + "Bộ não: bắt đầu trận mới"]
    hp = 100
    for rnd, gold, lv, board in [("2-1", 5, 4, 4), ("2-5", 20, 5, 5), ("3-2", 30, 6, 6), ("3-5", 40, 6, 6),
                                 ("4-1", 50, 7, 7), ("4-2", 50, 8, 8), ("4-5", 20, 8, 8), ("5-1", 4, 8, 8)]:
        lines.append(state(rnd, gold, lv, 0))        # chuyển cảnh: bàn đọc ra 0
        lines.append(state(rnd, gold, lv, board))
        lines.append(state(rnd, gold, lv, board, enemies=5))
        hp -= 8
        lines.append(f"{P}Máu: {hp}")
        lines.append(f"{E}[{rnd}] Vòng trước thua: chuỗi thua 1")
    lines += [X + "Chạm roll (vàng 50, cấp 8, vòng 4-2) tại 100,600"] * 15
    lines += [E + "[3-2] Ghép Infinity Edge cho Jinx"] * 4
    lines += [E + "[3-2] Ghép tạm Bramble Vest cho Vi: chủ lực chưa lên bàn"]
    lines += [P + "Bệ đồ: 1 món (0 chưa rõ)"]
    lines += [E + "Chọn lõi Glass Cannon: lõi hợp bài"] * 3
    return lines


def by_name(card) -> dict:  # type: ignore[no-untyped-def]
    return {c.name: c for c in card.checks}


def test_bad_game_fails_basic_checks() -> None:
    card = score_game(bad_game())
    c = by_name(card)
    assert card.last_round == (5, 1)
    assert c["Đọc máu"].ok is False
    assert c["Bàn đủ quân theo cấp"].ok is False and "4-1 bàn 5/cấp 6" in c["Bàn đủ quân theo cấp"].detail
    assert c["Lên cấp đúng mốc"].ok is False and "4-2 cấp 6 (cần 7)" in c["Lên cấp đúng mốc"].detail
    assert c["Có roll tìm tướng"].ok is False
    assert c["Roll/XP không bị chặn nhầm"].ok is False
    assert c["Tiêu hết vàng trước khi bị loại"].ok is False and "50" in c["Tiêu hết vàng trước khi bị loại"].detail
    assert c["Không bán tướng chưa rõ tên"].ok is False
    assert c["Ghép đồ"].ok is False
    assert c["Đồ không nằm phí trên bệ"].ok is None
    assert c["Chọn lõi có căn cứ"].ok is False
    assert "CHƯA" in card.render()


def test_good_game_passes_all() -> None:
    card = score_game(good_game())
    assert not card.failed, card.render()
    assert card.passed == len(card.checks)


def test_split_games_and_score_file(tmp_path) -> None:  # type: ignore[no-untyped-def]
    lines = [P + "khởi động"] + bad_game() + good_game()
    assert len(split_games(lines)) == 2
    f = tmp_path / "2026-12-08.log"
    f.write_text("\n".join(lines), encoding="utf-8")
    assert score_file(f, 1).failed  # type: ignore[union-attr]
    assert not score_file(f, -1).failed  # type: ignore[union-attr]
    assert score_file(f, 5) is None


def test_cli_scorecard(tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    from tftbot.__main__ import main

    f = tmp_path / "x.log"
    f.write_text("\n".join(good_game()), encoding="utf-8")
    assert main(["scorecard", "--log", str(f)]) == 0
    assert "Bảng chấm bước cơ bản" in capsys.readouterr().out


def test_board_count_uses_bot_book_when_bars_undercount() -> None:
    lines = [P + "Bộ não: bắt đầu trận mới"]
    for rnd in ("4-1", "4-2", "4-3", "4-5", "4-6"):
        lines.append(state(rnd, 30, 7, 5) + " | sổ bàn 7")  # thanh máu đếm 5, sổ ghi 7
    assert by_name(score_game(lines))["Bàn đủ quân theo cấp"].ok is True
