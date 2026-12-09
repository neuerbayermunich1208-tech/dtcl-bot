# Đội hình meta (M5)

Mỗi file `.yaml` là một đội hình. Bot đọc tất cả file trong thư mục này, mỗi trận tự chọn đội hình
hợp nhất với tướng đang có và tướng ra trong shop, rồi đổi nếu đội khác hợp hơn hẳn.

Các khóa:
- `name`: tên hiển thị. `tier`: S/A/B/C (ưu tiên khi điểm bằng nhau). `profile`: kiểu roll
  (fast8, fast9, reroll_5, reroll_6, reroll_7, xem `game.economy.profiles` trong `config/bot.yaml`).
- `units`: đội hình cuối. Mỗi tướng: `role` (carry = chủ lực nhận đồ, tank, support), `pos` [hàng, cột]
  (hàng 1 gần địch, cột 1..7 từ trái), `items` (đồ hoàn chỉnh, đúng tên trong `data/items.yaml`),
  `core: true` cho tướng chính phải có.
- `source`, `updated`: nguồn meta và ngày cập nhật gần nhất (hiện trong `python -m tftbot comps`).
- `plan` (không bắt buộc): lịch vận hành riêng của bài theo trang meta, thay cho hồ sơ `profile`. Cùng các khóa
  với một hồ sơ trong `game.economy.profiles`: `level_plan` (vòng: cấp), `roll_down` (vòng bắt đầu roll: vàng giữ
  lại), `roll_force_after`, `late_roll_level`, `slow_roll` ({start, end, keep}). Bot chỉ roll ở các mốc này và khi
  máu thấp. Ví dụ: `plan: {level_plan: {"2-1": 4, "2-5": 5, "3-2": 6, "4-1": 7, "4-2": 8}, roll_down: {"4-2": 20}}`.
- `early`: tướng giữ đầu trận (giai đoạn 2–3).
- `components`: mảnh đồ ưu tiên ở vòng đi chợ (khóa trong `data/items.yaml`).
- `augments`: lõi nên chọn, theo thứ tự ưu tiên (đúng tên tiếng Anh trong game).
- `requires`: điều kiện mới chơi được, vd. `{Ziggs: 2}` = phải có ít nhất 2 bản Ziggs.

Nguồn (từ 09/12/2026): metatft.com/comps, 22 bài hạng S/A/B (Ranked 19.1b, Bạch Kim+, 3 ngày gần nhất). Hạng S/A/B
theo MetaTFT (xếp theo hạng trung bình). `boards` 4–7 là bảng Early của MetaTFT; `units`, `pos` và `items` là đội hình
cuối, bảng Positioning và Full Builds. Ấn (Emblem) không có trong `data/items.yaml` nên chỉ ghi ở chú thích.
`early` để trống: bot chỉ mua tướng của đội hình cấp hiện tại/cấp kế và đội hình cuối.
Xếp vị trí: cấp 8 trở lên đứng đúng ô MetaTFT; đầu/giữa trận tướng có ô cuối hợp vai thì đứng ô đó, không hợp vai
(vd. Nasus hàng 3 trong Classical Thresh) thì xếp theo vai (đỡ đòn trước, đánh xa sau).
Đổi patch: sửa các file này, không cần sửa code.

Người chơi chọn bài: `python -m tftbot comps` để xem danh sách, rồi `python -m tftbot run --comp <khóa>` hoặc
ghi `comp: <khóa>` trong mục `game` của `config/bot.yaml`. Khi đã chọn, bot theo đúng bài đó cả trận, không tự đổi.
