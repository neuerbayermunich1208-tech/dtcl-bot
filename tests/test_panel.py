"""Bảng điều khiển: đọc log của bot, bật/tắt bot, và phần HTTP chỉ nhận lệnh từ chính trang của nó."""

from __future__ import annotations

import json
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from tftbot.ui.panel import BotProcess, Panel, make_handler
from tftbot.utils.config_loader import load_bot_config

P = "23:10:01.120 [INFO] tftbot.core.brain: "
E = "23:10:02.450 [INFO] tftbot.explain: "
FAKE_BOT = (
    "import sys, time\n"
    "print('23:10:00.000 [INFO] tftbot.core.brain: Bộ não: bắt đầu trận mới', flush=True)\n"
    "print('23:10:02.450 [INFO] tftbot.explain: [2-1] Mua Jhin: tướng chủ lực của bài Classical Jhin', flush=True)\n"
    "print('ARGS ' + ' '.join(sys.argv[1:]), flush=True)\n"
    "time.sleep(30)\n"
)


def test_feed_reads_status_events_and_comp() -> None:
    bot = BotProcess()
    bot.feed(P + "Bộ não: bắt đầu trận mới")
    bot.feed("23:10:00.500 [INFO] tftbot.core.state: Màn hình: carousel -> planning")
    bot.feed(E + "Chơi bài Choreographer Ahri Alune: người chơi đã chọn trước trận, chỉ đổi khi bị tranh bài")
    bot.feed(P + "Máu: 84")
    bot.feed(P + "Trạng thái: vòng 3-2 | vàng 34 | cấp 6 | xp (2, 20) | máu None | bàn 6 | địch 0 | chờ 3/9 | shop: mở")
    bot.feed(E + "[3-2] Mua Ahri: tướng chủ lực của bài Choreographer Ahri Alune")
    s = bot.snapshot()
    assert s["games"] == 1 and s["screen"] == "planning" and s["comp_name"] == "Choreographer Ahri Alune"
    assert s["status"]["round"] == "3-2" and s["status"]["gold"] == "34" and s["status"]["level"] == "6"
    assert s["status"]["hp"] == "84"                      # shop che bảng máu: giữ số đọc được gần nhất
    assert s["events"][0] == {"t": "23:10:02", "text": "[3-2] Mua Ahri: tướng chủ lực của bài Choreographer Ahri Alune"}
    bot.feed(E + "[3-5] Bài Choreographer Ahri Alune đang bị 2 người chơi khác tranh: đổi sang Classical Jhin (điểm 7.5)")
    assert bot.snapshot()["comp_name"] == "Classical Jhin"


@pytest.fixture
def panel():  # type: ignore[no-untyped-def]
    p = Panel(load_bot_config(), BotProcess(command=[sys.executable, "-c", FAKE_BOT]))
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(p))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield p, f"http://127.0.0.1:{server.server_address[1]}"
    p.bot.stop()
    server.shutdown()
    server.server_close()


