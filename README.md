# dtcl-bot

Bot tự chơi Đấu Trường Chân Lý (TFT Mobile bản VNG) trên MuMu Player 12 hoặc LDPlayer 9, điều khiển qua ADB.
Đội hình, chiến thuật và độ phân giải đổi bằng file cấu hình, không phải sửa code.

> **Lưu ý:** dùng bot có thể vi phạm điều khoản sử dụng của game và có rủi ro khóa tài khoản.
> Nên thử trên tài khoản phụ.

Thiết kế tổng thể: xem tài liệu đề xuất kiến trúc (Bước 1) trong dự án.

## Tiến độ

| Mốc | Nội dung | Trạng thái |
| --- | --- | --- |
| M1 | Kết nối ADB, chụp màn hình, tool calibrate | xong |
| M2 | Nhận diện trạng thái, tự vào trận, chấp nhận, chơi lại | xong |
| M3 | OCR vàng/cấp/shop, mua bán tướng, đưa tướng lên bàn, nhặt đồ rơi, đi chợ | xong |
| M4 | Kinh tế, lên cấp, roll, ghép sao | xong |
| M5 | Đồ, vị trí, lõi, chọn đội hình linh hoạt | code xong, đang chạy thử ở Normal |
| M6 | Đa instance, GUI | chưa |

## Cài đặt (Windows)

