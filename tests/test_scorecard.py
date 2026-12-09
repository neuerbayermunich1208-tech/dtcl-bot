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
    roll = X + "Chạm roll (vàng 50, cấp 8, vòng 4-2) tại 100,600"
    lines += [roll] * 8
    lines += [E + "[3-2] Ghép Infinity Edge cho Jinx"] * 4
    lines += [E + "[3-2] Ghép tạm Bramble Vest cho Vi: chủ lực chưa lên bàn"]
    lines += [P + "Bệ đồ: 1 món (0 chưa rõ)"]
    lines += [E + "Chọn lõi Glass Cannon: lõi hợp bài"] * 3
    lines += [roll, E + "[4-2] Mua Jinx: tướng chủ lực của bài Test"] * 5   # roll rồi mua, 5 lần
    lines += [roll, E + "[4-2] Mua Zoe: tướng lấp cho đủ quân trên bàn"] * 2
    lines += [E + "[5-1] Hệ đang kích trên bàn (8 tướng: Classical 4, Jazz 2, Bodyguard 2)"]
    lines += [E + "[5-1] Vị trí trên bàn: hai hàng đầu: Nasus, Galio | hai hàng sau: Jhin | sai hàng 0"]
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
    assert card.steps_passed == 9, card.render()
    assert "đạt 9/9 bước" in card.render()
    c = by_name(card)
    assert c["Mua tướng của bài"].ok and "7 lần mua, 5 lần là tướng của bài" in c["Mua tướng của bài"].detail
    assert c["Kích hệ theo giai đoạn"].ok and c["Tướng đứng đúng hàng"].ok


def test_nine_steps_follow_user_list() -> None:
    """Bảng chấm xếp đúng 9 bước cơ bản người chơi nêu, theo đúng thứ tự."""
    from tftbot.tools.scorecard import STEPS

    assert list(STEPS.values()) == [
        "Mua", "Bán", "Kiểm tra máu", "Nâng cấp lv", "Hệ/tộc của mùa hiện tại", "Ghép đồ phù hợp với đội hình",
        "Ghép đồ tạm giữ máu", "Bán tướng khi không cần", "Xếp vị trí theo vai trò",
    ]
    card = score_game(bad_game())
    assert card.step_ok(1) is False and card.step_ok(3) is False and card.step_ok(5) is None
    assert card.steps_passed <= 2


def test_wrong_line_and_weak_traits_fail_their_steps() -> None:
    lines = good_game()
    lines += [E + "[5-1] Hệ đang kích trên bàn (8 tướng: chưa kích hệ nào)"]
    lines += [E + "[5-1] Vị trí trên bàn: hai hàng đầu: Jhin | hai hàng sau: Nasus | sai hàng 2 (Jhin, Nasus)"]
    card = score_game(lines)
    assert card.step_ok(5) is False and card.step_ok(9) is False


def test_step_with_ungraded_item_is_not_passed() -> None:
    """Bước còn mục nhỏ chưa chấm được (log bản cũ) thì để "?", không ghi ĐẠT."""
    old = [x for x in good_game() if "Vị trí trên bàn" not in x]
    card = score_game(old)
    assert by_name(card)["Tướng đứng đúng hàng"].ok is None
    assert card.step_ok(9) is None and card.steps_passed == 8


def test_rolling_without_buying_and_missed_upgrades_fail_buy_step() -> None:
    """Trận thử 14: roll 27 lần chỉ mua 1 tướng, hai lần bỏ qua bản thứ 3 của Kayn mà bước Mua vẫn ĐẠT."""
    lines = good_game()
    lines += [X + "Chạm roll (vàng 40, cấp 7, vòng 4-5) tại 100,600"] * 27
    lines += [E + "[4-5] Bỏ lỡ bản lên sao Kayn (đã có 2 bản): đủ vàng (40) nhưng bị luật giữ vàng chặn"] * 2
    lines += [E + "[4-5] Bỏ lỡ bản lên sao Zoe (đã có 2 bản): thiếu vàng (có 0, cần 1)"]
    c = by_name(score_game(lines))
    assert c["Roll có mua được tướng"].ok is False and "42 lần roll, 7 lần" in c["Roll có mua được tướng"].detail
    assert c["Không bỏ lỡ bản lên sao"].ok is False and "2 lần" in c["Không bỏ lỡ bản lên sao"].detail
    assert score_game(lines).step_ok(1) is False


def test_streak_needs_most_fight_rounds() -> None:
    """Trận thử 13–14: chỉ ghi được 2–3 kết quả trên khoảng 17 vòng thì chưa gọi là biết chuỗi."""
    lines = [x for x in good_game() if "Vòng trước" not in x] + [E + "[3-2] Vòng trước thua: chuỗi thua 1"] * 3
    c = by_name(score_game(lines))["Biết chuỗi thắng/thua"]
    assert c.ok is False and "3 kết quả trên 8 vòng đánh (cần ít nhất 5)" in c.detail


