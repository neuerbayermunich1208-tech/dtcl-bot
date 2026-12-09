"""Vòng lặp chạy bot cho một máy giả lập."""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from tftbot.core.controls import Controls
from tftbot.core.executor import AdbExecutor, DryRunExecutor, Executor
from tftbot.core.humanizer import Humanizer
from tftbot.core.session import Session
from tftbot.core.state import GameFlow, InGameHandler, ModeRefused, StuckError, idle_in_game
from tftbot.device.adb_client import AdbClient
from tftbot.device.runner import CommandError
from tftbot.utils.config_loader import BotConfig
from tftbot.utils.logging_setup import save_error_screenshot
from tftbot.vision.layout import Layout, load_layout
from tftbot.vision.screen_detector import Screen, ScreenDetector

if TYPE_CHECKING:
    from tftbot.core.brain import InGameBrain

log = logging.getLogger(__name__)


def make_brain(cfg: BotConfig, layout: Layout) -> InGameBrain | None:
    """Tạo bộ não trong trận (M3). Thiếu OCR hoặc tắt trong cấu hình thì trả về None (chỉ điều hướng)."""
    if not cfg.game.enabled:
        log.info("game.enabled = false: bot chỉ điều hướng, không mua bán trong trận")
        return None
    from tftbot.core.brain import InGameBrain, load_items
    from tftbot.vision.game_reader import GameReader, load_champions
    from tftbot.vision.ocr import RapidOcrEngine

    try:
        ocr = RapidOcrEngine()
    except RuntimeError as exc:
        log.error("%s. Bot sẽ chỉ điều hướng như M2.", exc)
        return None
    champions = load_champions(cfg.game.champions_file)
    reader = GameReader(layout, ocr, champions)
    from tftbot.utils.config_loader import load_yaml, resolve_path

    planner = None
    if cfg.game.use_comps:
        from tftbot.strategy.comps import CompPlanner, load_comps

        completed = (load_yaml(cfg.game.items_file).get("completed") or {}).keys()
        comps = load_comps(cfg.game.comps_dir, champions, completed, cfg.game.economy.profiles)
        planner = CompPlanner(comps) if comps else None
        if planner is not None and cfg.game.comp:
            pinned = planner.pin(cfg.game.comp)
            if pinned is not None:
                log.info("Người chơi chọn đội hình: %s (%s)", pinned.name, pinned.key)
    generic = [str(a) for a in (load_yaml(cfg.game.augments_file).get("generic") or [])]
    from tftbot.strategy.items import load_recipes
    from tftbot.vision.item_bench import ItemBenchReader

    from tftbot.strategy.traits import load_traits

    traits = load_traits(cfg.game.traits_file, champions)
    if traits:
        log.info("Đã nạp bảng hệ tộc: %d hệ", len(traits.breaks))
    items = load_items(cfg.game.items_file)
    specials = load_yaml(cfg.game.items_file).get("specials") or {}
    brain = InGameBrain(
        layout, reader, cfg.game, champions, items, planner=planner,
        generic_augments=generic,
        item_bench=ItemBenchReader(
            layout,
            {it.key: it.template for it in items} | {k: v["template"] for k, v in specials.items()},
            skip_top={k: int(v.get("skip_top", 0)) for k, v in specials.items()},
        ),
        recipes=load_recipes(load_yaml(cfg.game.items_file)),
        name_file=resolve_path("logs/own_name.txt"),
        traits=traits,
    )
    brain.load_name()
    return brain


def make_mode_reader(layout: Layout, brain: InGameBrain | None):  # type: ignore[no-untyped-def]
    """Hàm đọc chữ chế độ chơi (NORMAL/RANKED) cho chốt chặn chỉ chơi Normal. Luôn có: không có OCR thì đọc ra
    chuỗi rỗng, chốt chặn coi là chưa rõ chế độ và dừng bot chứ không bấm tìm trận."""
    if brain is not None:
        return brain.reader.read_mode
    cache: dict[str, object] = {}

    def read(image):  # type: ignore[no-untyped-def]
        if "reader" not in cache:  # nạp OCR lần đầu cần tới (chỉ ở màn chọn chế độ/hàng chờ/hết trận)
            from tftbot.vision.game_reader import GameReader
            from tftbot.vision.ocr import RapidOcrEngine

            try:
                cache["reader"] = GameReader(layout, RapidOcrEngine(), {})
            except RuntimeError as exc:
                log.error("%s: không đọc được chế độ chơi", exc)
                cache["reader"] = None
        reader = cache["reader"]
        return reader.read_mode(image) if reader is not None else ""  # type: ignore[attr-defined]

    return read