1. Cài [Python 3.11+](https://www.python.org/downloads/) (nhớ tick "Add python.exe to PATH").
2. Trình giả lập (chọn một):
   - **MuMu Player 12**: không cần bật gì thêm, ADB có sẵn. Độ phân giải 1600x900 hoặc 1280x720 đều được.
   - **LDPlayer 9**: **Cài đặt > Khác > Gỡ lỗi ADB** chọn **Mở kết nối cục bộ**;
     **Cài đặt > Nâng cao > Độ phân giải**: 1280x720 (1600x900 và 1920x1080 cũng chạy được).
3. Tải code và cài thư viện:

   ```powershell
   git clone https://github.com/neuerbayermunich1208-tech/dtcl-bot
   cd dtcl-bot
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

4. Mở `config/bot.yaml`:
   - MuMu: `emulator: mumu` và `mumu_dir` là thư mục cài MuMu (mặc định `D:/Program Files/Netease/MuMuPlayer`).
   - LDPlayer: `emulator: ldplayer` và `ldplayer_dir` là thư mục có `ldconsole.exe` và `adb.exe`.

## Chạy thử M1

Bật trình giả lập và khởi động máy Android trước, rồi trong thư mục dự án:

```powershell
# 1. Liệt kê máy: phải thấy máy của bạn ở trạng thái "đang chạy"
python -m tftbot instances

# 2. Chụp màn hình ra file
python -m tftbot screenshot --instance 0 --out screenshots/lobby.png

# 3. Đo tốc độ chụp (mục tiêu: dưới 300 ms/ảnh)
python -m tftbot bench --instance 0

# 4. Chạm thử giữa màn hình (theo tỉ lệ) và kéo thả thử (theo pixel)
python -m tftbot tap --instance 0 --ratio 0.5 0.5
python -m tftbot drag --instance 0 300 500 700 400 --ms 500
```

Nếu `instances` báo không tìm thấy chương trình: kiểm tra lại `mumu_dir` hoặc `ldplayer_dir`
(MuMu: tìm `MuMuManager.exe` trong thư mục cài; nếu nằm chỗ khác, có thể đặt `adb_path` riêng).
Nếu báo không kết nối được ADB: MuMu thì chờ máy Android khởi động xong; LDPlayer thì bật "Gỡ lỗi ADB" và khởi động lại.
Nếu chụp raw lỗi, bot tự chuyển sang PNG; có thể đặt hẳn `capture.method: png` trong `bot.yaml`.

## Tool calibrate

Dùng để vẽ vùng (ROI), lấy điểm bấm và cắt ảnh mẫu (template). Mọi tọa độ được lưu theo tỉ lệ %
vào `config/layouts/layout_1280x720.yaml`; template lưu ở `assets/templates/` với kích thước 1280x720.

```powershell
python -m tftbot calibrate --instance 0          # chụp trực tiếp từ trình giả lập
python -m tftbot calibrate --image screenshots/lobby.png
```

| Phím | Việc |
| --- | --- |
| `r` | kéo chuột vẽ vùng, Enter để xác nhận, rồi gõ tên khóa ở cửa sổ dòng lệnh (vd. `ocr_regions.gold`) |
| `p` | bấm vào một điểm, rồi gõ tên khóa (vd. `buttons.accept`) |
| `t` | vẽ vùng để cắt template, gõ tên file (vd. `buttons/accept`), rồi khóa layout để gắn (vd. `screens.accept`) |
| `n` | chụp ảnh mới từ LDPlayer |
| `o` | lưu ảnh đang xem vào `screenshots/` |
| `u` | hủy thay đổi gần nhất chưa lưu |
| `s` | lưu vào file layout (giữ nguyên comment) |
| `q` / `Esc` | thoát |

Góc trên trái cửa sổ hiện tọa độ chuột theo pixel và theo tỉ lệ. Vùng đã khai báo vẽ màu xanh, điểm màu đỏ.
Khi gắn template với `t`, vùng tìm kiếm được nới rộng thêm 50% mỗi phía để chịu lệch vài pixel.

## M2: tự vào trận, chấp nhận, chơi lại

### 1. Ghi ảnh màn hình trong lúc bạn chơi tay

```powershell
python -m tftbot record --instance 0 --interval 2 --minutes 45
```

Lệnh này chỉ chụp, không bấm gì. Ảnh giống ảnh trước bị bỏ qua. Ảnh lưu ở `recordings/<ngày_giờ>/`.
Chơi một trận thường từ sảnh đến khi hết trận, rồi bấm Ctrl+C.

### 2. Cắt ảnh mẫu và khai báo nút

Mở từng ảnh bằng `python -m tftbot calibrate --image <ảnh>`:
- phím `t` để cắt dấu hiệu nhận ra màn hình, gắn vào `screens.<tên>` (vd. `screens.accept`);
- phím `p` để lấy điểm bấm, đặt tên `buttons.<tên>` (vd. `buttons.accept`).

Tên màn hình và nút hợp lệ được liệt kê ở đầu `config/layouts/layout_1280x720.yaml`.

### 3. Kiểm tra nhận diện

```powershell
python -m tftbot detect --image recordings\20261208_1130\*.png   # từng ảnh nhận ra màn hình nào
python -m tftbot detect --instance 0                              # màn hình hiện tại
```

### 4. Chạy

```powershell
python -m tftbot run --instance 0 --dry-run    # chỉ nhận diện và ghi log, không bấm
python -m tftbot run --instance 0 --games 1    # chơi thật 1 trận
```

- **F8**: tạm dừng / chạy tiếp. **F9**: dừng hẳn. (Cần thư viện `keyboard`; nếu phím không ăn,
  chạy cửa sổ dòng lệnh bằng quyền Administrator, hoặc dùng Ctrl+C.)
- Ở M2, trong trận bot chỉ đứng chờ và chọn lõi ở giữa; mua bán tướng có từ M3.
- Bot tự bấm lại khi màn hình không đổi, tự đóng popup/bấm Back khi kẹt, và dừng kèm ảnh lỗi
  trong `logs/instance0/` nếu vẫn kẹt.
- Giới hạn số trận, thời gian chạy, nghỉ giữa trận, độ trễ và độ lệch chạm: xem `config/bot.yaml`.

## M3: chơi cơ bản trong trận

Cài thêm thư viện OCR (lần chạy đầu tự tải mô hình khoảng 15 MB):

```powershell
pip install -r requirements.txt --retries 10
```

Xem bot đọc được gì và định làm gì, không bấm:

```powershell
python -m tftbot read                                    # chụp từ máy giả lập
python -m tftbot read --image "tests/fixtures/screens/planning_*.png"
```

Mỗi nhịp bot làm tối đa một thao tác, theo thứ tự: mở shop nếu đang đóng, bán bớt khi hàng chờ đầy,
mua tướng, kéo tướng từ hàng chờ lên bàn cờ khi bàn còn chỗ theo cấp, rồi đi nhặt quả cầu đồ rơi.
Khi đang giao tranh (thấy thanh máu đỏ trên bàn) bot chỉ mua và nhặt đồ. Ở vòng đi chợ, bot chạy
tới tướng mang đồ thành phần ưu tiên nhất (`data/items.yaml`), chưa có ảnh mẫu đồ thì chọn tướng
gần giữa nhất. Chỉnh trong mục `game:` của `config/bot.yaml`; `game.enabled: false` để chỉ điều hướng.

Dữ liệu mùa nằm trong `data/champions.yaml` (tên + giá tướng) và `data/items.yaml` (đồ thành phần).
Đổi mùa chỉ cần sửa hai file này.

Cần chụp thêm để hoàn thiện:
- Danh sách người chơi bên phải **không che** để đo vùng máu (`ocr_regions.hp`).
- Biểu tượng 10 đồ thành phần ở vòng đi chợ, cắt bằng calibrate (phím `t`) vào `assets/templates/items/`.
- Kiểm tra lại tọa độ ô bàn cờ (`board.hexes`) và ô bán (`sell_drop`) bằng `python -m tftbot drag --ratio`.

## M4: kinh tế, lên cấp, roll

Mục `game.economy` trong `config/bot.yaml`. Mốc cấp và cách roll lấy từ hồ sơ `profile` (mặc định `fast8`);
M5 sẽ để mỗi đội hình ghi tên hồ sơ của nó:

| Hồ sơ | Dùng cho | Lên cấp | Roll |
|---|---|---|---|
| `fast8` | đội hình tướng 4 vàng | 4@2-1, 5@2-5, 6@3-2, 7@4-1, 8@4-2, 9@5-5 | từ 4-2 tới hết giai đoạn 4, roll xuống 20 vàng một lần |
| `fast9` | đội hình tướng 5 vàng | như fast8 nhưng 9@5-1 | giữ vàng ở cấp 8; từ 5-1 roll xuống 20 |
| `reroll_5` | reroll tướng 1 vàng | dừng cấp 5, từ 4-1 lên 7/8 | slow roll 3-1 tới 4-1: roll phần trên 50 |
| `reroll_6` | reroll tướng 2 vàng | 6@3-1, 7@4-1, 8@4-5 | slow roll 3-1 tới 4-1 |
| `reroll_7` | reroll tướng 3 vàng | 7@3-5, 8@4-5 | slow roll từ 3-5 |

Mỗi nhịp, sau khi mua tướng, bot quyết định tiêu vàng:

1. Máu ≤ `panic_hp` (30) thì roll xuống còn 10 vàng để cứu máu.
2. Dưới cấp mục tiêu của vòng (`level_plan` của hồ sơ) thì mua XP.
3. Cửa sổ roll (`roll_down`, ví dụ "4-2": 20): từ 4-2 tới hết giai đoạn 4, khi đã đủ cấp mục tiêu thì roll
   tới còn 20 vàng. Chạm sàn một lần là xong, không roll xuống lại trong trận. Tới 4-5 (`roll_force_after: 3`)
   mà vẫn chưa đủ cấp thì roll luôn phần vàng trên sàn. Trong cửa sổ, mua tướng cũng giữ lại mức sàn.
4. Máu ≤ `low_hp` (50) thì không giữ 50 vàng nữa, roll xuống còn 30.
5. Slow roll của hồ sơ reroll: roll phần vàng trên 50.
6. Vàng vượt 50 + 4 thì tiêu phần dư: chưa cấp 9 thì mua XP, cấp 9 rồi thì roll.
7. Từ `late_roll_level` của hồ sơ (8; fast9 là 9) roll phần vàng trên `late_keep_gold` (30).

Luật máu chỉ chạy khi bot đã đọc được máu của mình.

Ngoài ra bot giữ vàng theo mốc 10 để ăn lãi. Tướng lấp bàn không được làm tụt mốc lãi; tướng muốn mua
và tướng để lên sao được tụt một mốc. Bấm mua XP hoặc roll mà vàng không giảm thì bot ngừng loại đó tới
vòng sau. Ghép sao do game tự làm khi đủ 3 bản; bot ưu tiên mua tướng đã có bản để lên sao.

## M5: đội hình meta, chọn lõi, nhật ký giải thích

**Đội hình** nằm trong `data/comps/*.yaml`, mỗi file một bài (xem `data/comps/README.md`): tên, hạng S/A/B/C,
hồ sơ kinh tế (`fast8`, `reroll_6`...), tướng (vai trò, tướng chính, vị trí, đồ), tướng giữ đầu trận, mảnh đồ
ưu tiên ở vòng đi chợ, lõi hợp bài, và `requires` cho bài reroll (ví dụ cần sẵn 2 Ziggs mới theo).
Bot kiểm tra tên tướng/đồ/hồ sơ khi khởi động và báo đủ mọi lỗi một lần.

**Chọn bài theo trận.** Mỗi vòng mới bot chấm điểm mọi bài: hạng bài, mỗi bản tướng chính đã có 3 điểm,
tướng khác 1,5, tướng giữ đầu trận 1 (tới hết giai đoạn 3), tướng chính đang ở shop 0,5. Đầu trận bot theo bài
hạng cao; bài khác phải hơn bài đang theo 2 điểm (giai đoạn 2), 3 (giai đoạn 3), 6 (giai đoạn 4) mới đổi;
từ giai đoạn 5 khóa bài. Bài đang theo quyết định tướng nào cần mua và **kiểu roll** (hồ sơ kinh tế của bài).
Từ giai đoạn 4, bot không mua cặp tướng lạ ngoài bài nữa (`pairs_any_until_stage: 3`).

**Lõi.** Bot đọc tên 3 thẻ bằng OCR, chọn lõi trong danh sách của bài đang theo, rồi tới danh sách chung
`data/augments.yaml`; không thẻ nào quen thì chọn thẻ giữa.

**Nhật ký giải thích** (tiếng Việt) ở `logs/<instance>/<ngày>_giai_thich.log`, ví dụ:

```
[3-1] Chọn bài Choreographer Ahri Alune (điểm 2.0): chưa có tướng nào, chọn bài hạng cao
[3-1] Mua Annie: tướng giữ đầu trận của bài Choreographer Ahri Alune
[4-2] Roll: cửa sổ roll 4-2, roll tới còn 20 vàng
Chọn lõi Commerce Core: lõi mạnh chung cho mọi bài
```

Tắt đội hình: `game.use_comps: false` (bot quay về danh sách `wanted` như M4).

**Ghép đồ** (`game.combine_items`). Bot đọc bệ đồ bên trái (10 ô, `item_bench` trong layout): ô có khung
vàng đồng là có đồ, so với ảnh mẫu `assets/templates/items/` để biết mảnh gì. Theo `items` của bài (tướng chủ
lực trước, rồi tank), khi bệ có đủ 2 mảnh của một món và tướng nhận đang ở trên bàn, bot kéo lần lượt 2 mảnh
lên tướng đó. Kéo mà mảnh không rời bệ thì ngừng ghép tới vòng sau. Thiếu ảnh mẫu món nào thì bỏ qua món đó
(hiện còn thiếu kiếm, gậy, xẻng, chảo).

**Ghép đồ tạm.** Chủ lực chưa lên bàn hoặc thiếu mảnh mà bệ đã có từ `items_hold_max` (2) món, hoặc đã tới
giai đoạn 4, hoặc máu thấp: bot ghép món đủ mảnh cho tướng đang trên bàn. Đồ thủ (giáp, áo choàng, đai) cho
tank hoặc tướng hàng đầu; đồ công cho chủ lực hoặc tướng hàng sau; ưu tiên món có trong danh sách đồ của bài.
Không tự ghép ấn (xẻng, chảo).

**Tháo đồ tạm.** Khi chủ lực của bài đã lên sân mà đồ đang nằm trên tướng ngoài bài, bot bán tướng giữ tạm
(mỗi vòng một tướng); game trả đồ về bệ, rồi bot đưa đồ cho chủ lực. Nếu bệ có Magnetic Remover thì bot dùng nó tháo đồ, không cần bán tướng.

**Xếp vị trí.** Đưa tướng lên bàn thì ưu tiên tướng thuộc bài, đặt đúng ô `pos` của bài; ô đó có người thì
đặt ô trống gần nhất. Tướng không ghi `pos`: tank đứng hàng đầu, chủ lực hàng cuối.

**Đi chợ.** Mảnh đồ trong `components` của bài được ưu tiên trước bảng `priority` chung.

**Sao và đổi tướng** (`game.swap_upgrades`). Bot đọc thẻ màu bên trái thanh máu: đồng là 1 sao, bạc là 2 sao,
vàng là 3 sao (3 sao chưa thấy trong trận thử). Khi bàn đã đủ người mà hàng chờ có tướng 2 sao, bot kéo tướng đó
đè lên tướng 1 sao yếu nhất trên bàn để hai tướng đổi chỗ: ưu tiên thay tướng ngoài bài. Bot không thay tướng
chính của bài bằng tướng ngoài bài, và không thay tướng đang cầm đồ.


## App bot (cửa sổ riêng)

Chạy một lần `Tao_bieu_tuong_Desktop.bat` (hoặc `python -m tftbot shortcut`): ngoài Desktop có biểu tượng "Bot DTCL".
Bấm đúp biểu tượng là mở app: bảng điều khiển bên dưới trong một cửa sổ riêng (Edge ở chế độ app, không thanh địa chỉ),
không hiện cửa sổ đen. Đóng cửa sổ là app tắt, bot đang chạy cũng dừng. Không cần mạng: trang và bot chạy ngay trên máy,
không tải gì từ Internet (chỉ game trong MuMu cần mạng như bình thường). Mở không qua biểu tượng: `python -m tftbot app`.

## Bảng điều khiển (giao diện)

Bấm đúp `Mo_bang_dieu_khien.bat` (hoặc chạy `python -m tftbot panel`), trình duyệt mở trang `http://127.0.0.1:8765`:

- chọn đội hình meta cho trận (xem luôn đội hình đầu, giữa, cuối trận và hệ kích được), hoặc để bot tự chọn;
- nút Bắt đầu và Dừng, số trận muốn chơi;
- trạng thái trực tiếp: vòng, vàng, cấp, máu, số quân trên bàn, hàng chờ, bài đang theo;
- dòng "bot đang làm gì và vì sao";
- bảng chấm 9 bước cơ bản của trận gần nhất.

Trang chỉ mở được trên chính máy này. Để cửa sổ đen (cửa sổ lệnh) mở trong lúc dùng; đóng nó thì bot dừng.

## Chọn đội hình muốn chơi

```
python -m tftbot comps                    # danh sách đội hình, hạng, kiểu vận hành, ngày cập nhật
python -m tftbot run --comp ahri_alune    # chơi đúng bài này cả trận, bot không tự đổi
```

Hoặc ghi `comp: ahri_alune` trong mục `game` của `config/bot.yaml`. Không chọn (hoặc `--comp auto`) thì bot tự
chọn bài theo tướng đang có. Khi theo một bài, bot chỉ mua tướng của bài (cộng tướng lấp để giữ máu, sẽ bán khi có
tướng đúng bài), lên cấp và roll đúng các mốc của bài (`profile`, hoặc `plan` riêng ghi trong file bài), ngoài các
mốc đó chỉ roll khi máu thấp. Đổi patch thì sửa file trong `data/comps/` và ghi lại `source`, `updated`.

## Bảng chấm bước cơ bản sau mỗi trận

Bot chơi theo luật viết sẵn, không tự học qua từng trận. Muốn biết nó đã chắc các thao tác cơ bản chưa thì
chấm từ log, không đoán:

```
python -m tftbot scorecard            # trận cuối trong file log mới nhất
python -m tftbot scorecard --game 2   # trận thứ 2 trong file
```

Bảng chấm các mục: đọc được máu, bàn đủ quân theo cấp, không kéo tướng lặp lại, lên cấp đúng mốc, có roll,
roll/XP không bị chặn nhầm, tiêu hết vàng trước khi bị loại, không bán tướng chưa rõ tên, ghép đồ, đồ không nằm
phí trên bệ, chọn lõi có căn cứ, biết chuỗi thắng/thua. Quy ước làm việc: bảng chưa đạt hết trong 2 trận liền
thì chỉ sửa thao tác cơ bản, chưa thêm chiến thuật mới.

Thao tác giữ máu cơ bản (trong `strategy/shop.py` và `InGameBrain._upgrade`): bàn thiếu quân thì mua tướng lấp
ở mọi giai đoạn (cấp càng cao được mua tướng càng đắt, được tụt một mốc lãi); tìm được tướng đúng bài thì kéo
lên thay tướng lấp cùng số sao trên bàn, rồi bán tướng lấp 1 sao vừa bị thay.

## Ảnh màn hình cần chuẩn bị cho M2

Chụp bằng `python -m tftbot screenshot` hoặc phím `o` trong calibrate, ở 1280x720:
sảnh chờ, đang tìm trận, popup Chấp nhận, màn tải trận, carousel, giai đoạn chuẩn bị (shop mở),
giao tranh, chọn lõi, hết trận, và các popup hay gặp (thông báo, sự kiện, phần thưởng).

## Test

```powershell
python -m pytest
```

Test không cần trình giả lập: lệnh adb được thay bằng runner giả, ảnh được tạo trong test.

## Cấu trúc

```text
config/bot.yaml                  cấu hình chung
config/layouts/                  layout theo %, mỗi độ phân giải/tỉ lệ một file
assets/templates/                ảnh mẫu cắt ở 1280x720
tftbot/device/ldplayer.py        dò máy LDPlayer qua ldconsole list2, tìm serial ADB
tftbot/device/mumu.py            dò máy MuMu qua MuMuManager info, cổng 16384 + 32*n
tftbot/device/adb_client.py      chụp màn hình, tap, swipe, kéo thả có giữ, phím Back
tftbot/device/capture.py         giải mã screencap raw/PNG
tftbot/device/connect.py         ghép cấu hình → instance → AdbClient
tftbot/vision/layout.py          đổi tỉ lệ % sang pixel, kiểm tra layout
tftbot/vision/matcher.py         khớp ảnh mẫu đa tỉ lệ
tftbot/vision/screen_detector.py nhận ra màn hình từ luật trong layout
tftbot/core/state.py             state machine điều hướng, timeout, retry, thoát kẹt
tftbot/core/executor.py          thao tác thật qua ADB hoặc dry-run
tftbot/core/humanizer.py         độ trễ và lệch tọa độ ngẫu nhiên
tftbot/core/controls.py          phím tắt F8/F9
tftbot/core/session.py           giới hạn số trận, thời gian, nghỉ giữa trận
tftbot/app.py                    vòng lặp chạy bot
tftbot/tools/recorder.py         ghi ảnh màn hình định kỳ
tftbot/tools/calibrate.py        tool calibrate (cửa sổ OpenCV)
tftbot/tools/layout_editor.py    logic lưu layout/cắt template (có test)
tftbot/utils/                    nạp cấu hình (pydantic), logging
tests/                           unit test
```
