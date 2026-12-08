"""Bảng điều khiển của bot: một trang web chạy ngay trên máy (http://127.0.0.1:8765), mở bằng trình duyệt.

Trên trang: chọn đội hình meta cho trận, nút Bắt đầu / Dừng, trạng thái trực tiếp (vòng, vàng, cấp, máu, số quân), dòng
"bot đang làm gì và vì sao", và bảng chấm 9 bước cơ bản của trận vừa chơi.

Bot vẫn là lệnh `python -m tftbot run` như trước: bảng điều khiển chỉ bật lệnh đó thành một tiến trình con, đọc các dòng
log nó in ra, và tắt nó khi bấm Dừng. Không có gì trong trận đi qua trang web.

Chỉ nghe ở 127.0.0.1 (máy khác không vào được). Lệnh Bắt đầu/Dừng phải kèm mã ngẫu nhiên in trong trang, để trang web
lạ đang mở trong trình duyệt không gọi được.
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import webbrowser
from collections import deque
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from tftbot.strategy.comps import STAGE_VI, Comp, load_comps
from tftbot.strategy.traits import TraitTable, load_traits
from tftbot.tools.scorecard import latest_log, score_file
from tftbot.utils.config_loader import BotConfig, load_yaml, resolve_path
from tftbot.vision.game_reader import load_champions

log = logging.getLogger(__name__)

STATE = re.compile(
    r"Trạng thái: vòng (\S+) \| vàng (\S+) \| cấp (\S+) \| xp .*? \| máu (\S+) \| bàn (\d+) \| địch (\d+) \| chờ (\d+)/(\d+)"
)
HP = re.compile(r"brain: Máu: (\d+)")
CLOCK = re.compile(r"(\d\d:\d\d:\d\d)")
COMP = re.compile(r"(?:Chọn bài|Chơi bài) (.+?)(?: \(điểm|:)|Đổi bài .+? -> (.+?) \(|đổi sang (.+?) \(điểm")
SHOP = re.compile(r"\| shop: (.*?)(?: \| sổ bàn|$)")
UNITS = re.compile(r"Quân: bàn (.*) \| chờ (.*)$")
ICON_DIR = "assets/champions"   # ảnh tướng (cắt từ ảnh chụp game của người chơi), không nằm trong git
ICON_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
SCREEN = re.compile(r"Màn hình: \S+ -> (\S+)")
STAGE_LEVEL = {"early": 5, "mid": 7, "late": 8}  # cấp tiêu biểu để hiện đội hình đầu/giữa/cuối trận
MAX_EVENTS = 60


def slug(name: str) -> str:
    """Tên tướng thành tên file không dấu cách, không ký tự lạ: "K'Sante" -> "ksante", "Dr. Mundo" -> "drmundo"."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


def icon_files(folder: Path) -> dict[str, Path]:
    """Ảnh tướng đang có trong thư mục: {slug: file}. Tên file là tên tướng ("Ahri.png", "K'Sante.png"...)."""
    if not folder.is_dir():
        return {}
    return {slug(p.stem): p for p in sorted(folder.iterdir()) if p.suffix.lower() in ICON_TYPES and slug(p.stem)}


def names(text: str) -> list[str]:
    """Tách "A, B, -, C" trong dòng log thành danh sách tên (bỏ ô trống)."""
    return [n for n in (x.strip() for x in text.split(",")) if n and n != "-"]


