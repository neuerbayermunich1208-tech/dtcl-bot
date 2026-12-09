"""Dòng lệnh của bot.

Ví dụ:
    python -m tftbot instances
    python -m tftbot screenshot --instance 0 --out lobby.png
    python -m tftbot bench --instance 0
    python -m tftbot tap --instance 0 640 360
    python -m tftbot tap --instance 0 --ratio 0.5 0.5
    python -m tftbot drag --instance 0 300 500 600 400 --ms 500
    python -m tftbot calibrate --image lobby.png
    python -m tftbot record --instance 0 --interval 2
    python -m tftbot detect --image recordings/*/*.png
    python -m tftbot run --instance 0 --dry-run
    python -m tftbot run --instance 0 --games 1
"""

from __future__ import annotations

import argparse
import logging
import sys
from typing import TYPE_CHECKING

from tftbot.device.adb_client import AdbClient
from tftbot.device.connect import connect_instance, make_console, pick_instances
from tftbot.device.runner import CommandError
from tftbot.utils.config_loader import BotConfig, ConfigError, load_bot_config, resolve_path
from tftbot.utils.logging_setup import setup_logging

if TYPE_CHECKING:
    import numpy as np

log = logging.getLogger("tftbot")


def _client(cfg: BotConfig, index: int) -> AdbClient:
    console = make_console(cfg)
    inst = pick_instances(console.list_instances(), [index])[0]
    return connect_instance(cfg, inst)


def _to_px(client: AdbClient, values: list[float], ratio: bool) -> list[float]:
    if not ratio:
        return values
    w, h = client.screen_size()
    return [v * (w if i % 2 == 0 else h) for i, v in enumerate(values)]


def cmd_instances(cfg: BotConfig, args: argparse.Namespace) -> None:
    """In danh sách máy của trình giả lập."""
    console = make_console(cfg)
    found = console.list_instances()
    if not found:
        print("Không tìm thấy instance nào.")
    for i in found:
        res = f"{i.width}x{i.height}" if i.width else "?"
        state = "đang chạy" if i.running else "tắt"
        print(f"[{i.index}] {i.name:<20} {state:<10} {res:<10} {i.serial_hint or i.emulator_serial}")


def cmd_screenshot(cfg: BotConfig, args: argparse.Namespace) -> None:
    """Chụp một ảnh và lưu ra file."""
    import cv2

    client = _client(cfg, args.instance)
    img = client.screenshot()
    out = resolve_path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), img)
    print(f"Đã lưu {out} ({img.shape[1]}x{img.shape[0]})")


def cmd_bench(cfg: BotConfig, args: argparse.Namespace) -> None:
    """Đo tốc độ chụp màn hình."""
    client = _client(cfg, args.instance)
    avg = client.benchmark_capture(args.n)
    print(f"Chụp {client.capture_method}: trung bình {avg * 1000:.0f} ms/ảnh ({1 / avg:.1f} ảnh/giây)")


def cmd_tap(cfg: BotConfig, args: argparse.Namespace) -> None:
    """Chạm thử một điểm."""
    client = _client(cfg, args.instance)
    x, y = _to_px(client, [args.x, args.y], args.ratio)
    client.tap(x, y)
    print(f"Đã chạm {x:.0f},{y:.0f}")


def cmd_drag(cfg: BotConfig, args: argparse.Namespace) -> None:
    """Kéo thả thử."""
    client = _client(cfg, args.instance)
    x1, y1, x2, y2 = _to_px(client, [args.x1, args.y1, args.x2, args.y2], args.ratio)
    client.drag(x1, y1, x2, y2, args.ms)
    print(f"Đã kéo {x1:.0f},{y1:.0f} -> {x2:.0f},{y2:.0f}")


def cmd_record(cfg: BotConfig, args: argparse.Namespace) -> None:
    """Tự chụp màn hình định kỳ trong lúc người chơi chơi tay."""
    from datetime import datetime

    from tftbot.tools.recorder import record

    client = _client(cfg, args.instance)
    out = resolve_path(args.out) / f"{datetime.now():%Y%m%d_%H%M}"
    record(client, out, args.interval, args.minutes, args.threshold)


