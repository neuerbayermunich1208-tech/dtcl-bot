# Ghi chú cho M5: bệ đồ, dấu sao (đo trên máy thật, MuMu 1280x720)

## Bệ đồ bên trái (item bench)

2 cột × 5 hàng = 10 ô. Đồ xếp từ trên xuống ở cột trái trước, đầy 5 ô mới sang cột phải.
Mỗi ô là khung vàng khoảng 64×64 px; tâm các ô (tỉ lệ 0–1 theo 1280×720):

| Hàng | Cột trái (x=0.039) | Cột phải (x=0.096) |
|---|---|---|
| 1 | (0.039, 0.176) | (0.096, 0.176) |
| 2 | (0.039, 0.271) | (0.096, 0.271) |
| 3 | (0.039, 0.365) | (0.096, 0.365) |
| 4 | (0.039, 0.461) | (0.096, 0.461) |
| 5 | (0.039, 0.557) | (0.096, 0.557) |

Pixel: cột x = 50, 123; hàng y = 127, 195, 263, 332, 401 (cách nhau ~68.5 px).
Bệ đồ không bị shop che (shop bắt đầu từ x ≈ 295).

Ngoài đồ thành phần, bệ còn có đồ hoàn chỉnh, ấn (emblem), đe (anvil) và "Champion Duplicator"
có số ở góc trên trái. Ô trống là nền bàn cờ, độ lệch chuẩn màu thấp (< 25 trên vùng 48×48).

## Ảnh mẫu đồ thành phần (`assets/templates/items/`)

Vùng 48×48 px quanh tâm ô (tâm ± 24 px), cắt ở 1280×720, đã có:
recurve_bow, negatron_cloak, sparring_gloves, chain_vest, tear, giants_belt.
Còn thiếu (chưa rơi trong các trận thử): bf_sword, rod, spatula, frying_pan.

## Dấu sao trên thanh máu tướng (`assets/templates/stars/`)

Bên trái mỗi thanh máu có một thẻ hình "<|":
- 1 sao: màu đồng/cam (`star1.png`).
- 2 sao: màu bạc/xanh nhạt, thẻ cao hơn có thêm vạch trên và dưới (`star2.png`).
- 3 sao: (dự đoán màu vàng) chưa gặp trong trận thử.

Ảnh mẫu là vùng 16×13 px: từ mép trái thanh máu lùi 4 px tới tiến 12 px, cao ±6 px quanh tâm thanh.
Màu là chỗ khác nhau rõ nhất giữa 1 và 2 sao (đồng ngả cam, bạc ngả xanh nhạt).
Thanh máu ở hàng chờ cách mép dưới ~130 px (y ≈ 570–595); thanh máu ẩn khi đang giao tranh.