@dataclass
class BotProcess:
    """Tiến trình con chạy bot và những gì đọc được từ log của nó."""

    command: list[str] = field(default_factory=lambda: [sys.executable, "-m", "tftbot", "run"])
    cwd: str | None = None
    proc: subprocess.Popen | None = None
    comp: str = ""               # khóa bài đã chọn cho lần chạy này ("" = bot tự chọn)
    started_at: float = 0.0
    status: dict[str, str] = field(default_factory=dict)
    shop: list[str] = field(default_factory=list)    # tên tướng đang có trong shop (shop đóng thì rỗng)
    board: list[str] = field(default_factory=list)   # tướng trên bàn theo sổ ghi của bot
    bench: list[str] = field(default_factory=list)   # tướng ở hàng chờ theo sổ ghi của bot
    comp_name: str = ""          # bài bot đang theo (đọc từ log)
    screen: str = ""
    games: int = 0
    events: deque = field(default_factory=lambda: deque(maxlen=MAX_EVENTS))  # dòng giải thích: bot làm gì, vì sao
    tail: deque = field(default_factory=lambda: deque(maxlen=12))            # mấy dòng cuối bot in ra (để thấy lỗi)
    exit_code: int | None = None
    stop_reason: str = ""   # dòng "Bot dừng: ..." cuối cùng (vd. game đang ở chế độ Xếp hạng)
    _stopping: bool = False      # người dùng bấm Dừng: mã thoát khác 0 lúc đó không phải lỗi
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, comp: str = "", games: int | None = None, instance: int = 0) -> None:
        """Bật bot (đang chạy thì thôi). `comp` rỗng = bot tự chọn bài."""
        if self.running:
            return
        cmd = [*self.command, "--instance", str(instance)]
        if comp:
            cmd += ["--comp", comp]
        if games:
            cmd += ["--games", str(games)]
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
        with self._lock:
            self.comp, self.started_at, self.exit_code, self._stopping = comp, time.time(), None, False
            self.stop_reason = ""
            self.status, self.comp_name, self.screen, self.games = {}, "", "", 0
            self.shop, self.board, self.bench = [], [], []
            self.events.clear()
            self.tail.clear()
        self.proc = subprocess.Popen(
            cmd, cwd=self.cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # Windows: bot chạy ngầm, không hiện cửa sổ đen
        )
        threading.Thread(target=self._pump, args=(self.proc,), daemon=True).start()

    def stop(self) -> None:
        """Tắt bot. Bot không bấm gì nữa; trận đang chơi dở trong game vẫn còn đó."""
        proc = self.proc
        if proc is None or proc.poll() is not None:
            return
        self._stopping = True
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

    def _pump(self, proc: subprocess.Popen) -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            self.feed(line.rstrip("\n"))
        code = proc.wait()
        with self._lock:
            self.exit_code = 0 if self._stopping else code

    def feed(self, line: str) -> None:
        """Đọc một dòng log của bot."""
        if not line.strip():
            return
        with self._lock:
            self.tail.append(line)
            if line.startswith("Bot dừng:"):
                self.stop_reason = line.split(":", 1)[1].strip()
            if m := STATE.search(line):
                keys = ("round", "gold", "level", "hp", "board", "enemies", "bench", "bench_size")
                new = dict(zip(keys, m.groups()))
                if new["hp"] in ("None", "?") and self.status.get("hp"):
                    new["hp"] = self.status["hp"]  # shop che bảng máu: giữ số đọc được gần nhất
                self.status = new
                shop = SHOP.search(line)
                self.shop = names(shop.group(1)) if shop and shop.group(1) != "đóng" else []
            elif m := UNITS.search(line):
                self.board, self.bench = names(m.group(1)), names(m.group(2))
            elif m := HP.search(line):
                self.status["hp"] = m.group(1)
            elif "Bộ não: bắt đầu trận mới" in line:
                self.games += 1
                self.comp_name = ""
                self.shop, self.board, self.bench = [], [], []
            elif m := SCREEN.search(line):
                self.screen = m.group(1)
            if "tftbot.explain:" in line:
                text = line.split("tftbot.explain:", 1)[1].strip()
                clock = CLOCK.search(line[:24])
                self.events.appendleft({"t": clock.group(1) if clock else "", "text": text})
                if m := COMP.search(text):
                    self.comp_name = next(g for g in m.groups() if g)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "running": self.running, "comp": self.comp, "comp_name": self.comp_name, "screen": self.screen,
                "games": self.games, "status": dict(self.status), "events": list(self.events),
                "shop": list(self.shop), "board": list(self.board), "bench": list(self.bench),
                "tail": list(self.tail), "exit_code": self.exit_code, "stop_reason": self.stop_reason,
                "seconds": int(time.time() - self.started_at) if self.running else 0,
            }


def comp_cards(comps: list[Comp], traits: TraitTable) -> list[dict[str, Any]]:
    """Dữ liệu từng đội hình cho trang chọn bài: hạng, chủ lực, đội hình đầu/giữa/cuối trận kèm hệ kích được."""
    out = []
    for c in sorted(comps, key=lambda c: ("SABCD".find(c.tier) % 9, c.key)):  # hạng S trước, rồi A, B...
        stages = []
        for stage, level in STAGE_LEVEL.items():
            board = c.board_for(level)
            stages.append({
                "name": STAGE_VI[stage], "level": level, "units": board,
                "traits": traits.describe(board) if traits else "",
            })
        out.append({
            "key": c.key, "name": c.name, "tier": c.tier, "carries": c.carries, "updated": c.updated,
            "plan": "lịch lên cấp riêng theo trang meta" if c.plan else f"hồ sơ {c.profile}", "stages": stages,
        })
    return out