def cmd_run(cfg: BotConfig, args: argparse.Namespace) -> None:
    """Chạy bot (M2: tự vào trận, chấp nhận, chơi lại)."""
    from tftbot.app import run_bot
    from tftbot.core.controls import Controls

    if args.games:
        cfg.session.max_games = args.games
    if args.comp:
        cfg.game.comp = args.comp
    client = _client(cfg, args.instance)
    log_dir = setup_logging(cfg.logging.level, cfg.logging.dir, f"instance{args.instance}")
    controls = Controls()
    controls.install_hotkeys(cfg.hotkeys.pause, cfg.hotkeys.stop)
    try:
        reason = run_bot(cfg, client, controls, log_dir, dry_run=args.dry_run)
    except KeyboardInterrupt:
        reason = "Ctrl+C"
    finally:
        controls.remove_hotkeys()
    print(f"Bot dừng: {reason}")


def _load_images(cfg: BotConfig, args: argparse.Namespace) -> list[tuple[str, np.ndarray]]:
    """Ảnh từ --image (tự mở rộng *, **) hoặc chụp từ thiết bị."""
    import glob

    import cv2

    images = []
    if args.image:
        # PowerShell/cmd không tự mở rộng dấu *, nên tự mở rộng ở đây.
        paths = [p for pat in args.image for p in (sorted(glob.glob(pat, recursive=True)) or [pat])]
        for path in paths:
            img = cv2.imread(path)
            if img is None:
                raise CommandError(f"Không đọc được ảnh {path}")
            images.append((path, img))
    else:
        images.append(("thiết bị", _client(cfg, args.instance).screenshot()))
    return images


def cmd_read(cfg: BotConfig, args: argparse.Namespace) -> None:
    """In chỉ số đọc được (vàng, cấp, shop...) và thao tác bot sẽ làm, không bấm gì."""
    from tftbot.app import make_brain
    from tftbot.core.executor import DryRunExecutor
    from tftbot.vision.layout import load_layout
    from tftbot.vision.screen_detector import ScreenDetector

    for name, img in _load_images(cfg, args):
        layout = load_layout((img.shape[1], img.shape[0]), cfg.layout)
        brain = make_brain(cfg, layout)
        if brain is None:
            raise CommandError("Không tạo được bộ đọc chỉ số (xem lỗi phía trên)")
        screen = ScreenDetector(layout).detect(img).screen
        st = brain.reader.read(img)
        orbs = brain.orbs.find(img) if brain.orbs else []
        units = brain.carousel.scan(img) if brain.carousel else []
        dry = DryRunExecutor()
        action = brain(screen, img, dry, layout)
        print(f"{name}: [{screen.value}] {st.summary()}")
        print(f"    quả cầu: {[o.center for o in orbs]} | tướng đi chợ: {len(units)} | bot sẽ làm: {action} {dry.actions}")


def cmd_detect(cfg: BotConfig, args: argparse.Namespace) -> None:
    """In màn hình nhận ra được từ một ảnh hoặc từ thiết bị (để kiểm tra ảnh mẫu)."""
    from tftbot.vision.layout import load_layout
    from tftbot.vision.screen_detector import ScreenDetector

    for name, img in _load_images(cfg, args):
        layout = load_layout((img.shape[1], img.shape[0]), cfg.layout)
        det = ScreenDetector(layout).detect(img)
        scores = ", ".join(f"{k}={v:.2f}" for k, v in sorted(det.scores.items(), key=lambda kv: -kv[1]))
        print(f"{name}: {det.screen.value} ({det.score:.2f}) | {scores}")


