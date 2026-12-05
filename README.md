# dtcl-bot

Bot tự chơi Đấu Trường Chân Lý (TFT Mobile bản VNG) trên LDPlayer 9, điều khiển qua ADB.
Đội hình, chiến thuật và độ phân giải đổi bằng file cấu hình, không phải sửa code.

> **Lưu ý:** dùng bot có thể vi phạm điều khoản sử dụng của game và có rủi ro khóa tài khoản.
> Nên thử trên tài khoản phụ.

Thiết kế tổng thể: xem tài liệu đề xuất kiến trúc (Bước 1) trong dự án.

## Tiến độ

| Mốc | Nội dung | Trạng thái |
| --- | --- | --- |
| M1 | Kết nối ADB, chụp màn hình, tool calibrate | xong |
| M2 | Nhận diện trạng thái, tự vào trận, chấp nhận, chơi lại | chưa |
| M3 | OCR vàng/cấp/máu/shop, mua bán tướng cơ bản | chưa |
| M4 | Kinh tế, lên cấp, roll, ghép sao | chưa |
| M5 | Đồ, vị trí, lõi, chọn đội hình linh hoạt | chưa |
| M6 | Đa instance, GUI | chưa |

## Cài đặt (Windows)

1. Cài [Python 3.11+](https://www.python.org/downloads/) (nhớ tick "Add python.exe to PATH").
2. Trong LDPlayer 9: **Cài đặt > Khác > Gỡ lỗi ADB** chọn **Mở kết nối cục bộ**.
   **Cài đặt > Nâng cao > Độ phân giải**: 1280x720 (khuyên dùng; 1600x900 và 1920x1080 cũng chạy được).
3. Tải code và cài thư viện:

   ```powershell
   git clone https://github.com/neuerbayermunich1208-tech/dtcl-bot
   cd dtcl-bot
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

4. Mở `config/bot.yaml`, sửa `ldplayer_dir` thành thư mục cài LDPlayer của bạn
   (thư mục có `ldconsole.exe` và `adb.exe`).

## Chạy thử M1

Bật LDPlayer trước, rồi trong thư mục dự án:

```powershell
# 1. Liệt kê instance: phải thấy instance của bạn ở trạng thái "đang chạy"
python -m tftbot instances

# 2. Chụp màn hình ra file
python -m tftbot screenshot --instance 0 --out screenshots/lobby.png

# 3. Đo tốc độ chụp (mục tiêu: dưới 300 ms/ảnh)
python -m tftbot bench --instance 0

# 4. Chạm thử giữa màn hình (theo tỉ lệ) và kéo thả thử (theo pixel)
python -m tftbot tap --instance 0 --ratio 0.5 0.5
python -m tftbot drag --instance 0 300 500 700 400 --ms 500
```

Nếu `instances` báo không tìm thấy chương trình: kiểm tra lại `ldplayer_dir`.
Nếu báo không kết nối được ADB: kiểm tra đã bật "Gỡ lỗi ADB" và khởi động lại LDPlayer.
Nếu chụp raw lỗi, bot tự chuyển sang PNG; có thể đặt hẳn `capture.method: png` trong `bot.yaml`.

## Tool calibrate

Dùng để vẽ vùng (ROI), lấy điểm bấm và cắt ảnh mẫu (template). Mọi tọa độ được lưu theo tỉ lệ %
vào `config/layouts/layout_1280x720.yaml`; template lưu ở `assets/templates/` với kích thước 1280x720.

```powershell
python -m tftbot calibrate --instance 0          # chụp trực tiếp từ LDPlayer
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

## Ảnh màn hình cần chuẩn bị cho M2

Chụp bằng `python -m tftbot screenshot` hoặc phím `o` trong calibrate, ở 1280x720:
sảnh chờ, đang tìm trận, popup Chấp nhận, màn tải trận, carousel, giai đoạn chuẩn bị (shop mở),
giao tranh, chọn lõi, hết trận, và các popup hay gặp (thông báo, sự kiện, phần thưởng).

## Test

```powershell
python -m pytest
```

Test không cần LDPlayer: lệnh adb được thay bằng runner giả, ảnh được tạo trong test.

## Cấu trúc

```text
config/bot.yaml                  cấu hình chung
config/layouts/                  layout theo %, mỗi độ phân giải/tỉ lệ một file
assets/templates/                ảnh mẫu cắt ở 1280x720
tftbot/device/ldplayer.py        dò instance qua ldconsole list2, tìm serial ADB
tftbot/device/adb_client.py      chụp màn hình, tap, swipe, kéo thả có giữ, phím Back
tftbot/device/capture.py         giải mã screencap raw/PNG
tftbot/device/connect.py         ghép cấu hình → instance → AdbClient
tftbot/vision/layout.py          đổi tỉ lệ % sang pixel, kiểm tra layout
tftbot/tools/calibrate.py        tool calibrate (cửa sổ OpenCV)
tftbot/tools/layout_editor.py    logic lưu layout/cắt template (có test)
tftbot/utils/                    nạp cấu hình (pydantic), logging
tests/                           unit test
```