def call(url: str, data: dict | None = None, token: str | None = None, host: str | None = None) -> tuple[int, dict | str]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Token"] = token
    if host:
        headers["Host"] = host
    req = urllib.request.Request(url, json.dumps(data).encode() if data is not None else None, headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            body = r.read().decode("utf-8")
            code = r.status
    except urllib.error.HTTPError as e:
        body, code = e.read().decode("utf-8"), e.code
    try:
        return code, json.loads(body)
    except ValueError:
        return code, body


def test_page_lists_every_comp_with_its_stage_boards(panel) -> None:  # type: ignore[no-untyped-def]
    p, url = panel
    code, page = call(url + "/")
    assert code == 200 and "Bot ĐTCL" in page and p.token in page
    code, data = call(url + "/api/comps")
    assert code == 200 and len(data["comps"]) == len(p.comps) >= 8  # type: ignore[index]
    assert [c["tier"] for c in data["comps"]][:2] == ["S", "S"]  # type: ignore[index]   # hạng S xếp trên cùng
    ahri = next(c for c in data["comps"] if c["key"] == "ahri_alune")  # type: ignore[index]
    assert ahri["tier"] == "S" and "Ahri" in ahri["carries"]
    assert [s["name"] for s in ahri["stages"]] == ["đầu trận", "giữa trận", "cuối trận"]
    assert all(s["units"] and s["traits"] for s in ahri["stages"])


def test_start_and_stop_need_the_page_token(panel) -> None:  # type: ignore[no-untyped-def]
    p, url = panel
    assert call(url + "/api/start", {"comp": "ahri_alune"})[0] == 403                    # trang lạ: không có mã
    assert call(url + "/api/start", {"comp": "ahri_alune"}, token="sai")[0] == 403
    assert call(url + "/api/state", host="evil.example")[0] == 403                       # tên miền lạ trỏ về máy này
    assert not p.bot.running
    code, data = call(url + "/api/start", {"comp": "khong_co"}, token=p.token)
    assert data == {"ok": False, "error": "Không có đội hình 'khong_co'"} and not p.bot.running
    code, data = call(url + "/api/start", {"comp": "ahri_alune", "games": 2}, token=p.token)
    assert code == 200 and data == {"ok": True}
    for _ in range(50):
        state = call(url + "/api/state")[1]
        if len(state["tail"]) >= 3:  # type: ignore[index]
            break
        time.sleep(0.1)
    assert state["running"] and state["comp"] == "ahri_alune" and state["games"] == 1  # type: ignore[index]
    assert state["tail"][-1] == "ARGS --instance 0 --comp ahri_alune --games 2"  # type: ignore[index]
    assert state["events"][0]["text"].startswith("[2-1] Mua Jhin")  # type: ignore[index]
    assert call(url + "/api/stop", {}, token=p.token)[1] == {"ok": True}
    assert not p.bot.running
    for _ in range(30):
        if p.bot.snapshot()["exit_code"] is not None:
            break
        time.sleep(0.1)
    assert p.bot.snapshot()["exit_code"] == 0            # bấm Dừng không bị coi là bot lỗi


def test_cli_has_panel_command() -> None:
    from tftbot.__main__ import build_parser

    args = build_parser().parse_args(["panel", "--no-browser", "--port", "9000"])
    assert args.port == 9000 and args.no_browser


def test_champion_pictures_are_served_only_from_the_icon_folder(panel, tmp_path) -> None:  # type: ignore[no-untyped-def]
    p, url = panel
    p.icon_dir = tmp_path
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 20
    (tmp_path / "K'Sante.png").write_bytes(png)
    (tmp_path / "ghi chu.txt").write_text("không phải ảnh", encoding="utf-8")
    champs = call(url + "/api/comps")[1]["champs"]  # type: ignore[index]
    assert champs["K'Sante"] == {"cost": 3, "slug": "ksante", "icon": True} and champs["Ahri"]["icon"] is False
    with urllib.request.urlopen(url + "/champ/ksante.png", timeout=5) as r:
        assert r.read() == png and r.headers["Content-Type"] == "image/png"
    assert call(url + "/champ/ahri.png")[0] == 404                    # chưa có ảnh: trang tự hiện chữ cái đầu
    assert call(url + "/champ/..%2F..%2Fconfig%2Fbot.png")[0] == 404  # không đọc được file ngoài thư mục ảnh
    assert call(url + "/champ/ghichu.png")[0] == 404


def test_state_lists_shop_board_bench_and_target_board() -> None:
    bot = BotProcess()
    bot.comp = "ahri_alune"
    bot.feed(P + "Trạng thái: vòng 4-1 | vàng 32 | cấp 7 | xp (6, 48) | máu 70 | bàn 7 | địch 0 | chờ 2/9 | "
                 "shop: Ekko, -, K'Sante, -, Dr. Mundo | sổ bàn 7")
    bot.feed(P + "Quân: bàn Ahri, Garen, ? | chờ Kayn, Kayn")
    panel = Panel(load_bot_config(), bot)
    s = panel.state()
    assert s["shop"] == ["Ekko", "K'Sante", "Dr. Mundo"] and s["board"] == ["Ahri", "Garen", "?"]
    assert s["bench"] == ["Kayn", "Kayn"]
    ahri = next(c for c in panel.comps if c.key == "ahri_alune")
    assert s["target"] == ahri.board_for(7) and len(s["target"]) == 7
    bot.feed(P + "Trạng thái: vòng 4-1 | vàng 32 | cấp 7 | xp (6, 48) | máu 70 | bàn 7 | địch 0 | chờ 2/9 | shop: đóng | sổ bàn 7")
    assert panel.state()["shop"] == []


def test_app_window_gets_a_fresh_profile_each_launch(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """09/12: Edge cũ giữ hồ sơ chung nên app mở ra rồi tắt ngay."""
    from tftbot.ui.app import app_profile

    base = tmp_path / ".app_window"
    (base / "Default").mkdir(parents=True)        # hồ sơ chung kiểu cũ
    first = app_profile(base)
    assert first.is_dir() and not (base / "Default").exists()
    import time as _t
    _t.sleep(1.1)
    second = app_profile(base)
    assert second != first and second.is_dir() and not first.exists()