def cmd_comps(cfg: BotConfig, args: argparse.Namespace) -> None:
    """In danh sách đội hình trong data/comps để người chơi chọn (`run --comp <khóa>` hoặc `game.comp`)."""
    from tftbot.strategy.comps import load_comps
    from tftbot.utils.config_loader import load_yaml
    from tftbot.vision.game_reader import load_champions

    champions = load_champions(cfg.game.champions_file)
    completed = (load_yaml(cfg.game.items_file).get("completed") or {}).keys()
    comps = load_comps(cfg.game.comps_dir, champions, completed, cfg.game.economy.profiles)
    chosen = (cfg.game.comp or "").strip().lower()
    print(f"{len(comps)} đội hình (đang chọn: {cfg.game.comp or 'bot tự chọn'}):")
    for c in sorted(comps, key=lambda c: ("SABCD".find(c.tier) % 9, c.key)):
        mark = "*" if chosen and chosen in (c.key.lower(), c.name.lower()) else " "
        how = "lịch riêng" if c.plan else c.profile
        print(
            f" {mark} {c.key:<18} hạng {c.tier} | {how:<10} | cập nhật {c.updated or '?':<10} | "
            f"chủ lực: {', '.join(c.carries)} | {c.name}"
        )
    print("Chọn: python -m tftbot run --comp <khóa>   hoặc ghi `comp: <khóa>` trong mục game của config/bot.yaml")


def cmd_panel(cfg: BotConfig, args: argparse.Namespace) -> None:
    """Mở bảng điều khiển trên trình duyệt: chọn đội hình, Bắt đầu/Dừng, trạng thái trực tiếp, bảng chấm."""
    from tftbot.ui.panel import serve

    serve(cfg, args.port, open_browser=not args.no_browser)


def cmd_app(cfg: BotConfig, args: argparse.Namespace) -> None:
    """Mở app bot (bảng điều khiển trong cửa sổ riêng, không cần mạng)."""
    from tftbot.ui.app import run_app

    run_app(cfg, args.port)


def cmd_shortcut(cfg: BotConfig, args: argparse.Namespace) -> None:
    """Tạo biểu tượng "Bot DTCL" ngoài Desktop để mở app bằng bấm đúp."""
    from tftbot.ui.app import create_shortcut

    print(f"Đã tạo biểu tượng: {create_shortcut()}")


def cmd_scorecard(cfg: BotConfig, args: argparse.Namespace) -> None:
    """In bảng chấm các bước cơ bản của một trận, đọc từ file log."""
    from pathlib import Path

    from tftbot.tools.scorecard import latest_log, score_file
    from tftbot.utils.config_loader import resolve_path

    path = Path(args.log) if args.log else latest_log(resolve_path(cfg.logging.dir))
    if path is None or not path.exists():
        raise CommandError("Không tìm thấy file log nào có trận đấu")
    card = score_file(path, args.game)
    if card is None:
        raise CommandError(f"{path}: không có trận thứ {args.game}")
    print(f"{path}")
    print(card.render())