def run_bot(
    cfg: BotConfig,
    client: AdbClient,
    controls: Controls,
    log_dir,  # type: ignore[no-untyped-def]
    dry_run: bool = False,
) -> str:
    """Chạy đến khi hết phiên, bị dừng, hoặc kẹt. Trả về lý do dừng."""
    first = client.screenshot()
    size = (first.shape[1], first.shape[0])
    layout = load_layout(size, cfg.layout)
    detector = ScreenDetector(layout)
    if not detector.rules:
        log.warning("Layout chưa khai báo màn hình nào (mục screens); bot sẽ chỉ chờ. Hãy calibrate trước.")
    executor: Executor = DryRunExecutor() if dry_run else AdbExecutor(client, Humanizer(cfg.human, layout.scale))
    session = Session(cfg.session)
    pending_break = {"value": False}
    brain = make_brain(cfg, layout)
    handler: InGameHandler = brain if brain is not None else idle_in_game

    def game_done() -> None:
        if brain is not None:
            brain.reset()
        session.finish_game()
        log.info("Đã xong %d/%d trận", session.games_finished, cfg.session.max_games)
        pending_break["value"] = True

    flow = GameFlow(detector, layout, executor, cfg.flow, in_game_handler=handler, on_game_finished=game_done,
                    mode_reader=make_mode_reader(layout, brain))
    log.info("Bắt đầu %s (màn hình %dx%d)", "chạy thử (dry-run)" if dry_run else "chạy", *size)

    while not controls.stopped:
        controls.wait_if_paused()
        if controls.stopped:
            break
        tick_start = time.monotonic()
        try:
            img = client.screenshot()
        except CommandError as exc:
            log.error("Chụp màn hình lỗi: %s", exc)
            if controls.sleep(5):
                break
            continue
        try:
            ev = flow.step(img)
        except ModeRefused as exc:
            logging.getLogger("tftbot.explain").warning("%s", exc)
            return f"không phải trận Normal: {exc}"
        except StuckError as exc:
            log.error("%s", exc)
            if cfg.logging.screenshot_on_error:
                save_error_screenshot(img, log_dir, "stuck")
            return f"kẹt: {exc}"
        if ev.action != "wait":
            log.debug("%s -> %s %s", ev.screen.value, ev.action, ev.detail)

        if pending_break["value"]:
            pending_break["value"] = False
            reason = session.should_stop()
            if reason:
                return reason
            pause = session.break_seconds()
            log.info("Nghỉ %.0f giây trước trận kế tiếp", pause)
            if controls.sleep(pause):
                break

        # Vừa thao tác trong trận (mua, roll, kéo tướng): nhịp kế tiếp tới sớm, không chờ đủ tick_s.
        busy = ev.action not in ("wait", "none") and ev.screen in (Screen.PLANNING, Screen.COMBAT)
        tick = min(cfg.flow.tick_s, cfg.flow.busy_tick_s) if busy else cfg.flow.tick_s
        if ev.action == "roll":
            tick = min(tick, cfg.flow.roll_tick_s)
        # Đang nhặt cầu (hoặc vừa nhặt xong, cần mở shop lại): nhịp nhanh, bộ não chỉ dò cầu chứ không đọc chữ.
        fast = getattr(brain, "next_tick_s", None)
        if fast is not None:
            tick = min(tick, fast)
            brain.next_tick_s = None  # type: ignore[union-attr]
        remaining = tick - (time.monotonic() - tick_start)
        if remaining > 0 and controls.sleep(remaining):
            break
    return "người dùng dừng"
