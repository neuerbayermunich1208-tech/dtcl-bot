# Đội hình meta (M5)

Mỗi file `.yaml` là một đội hình. Bot đọc tất cả file trong thư mục này, mỗi trận tự chọn đội hình
hợp nhất với tướng đang có và tướng ra trong shop, rồi đổi nếu đội khác hợp hơn hẳn.

Các khóa:
- `name`: tên hiển thị. `tier`: S/A/B/C (ưu tiên khi điểm bằng nhau). `profile`: kiểu roll
  (fast8, fast9, reroll_5, reroll_6, reroll_7, xem `game.economy.profiles` trong `config/bot.yaml`).
- `units`: đội hình cuối. Mỗi tướng: `role` (carry = chủ lực nhận đồ, tank, support), `pos` [hàng, cột]
  (hàng 1 gần địch, cột 1..7 từ trái), `items` (đồ hoàn chỉnh, đúng tên trong `data/items.yaml`),
  `core: true` cho tướng chính phải có.
- `early`: tướng giữ đầu trận (giai đoạn 2–3).
- `components`: mảnh đồ ưu tiên ở vòng đi chợ (khóa trong `data/items.yaml`).
- `augments`: lõi nên chọn, theo thứ tự ưu tiên (đúng tên tiếng Anh trong game).
- `requires`: điều kiện mới chơi được, vd. `{Ziggs: 2}` = phải có ít nhất 2 bản Ziggs.

Nguồn: báo cáo meta 12/2026 (patch 19.1b). Vị trí là suy luận, chỉnh lại khi có hướng dẫn chính xác.
Đổi patch: sửa các file này, không cần sửa code.
