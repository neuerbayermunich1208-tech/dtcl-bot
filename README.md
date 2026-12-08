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
| M4 | Kinh tế, lên cấp, roll, ghép sao | đang làm (code xong, chờ chạy thử) |
| M5 | Đồ, vị trí, lõi, chọn đội hình linh hoạt | chưa |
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

Mục `game.economy` trong `config/bot.yaml`. Mỗi nhịp, sau khi mua tướng, bot quyết định tiêu vàng:

1. Dưới cấp mục tiêu của vòng (`level_plan`, mặc định 4 ở 2-1, 5 ở 2-5, 6 ở 3-2, 7 ở 4-1, 8 ở 4-2, 9 ở 5-5) thì mua XP.
2. Vòng roll (`roll_down`, mặc định 4-2 roll tới còn 20 vàng) thì roll.
3. Vàng vượt 50 + 4 thì tiêu phần dư: chưa cấp 9 thì mua XP, cấp 9 rồi thì roll.
4. Từ cấp 8 roll phần vàng trên `late_keep_gold` (30).

Ngoài ra bot giữ vàng theo mốc 10 để ăn lãi. Tướng lấp bàn không được làm tụt mốc lãi; tướng muốn mua
và tướng để lên sao được tụt một mốc. Bấm mua XP hoặc roll mà vàng không giảm thì bot ngừng loại đó tới
vòng sau. Ghép sao do game tự làm khi đủ 3 bản; bot ưu tiên mua tướng đã có bản để lên sao.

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