def test_roll_speed_reads_time_of_each_action() -> None:
    lines = [P + "Bộ não: bắt đầu trận mới", state("4-2", 50, 8, 8)]
    for i in range(8):
        stamp = f"\ufeff2026-12-08 21:33:{i * 3:02d}.500 [INFO] tftbot.core.executor: "
        lines.append(stamp + "Chạm roll (vàng 50, cấp 8, vòng 4-2) tại 100,600")
    c = by_name(score_game(lines))["Mua nhanh lúc roll"]
    assert c.ok is False and "trung vị 3.0 giây (7 lần đo)" in c.detail
    # log màn hình lưu lại (trận thử 13–14) chỉ có giờ tới giây
    lines = [P + "Bộ não: bắt đầu trận mới", state("3-6", 43, 6, 6)]
    lines += [f"21:32:{45 + 2 * i} [INFO] tftbot.core.executor: Chạm roll (vàng 43, cấp 6, vòng 3-6) tại 1211,503"
              for i in range(6)]
    c = by_name(score_game(lines))["Mua nhanh lúc roll"]
    assert c.ok is False and "trung vị 2.0 giây (5 lần đo)" in c.detail   # mục tiêu: không quá 1 giây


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
    assert "Bảng chấm 9 bước cơ bản" in capsys.readouterr().out


def test_board_count_uses_bot_book_when_bars_undercount() -> None:
    lines = [P + "Bộ não: bắt đầu trận mới"]
    for rnd in ("4-1", "4-2", "4-3", "4-5", "4-6"):
        lines.append(state(rnd, 30, 7, 5) + " | sổ bàn 7")  # thanh máu đếm 5, sổ ghi 7
    assert by_name(score_game(lines))["Bàn đủ quân theo cấp"].ok is True


def test_orb_pickup_speed_is_reported_outside_the_nine_steps() -> None:
    lines = good_game()
    assert "Nhặt cầu nhanh" not in by_name(score_game(lines))      # trận không có cầu: không chấm
    lines += [E + "[2-1] Nhặt hết cầu sau 3.2 giây (3 quả)", E + "[3-7] Nhặt hết cầu sau 4.0 giây (2 quả)"]
    c = by_name(score_game(lines))["Nhặt cầu nhanh"]
    assert c.ok is True and c.step == 0 and "trung vị 4.0 giây" in c.detail
    lines += [E + "[4-7] Dừng nhặt cầu sau 8.1 giây, đã nhặt 1 quả, còn 2 quả"] * 3
    assert by_name(score_game(lines))["Nhặt cầu nhanh"].ok is False
    assert score_game(lines).steps_passed == score_game(good_game()).steps_passed


def test_three_star_hunt_reported() -> None:
    lines = good_game() + [
        E + "[3-2] Mua Ziggs: tướng chủ lực của bài Hyperpop Ziggs, đã có 6 bản | săn 3 sao Ziggs: có 7/9 bản",
    ]
    c = by_name(score_game(lines))["Lên 3 sao"]
    assert c.ok is False and "Ziggs 7/9" in c.detail and c.step == 0
    lines.append(E + "[3-5] Lên 3 sao Ziggs (đủ 9 bản)")
    assert by_name(score_game(lines))["Lên 3 sao"].ok is True


def test_missed_carry_and_carry_left_on_bench_fail() -> None:
    """Trận thử 17: Jhin trong shop 14 giây với 40 vàng không mua; Mel mua rồi nằm hàng chờ tới hết trận."""
    def shop_state(rnd: str, gold: int, shop: str) -> str:
        return state(rnd, gold, 8, 8).replace("shop: đóng", f"shop: {shop}")

    lines = good_game()
    c = by_name(score_game(lines))
    assert "Mua chủ lực" not in c                       # log cũ chưa có dòng chủ lực: không chấm
    lines = [lines[0], P + "Chủ lực của bài Classical Jhin: Jhin, Thresh, Mel", *lines[1:]]
    lines += [shop_state("4-6", 40, "Jhin, Leona, Kai'Sa, Yone, Amumu")] * 3
    lines += [shop_state("4-7", 45, "Mel, -, -, -, -"), E + "[4-7] Mua Mel: tướng chủ lực của bài Classical Jhin"]
    lines += [P + "Quân: bàn Galio, Thresh | chờ Mel", state("5-2", 4, 8, 8), P + "Quân: bàn Galio, Thresh | chờ Mel, Zoe"]
    c = by_name(score_game(lines))
    assert c["Mua chủ lực"].ok is False and "Jhin (4-6)" in c["Mua chủ lực"].detail
    assert c["Chủ lực trên bàn"].ok is False and "Mel" in c["Chủ lực trên bàn"].detail
