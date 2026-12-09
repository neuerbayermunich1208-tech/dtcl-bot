# Cách chơi của người chơi giỏi, đúc kết cho bot (patch 19.1b, 12/2026)

Tài liệu này gom nguyên tắc từ các trang hướng dẫn và thống kê lớn, rồi ghi bot đã làm theo tới đâu.
Không xem được hình video: các ý về streamer lấy từ bài viết, tóm tắt và thảo luận cộng đồng.
Chi tiết từng đội hình (tướng, đồ, lõi, mốc mở khóa): `/mnt/project-files/meta/tft_meta_2026-12.md`
và `data/comps/*.yaml`.

## 1. Meta hiện tại

| Đội hình | seemeta (07/12) | Lối chơi | Trong bot |
|---|---|---|---|
| Classical Jhin | S+ (4.01, top 4 58%) | Fast 8 | `classical_jhin` (S) |
| Choreographer Ahri & Alune | S+ (4.04, top 4 60%) | Standard / Fast 8 | `ahri_alune` (S) |
| Trickshot Vayne | S (4.18) | Fast 8 | `vayne_graves` (A) |
| Beach Pop Taliyah | S (4.19) | Fast 8 | chưa có |
| Bodyguard Jax & Renata | S (4.19) | Slow roll | `jax_renata` (B → **A**) |
| Hyperpop Ziggs | A | Reroll 1 vàng | `ziggs_reroll` (A) |
| Swiftstriker Kayle | A | Fast 8 | `kayle` (A) |

Nguồn: seemeta.com/en/tft/set-19/best-comps, seemeta.com/en/tft/set-19/tier-list, op.gg/tft/meta-trends/comps.

## 2. Kinh tế và lên cấp

| Nguyên tắc | Nguồn | Bot |
|---|---|---|
| Lãi 1 vàng mỗi 10 vàng, tối đa 5 ở 50 vàng; giữ mốc lãi | tapin.gg, mobalytics | có (`keep_gold`) |
| Lịch chuẩn: 4@2-1 (nếu mạnh), 5@2-5/2-7, 6@3-2, 7@4-1, 8@4-2, 9@5-2 khi ổn định | mobalytics standard leveling, tacter | có (hồ sơ `fast8`) |
| Bài 4 vàng: roll ở 4-2, **4-1 nếu đang gặp khó** | r/CompetitiveTFT | **mới**: máu ≤ 50 thì cửa sổ roll mở sớm một vòng |
| Lên 9 cần ~70 vàng | r/CompetitiveTFT | một phần (lên 9 theo mốc, vàng dư) |
| Reroll 1 vàng: ở cấp thấp, roll trước khi lên cấp; gần 3 sao thì roll sâu | tapin.gg | có (`reroll_hunt_keep`, sau trận thử 7) |
| Máu thấp thì roll để chặn thua đậm; ~15 máu với đội yếu thì all-in | tapin.gg, mobalytics (bad start) | có (≤50 giữ 30, ≤30 giữ 10); **mới**: ≤15 roll hết |
| Có 20–30 vàng mà thiếu tướng chính thì đánh giá lại, đừng roll vội | mobalytics (bad start) | chưa |
| Chuỗi thắng: lên cấp sớm để giữ chuỗi (cấp 6 ở 3-1); chuỗi thua: giữ vàng | mobalytics leveling guide | **mới**: bot suy thắng/thua từ máu đầu mỗi vòng; chuỗi thắng ≥ 3 ở giai đoạn 2–3 thì lên sớm một cấp (tối đa 6, trừ bài reroll 1 vàng); chuỗi thua thì giữ lịch cũ |
| Máu tụt bất thường (đọc nhầm số) không được làm bot roll hoảng | trận thử 9 (đọc 32 thành 6) | **mới**: tụt hơn 25 máu một lúc phải đọc ra giống nhau 3 lần mới tin |

## 3. Đồ

| Nguyên tắc | Nguồn | Bot |
|---|---|---|
| Ghép đồ chưa tối ưu để giữ nhịp, không ôm quá 3 mảnh | r/CompetitiveTFT | có (`items_hold_max: 2`) |
| Đủ 3 món cho một chủ lực rồi mới sang người thứ hai, tank cũng vậy | r/CompetitiveTFT | có (`item_plan`: chủ lực → tank) |
| Mua, roll, lên cấp xong rồi mới ghép đồ | tacter | có (thứ tự trong `brain`) |
| Giữ tướng giữ đồ ổn định, chỉ đổi khi tướng mới rõ ràng mạnh hơn | tacter | có (tháo đồ khi chủ lực lên sân) |
| Đồ định hướng đội hình nhiều hơn shop | r/CompetitiveTFT | chưa (chọn bài chưa xét đồ trên bệ) |

## 4. Vị trí

| Nguyên tắc | Nguồn | Bot |
|---|---|---|
| Tank hàng đầu, chụm lại, không hở | metabot.gg | có (tướng ngoài bài và tank ra hàng đầu) |
| Chủ lực ở góc sau, không đứng giữa hàng sau | metabot.gg | có theo `pos`; **mới**: chủ lực không ghi `pos` ra góc sau |
| Gặp sát thủ: chủ lực lùi một ô khỏi góc, tank đứng góc làm mồi | metabot.gg | chưa (cần soi sân, M7) |
| Gặp AoE: tản ra một ô | metabot.gg | chưa (M7) |

## 5. Lõi