class Panel:
    """Dữ liệu và thao tác của bảng điều khiển (tách khỏi phần HTTP để kiểm thử được)."""

    def __init__(self, cfg: BotConfig, bot: BotProcess | None = None) -> None:
        self.cfg = cfg
        self.bot = bot or BotProcess()
        self.token = secrets.token_urlsafe(16)
        champions = load_champions(cfg.game.champions_file)
        completed = (load_yaml(cfg.game.items_file).get("completed") or {}).keys()
        self.comps = load_comps(cfg.game.comps_dir, champions, completed, cfg.game.economy.profiles)
        self.traits = load_traits(cfg.game.traits_file, champions)
        self.cards = comp_cards(self.comps, self.traits)
        self.champions = champions
        self.icon_dir = resolve_path(ICON_DIR)

    def champs(self) -> dict[str, dict[str, Any]]:
        """Mỗi tướng: giá, tên file ảnh và đã có ảnh chưa (chưa có thì trang hiện chữ cái đầu trên nền màu theo giá)."""
        have = icon_files(self.icon_dir)
        return {n: {"cost": c.cost, "slug": slug(n), "icon": slug(n) in have} for n, c in self.champions.items()}

    def icon(self, name: str) -> tuple[bytes, str] | None:
        """Ảnh của tướng có slug `name` (nội dung, kiểu file); None nếu chưa có. Chỉ đọc file trong thư mục ảnh."""
        path = icon_files(self.icon_dir).get(name)
        if path is None:
            return None
        return path.read_bytes(), ICON_TYPES[path.suffix.lower()]

    def state(self) -> dict[str, Any]:
        s = self.bot.snapshot()
        # đội hình bài đang theo nhắm tới ở cấp hiện tại
        comp = next((c for c in self.comps if c.name == s["comp_name"] or (not s["comp_name"] and c.key == s["comp"])), None)
        level = s["status"].get("level", "")
        s["target"] = comp.board_for(int(level)) if comp and level.isdigit() and int(level) >= 1 else []
        return s

    def start(self, comp: str, games: int | None) -> dict[str, Any]:
        if comp and comp not in {c.key for c in self.comps}:
            return {"ok": False, "error": f"Không có đội hình '{comp}'"}
        if games is not None and not 1 <= games <= 50:
            return {"ok": False, "error": "Số trận phải từ 1 tới 50"}
        self.bot.start(comp, games)
        return {"ok": True}

    def stop(self) -> dict[str, Any]:
        self.bot.stop()
        return {"ok": True}

    def scorecard(self) -> dict[str, Any]:
        path = latest_log(resolve_path(self.cfg.logging.dir))
        card = score_file(path) if path else None
        if card is None:
            return {"ok": False, "error": "Chưa có trận nào trong log để chấm"}
        steps = [{"step": s, "ok": card.step_ok(s)} for s in range(1, 10)]
        rnd = card.last_round
        return {
            "ok": True, "text": card.render(), "passed": card.steps_passed, "steps": steps,
            "log": path.name,  # type: ignore[union-attr]
            "round": f"{rnd[0]}-{rnd[1]}" if rnd else "?",
            "short": rnd is None or rnd < (4, 1),  # trận dừng trước giai đoạn 4: nhiều mục chưa đủ dữ liệu để chấm
        }


def make_handler(panel: Panel) -> type[BaseHTTPRequestHandler]:
    page = Path(__file__).with_name("panel.html").read_text(encoding="utf-8")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:  # không in từng lượt gọi ra màn hình
            return

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, data: dict[str, Any], code: int = 200) -> None:
            self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _local(self) -> bool:
            host = (self.headers.get("Host") or "").split(":")[0]
            return host in ("127.0.0.1", "localhost")

        def do_GET(self) -> None:  # noqa: N802
            if not self._local():
                return self._json({"ok": False, "error": "chỉ dùng trên máy này"}, 403)
            if self.path in ("/", "/index.html"):
                html = page.replace("__TOKEN__", panel.token)
                return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            if self.path == "/api/state":
                return self._json(panel.state())
            if self.path == "/api/comps":
                return self._json({"comps": panel.cards, "chosen": panel.cfg.game.comp or "", "champs": panel.champs()})
            if m := re.fullmatch(r"/champ/([a-z0-9]+)\.png", self.path.split("?")[0]):
                found = panel.icon(m.group(1))
                if found is None:
                    return self._json({"ok": False, "error": "chưa có ảnh tướng này"}, 404)
                return self._send(200, found[0], found[1])
            if self.path == "/api/scorecard":
                return self._json(panel.scorecard())
            self._json({"ok": False, "error": "không có trang này"}, 404)

        def do_POST(self) -> None:  # noqa: N802
            if not self._local() or not secrets.compare_digest(self.headers.get("X-Token") or "", panel.token):
                return self._json({"ok": False, "error": "không được phép"}, 403)
            size = min(int(self.headers.get("Content-Length") or 0), 4096)
            try:
                data = json.loads(self.rfile.read(size) or b"{}")
            except ValueError:
                return self._json({"ok": False, "error": "dữ liệu sai"}, 400)
            if self.path == "/api/start":
                games = data.get("games")
                return self._json(panel.start(str(data.get("comp") or ""), int(games) if games else None))
            if self.path == "/api/stop":
                return self._json(panel.stop())
            self._json({"ok": False, "error": "không có lệnh này"}, 404)

    return Handler


def serve(cfg: BotConfig, port: int = 8765, open_browser: bool = True, bot: BotProcess | None = None) -> None:
    """Chạy bảng điều khiển tới khi bấm Ctrl+C; thoát thì tắt luôn bot đang chạy."""
    panel = Panel(cfg, bot)
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(panel))
    url = f"http://127.0.0.1:{port}/"
    print(f"Bảng điều khiển bot: {url}  (để cửa sổ này mở; Ctrl+C để thoát)")
    if open_browser:
        threading.Timer(0.6, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        panel.bot.stop()
        server.server_close()