def build_parser() -> argparse.ArgumentParser:
    """Tạo bộ phân tích tham số dòng lệnh."""
    p = argparse.ArgumentParser(prog="tftbot", description="Bot ĐTCL trên LDPlayer/MuMu")
    p.add_argument("--config", default="config/bot.yaml", help="File cấu hình chung")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("instances", help="Liệt kê máy của trình giả lập").set_defaults(func=cmd_instances)

    s = sub.add_parser("screenshot", help="Chụp màn hình ra file")
    s.add_argument("--instance", type=int, default=0)
    s.add_argument("--out", default="screenshots/screen.png")
    s.set_defaults(func=cmd_screenshot)

    b = sub.add_parser("bench", help="Đo tốc độ chụp màn hình")
    b.add_argument("--instance", type=int, default=0)
    b.add_argument("-n", type=int, default=10)
    b.set_defaults(func=cmd_bench)

    t = sub.add_parser("tap", help="Chạm thử một điểm")
    t.add_argument("--instance", type=int, default=0)
    t.add_argument("--ratio", action="store_true", help="Tọa độ theo tỉ lệ 0–1 thay vì pixel")
    t.add_argument("x", type=float)
    t.add_argument("y", type=float)
    t.set_defaults(func=cmd_tap)

    d = sub.add_parser("drag", help="Kéo thả thử")
    d.add_argument("--instance", type=int, default=0)
    d.add_argument("--ratio", action="store_true")
    d.add_argument("--ms", type=int, default=None, help="Thời gian kéo (ms)")
    for name in ("x1", "y1", "x2", "y2"):
        d.add_argument(name, type=float)
    d.set_defaults(func=cmd_drag)

    r = sub.add_parser("record", help="Tự chụp màn hình định kỳ (chỉ chụp, không bấm)")
    r.add_argument("--instance", type=int, default=0)
    r.add_argument("--interval", type=float, default=2.0, help="Số giây giữa hai lần chụp")
    r.add_argument("--minutes", type=float, default=45.0, help="Tự dừng sau số phút này")
    r.add_argument("--threshold", type=float, default=0.03, help="Bỏ ảnh khác ảnh trước ít hơn mức này (0–1)")
    r.add_argument("--out", default="recordings")
    r.set_defaults(func=cmd_record)

    rn = sub.add_parser("run", help="Chạy bot")
    rn.add_argument("--instance", type=int, default=0)
    rn.add_argument("--dry-run", action="store_true", help="Chỉ nhận diện và ghi log, không bấm gì")
    rn.add_argument("--games", type=int, default=None, help="Số trận tối đa (ghi đè bot.yaml)")
    rn.add_argument("--comp", default=None, help="Đội hình muốn chơi (khóa hoặc tên, xem lệnh comps); 'auto' = bot tự chọn")
    rn.set_defaults(func=cmd_run)

    cp = sub.add_parser("comps", help="Liệt kê các đội hình meta bot biết chơi")
    cp.set_defaults(func=cmd_comps)

    dt = sub.add_parser("detect", help="Xem bot nhận ra màn hình nào")
    dt.add_argument("--instance", type=int, default=0)
    dt.add_argument("--image", nargs="*", help="Một hoặc nhiều ảnh; bỏ trống thì chụp từ thiết bị")
    dt.set_defaults(func=cmd_detect)

    rd = sub.add_parser("read", help="Xem bot đọc được chỉ số gì và định làm gì (không bấm)")
    rd.add_argument("--instance", type=int, default=0)
    rd.add_argument("--image", nargs="*", help="Một hoặc nhiều ảnh; bỏ trống thì chụp từ thiết bị")
    rd.set_defaults(func=cmd_read)

    sc = sub.add_parser("scorecard", help="Bảng chấm các bước cơ bản của một trận (đọc từ log)")
    sc.add_argument("--log", default=None, help="File log chính; bỏ trống thì lấy file mới nhất có trận đấu")
    sc.add_argument("--game", type=int, default=-1, help="Trận thứ mấy trong file (1 = đầu, -1 = cuối)")
    sc.set_defaults(func=cmd_scorecard)

    pn = sub.add_parser("panel", help="Mở bảng điều khiển (giao diện) trên trình duyệt")
    pn.add_argument("--port", type=int, default=8765)
    pn.add_argument("--no-browser", action="store_true", help="Không tự mở trình duyệt")
    pn.set_defaults(func=cmd_panel)

    ap = sub.add_parser("app", help="Mở app bot: bảng điều khiển trong cửa sổ riêng")
    ap.add_argument("--port", type=int, default=8765)
    ap.set_defaults(func=cmd_app)

    sub.add_parser("shortcut", help="Tạo biểu tượng 'Bot DTCL' ngoài Desktop").set_defaults(func=cmd_shortcut)

    c = sub.add_parser("calibrate", help="Mở tool calibrate", add_help=False)
    c.set_defaults(func=None)
    return p


def main(argv: list[str] | None = None) -> int:
    """Điểm vào chính."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if "calibrate" in argv:
        from tftbot.tools.calibrate import main as calibrate_main

        idx = argv.index("calibrate")
        cfg_args = argv[:idx]
        rest = argv[idx + 1 :]
        if "--config" in cfg_args:
            rest += ["--config", cfg_args[cfg_args.index("--config") + 1]]
        setup_logging()
        calibrate_main(rest)
        return 0

    args = build_parser().parse_args(argv)
    try:
        cfg = load_bot_config(args.config)
        if args.command not in ("scorecard", "comps"):  # hai lệnh này chỉ đọc, không tạo file log mới
            setup_logging(cfg.logging.level, cfg.logging.dir)
        args.func(cfg, args)
    except (ConfigError, CommandError) as exc:
        log.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