| Nguyên tắc | Nguồn | Bot |
|---|---|---|
| Ưu tiên lõi hợp bài; lõi theo hệ cho hướng đi | r/CompetitiveTFT | có |
| Đừng lấy toàn lõi kinh tế; cân bằng kinh tế và chiến đấu | tacter | **mới**: tối đa 2 lõi cho vàng mỗi trận |
| Quay thẻ không hợp | người dùng | có |

## 6. Thứ tự một vòng của người giỏi (bot đang làm theo)

1. Nhặt cầu, vì linh thú tự chạy trong lúc làm việc khác.
2. Bán tướng thừa nếu hàng chờ đầy.
3. Mua tướng của bài, rồi mua cặp để lên sao.
4. Đặt tướng lên ô trống, xếp tướng của bài về đúng ô, đổi tướng 2 sao lên sân.
5. Tháo đồ tạm khi chủ lực lên sân, rồi ghép đồ.
6. Mua XP hoặc roll theo kinh tế.

## 7. Flowchart mùa 19 (Wasianiverson, tóm tắt tiếng Việt của Cá Nóc TFT, patch 19.1)

Nguồn: video "FLOWCHART LEO RANK MÙA 19" (youtube.com/watch?v=CPQrwzmMTzc), đọc qua phụ đề, không tải video.

| Nguyên tắc | Bot |
|---|---|
| Mở đầu Ziggs 2 sao + Kobuko → về Ahri Alune (bài mạnh nhất) | **mới**: Ziggs, Kobuko là tướng giữ đầu trận của Ahri Alune |
| Đang thua chuỗi thì chốt một bài, không đổi qua lại | **mới**: từ giai đoạn 3, thua liền 3 trận thì khóa bài đang theo |
| Qiyana reroll mạnh nhưng bị đánh giá thấp; mở đầu Qiyana + Gnar | **mới**: hạng A, Gnar giữ đầu trận |
| Gnar/Yunara + Cuồng Đao → Vayne/Jinx; 2 Đồ Tể → Graves | chưa (bot chưa đọc được đồ hoàn chỉnh trên bệ) |
| Fast 9 Zeri Vlad (cần kích Smeech) | chưa có file bài |
| Tránh Bitpop, Rock + Virus, Sona cấp 10, Yasuo/Yone, K/DA | bot không có các bài này |

## 8. Vị trí (dpei, "TFT Positioning Explained", youtube.com/watch?v=TXhQgEB6NS4, đọc phụ đề)

| Nguyên tắc | Bot |
|---|---|
| Tank chính chết trước, chủ lực chết sau cùng | có (tank hàng 1, chủ lực góc sau) |
| Không xem được đối thủ: tank chính cùng phía chủ lực; tank thứ hai ở mép bên kia | **mới**: sửa `pos` của 7 bài, có test kiểm tra |
| Chủ lực cận chiến đứng mép để vòng ra sau địch | **mới**: Qiyana ở hàng 1 cột 7 |
| Đầu trận đứng dồn, giữa/cuối trận giãn ra tránh chiêu diện rộng | một phần (vị trí của bài đã giãn); chưa đổi theo giai đoạn |

## 9. Lên cấp và kinh tế (BunnyMuffins, "How to Level + Econ in Set 19", youtube.com/watch?v=b58kc-L5RJI, đọc phụ đề)

| Nguyên tắc | Bot |
|---|---|
| Từ cấp 6, chỉ lên cấp nếu lên xong còn ≥ 30 vàng | **mới**: `level_keep_gold: 30` (tính theo xp đọc được) |
| Không đủ vàng lên cấp trong vòng thì đừng bấm XP lẻ | **mới** (trận thử 10: còn 2 vàng vẫn cấp 7) |
| Thua chuỗi: cấp 4 ở 2-3, 5 ở 2-7 (giữ vàng) | **mới**: thua ≥ 2 ở giai đoạn 2 thì mốc chậm một cấp |
| Thắng chuỗi: cấp 6 ở 3-1 | có (từ af9857e) |
| Không roll dưới 10 vàng trừ khi còn 1–2 "mạng" (~15 máu/mạng) | có (≤30 máu giữ 10, ≤15 roll hết) |
| Reroll 1 vàng: thiếu 1 bản 3 sao thì roll tới khi ra | một phần (`reroll_hunt_keep`) |
| Lõi: thắng chuỗi ưu tiên đồ, thua chuỗi ưu tiên kinh tế | chưa |

## Nguồn

- https://seemeta.com/en/tft/set-19/best-comps , https://seemeta.com/en/tft/set-19/tier-list
- https://mobalytics.gg/tft/guides/standard-leveling-strategy
- https://mobalytics.gg/blog/tft/tft-itemization-guide-how-to-build-the-best-items/
- https://mobalytics.gg/?p=12371 (chơi từ khởi đầu tệ)
- https://mobalytics.gg/blog/tft/leveling-guide/ (lên cấp theo chuỗi)
- https://cellphones.com.vn/sforum/top-5-doi-hinh-dtcl-mua-19-pbe (đội hình mùa 19, tiếng Việt)
- https://tapin.gg/blogs/tft-leveling-guide-2026
- https://metabot.gg/en/TFT/guides/tft-positioning-guide-frontline-backline
- https://www.tacter.com/tft/guides/common-tft-mistakes-9f772d9b
- https://libreddit.winscloud.net/r/CompetitiveTFT/comments/1nhh595/i_want_to_get_better_at_tft_help_guide_by
