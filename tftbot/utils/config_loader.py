"""Nạp và kiểm tra file cấu hình YAML bằng pydantic."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class ConfigError(Exception):
    """Lỗi cấu hình, kèm tên file và vị trí sai để người dùng sửa."""


class _Strict(BaseModel):
    """Model gốc: báo lỗi khi gặp khóa lạ (thường do gõ sai tên)."""

    model_config = ConfigDict(extra="forbid")


class CaptureConfig(_Strict):
    """Cách chụp màn hình."""

    method: Literal["raw", "png"] = "raw"
    fallback_to_png: bool = True


class InputConfig(_Strict):
    """Cách gửi thao tác chạm/kéo."""

    drag_method: Literal["swipe", "draganddrop"] = "swipe"
    default_drag_ms: int = Field(450, ge=50, le=5000)


class AdbConfig(_Strict):
    """Tham số gọi adb."""

    command_timeout_s: float = Field(10, gt=0)
    connect_retries: int = Field(3, ge=1)


class LoggingConfig(_Strict):
    """Tham số ghi log."""

    level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    dir: str = "logs"
    screenshot_on_error: bool = True


class HumanConfig(_Strict):
    """Hành vi giống người: độ trễ và lệch tọa độ."""

    action_delay_ms: tuple[int, int] = (180, 450)
    quick_delay_ms: tuple[int, int] = (70, 160)   # giữa các lần bấm mua liền nhau (thấy tướng đúng bài là mua ngay)
    tap_jitter_px: int = Field(4, ge=0, le=30)
    think_delay_ms: tuple[int, int] = (600, 1500)


class SessionConfig(_Strict):
    """Giới hạn một phiên chạy."""

    max_games: int = Field(5, ge=1)
    break_between_games_s: tuple[int, int] = (60, 240)
    stop_after_hours: float = Field(3, gt=0)


class FlowConfig(_Strict):
    """Nhịp vòng lặp và thời gian chờ tối đa (giây) cho từng màn hình."""

    tick_s: float = Field(1.0, gt=0)
    busy_tick_s: float = Field(0.45, gt=0)   # nhịp ngắn ngay sau khi vừa thao tác trong trận (mua, roll, kéo tướng)
    roll_tick_s: float = Field(0.25, gt=0)   # nhịp ngay sau khi roll: đủ cho thẻ shop mới hiện ra rồi đọc và mua luôn
    timeouts_s: dict[str, float] = Field(
        default_factory=lambda: {
            "lobby": 30, "mode_pick": 20, "mode_select": 30, "accept": 20, "post_game": 30, "game_over": 60, "popup": 20,
            "queue": 600, "loading": 240, "carousel": 90, "planning": 120, "combat": 180, "augment": 60,
        }
    )
    unknown_timeout_s: float = Field(25, gt=0)
    max_retries: int = Field(3, ge=1)
    max_escapes: int = Field(4, ge=1)


def _check_round(key: str) -> str:
    import re

    if not re.fullmatch(r"[1-9]-[1-7]", key):
        raise ValueError(f"vòng '{key}' phải có dạng giai đoạn-vòng, ví dụ 4-2")
    return key


class SlowRollConfig(_Strict):
    """Slow roll (đội hình reroll): từ vòng `start` tới trước vòng `end`, roll phần vàng trên `keep`."""

    start: str
    end: str | None = None  # None = tới hết trận
    keep: int = Field(50, ge=0)

    @field_validator("start", "end")
    @classmethod
    def _rounds(cls, v: str | None) -> str | None:
        return v if v is None else _check_round(v)


class EconomyProfile(_Strict):
    """Một kiểu chơi kinh tế (fast8, reroll...). Mặc định là fast8."""

    # vòng -> cấp nên đạt từ vòng đó
    level_plan: dict[str, int] = Field(
        default_factory=lambda: {"2-1": 4, "2-5": 5, "3-2": 6, "4-1": 7, "4-2": 8, "5-5": 9}
    )
    # vòng bắt đầu cửa sổ roll -> roll tới khi còn bấy nhiêu vàng. Cửa sổ kéo tới hết giai đoạn đó,
    # chỉ roll xong (chạm sàn) một lần mỗi trận.
    roll_down: dict[str, int] = Field(default_factory=lambda: {"4-2": 20})
    # quá vòng bắt đầu bấy nhiêu vòng mà vẫn chưa đủ cấp thì roll luôn (4-2 + 3 = 4-5)
    roll_force_after: int = Field(3, ge=0)
    late_roll_level: int = Field(8, ge=1, le=10)  # từ cấp này roll phần vàng trên late_keep_gold
    slow_roll: SlowRollConfig | None = None

    @field_validator("level_plan", "roll_down")
    @classmethod
    def _round_keys(cls, v: dict[str, int]) -> dict[str, int]:
        for key in v:
            _check_round(key)
        return v


def _default_profiles() -> dict[str, EconomyProfile]:
    early = {"2-1": 4, "2-5": 5}
    return {
        "fast8": EconomyProfile(),
        "fast9": EconomyProfile(
            level_plan={**early, "3-2": 6, "4-1": 7, "4-2": 8, "5-1": 9},
            roll_down={"5-1": 20},
            late_roll_level=9,
        ),
        "reroll_5": EconomyProfile(
            level_plan={**early, "4-1": 7, "4-2": 8, "5-5": 9},
            roll_down={},
            slow_roll=SlowRollConfig(start="3-1", end="4-1"),
        ),
        "reroll_6": EconomyProfile(
            level_plan={**early, "3-1": 6, "4-1": 7, "4-5": 8, "5-5": 9},
            roll_down={},
            slow_roll=SlowRollConfig(start="3-1", end="4-1"),
        ),
        "reroll_7": EconomyProfile(
            level_plan={**early, "3-2": 6, "3-5": 7, "4-5": 8, "5-5": 9},
            roll_down={},
            slow_roll=SlowRollConfig(start="3-5"),
        ),
    }


class EconomyConfig(_Strict):
    """Kinh tế (M4): lên cấp theo mốc vòng, giữ lãi, roll, theo hồ sơ `profile`."""

    enabled: bool = True
    profile: str = "fast8"                # tên hồ sơ trong `profiles` (M5: mỗi đội hình ghi một tên)
    profiles: dict[str, EconomyProfile] = Field(default_factory=_default_profiles)
    reroll_hunt_keep: int = Field(20, ge=0)  # bài reroll đủ bản chủ lực (hoặc từ 3-5) thì roll xuống mức này
    interest_cap: int = Field(50, ge=0)   # giữ tối đa bấy nhiêu vàng để ăn lãi
    excess_buffer: int = Field(4, ge=0)   # vàng dư hơn interest_cap + mức này thì mới tiêu
    max_level: int = Field(9, ge=1, le=10)
    late_keep_gold: int = Field(30, ge=0)
    xp_keep_gold: int = Field(0, ge=0)    # khi lên cấp theo mốc, giữ lại ít nhất bấy nhiêu vàng
    xp_cost: int = Field(4, ge=1)
    roll_cost: int = Field(2, ge=1)
    # luật máu (mọi hồ sơ; bỏ qua khi chưa đọc được máu)
    panic_hp: int = Field(30, ge=0)       # máu <= mức này: roll xuống tới panic_keep để cứu máu
    panic_keep: int = Field(10, ge=0)
    allin_hp: int = Field(15, ge=0)       # máu <= mức này: roll hết vàng (hướng dẫn "từ trận thua": ~15 máu thì all-in)
    low_hp: int = Field(50, ge=0)         # máu <= mức này: roll xuống tới low_hp_keep
    low_hp_keep: int = Field(30, ge=0)
    level_keep_gold: int = Field(30, ge=0)  # từ cấp 6: chỉ mua XP lên cấp nếu lên xong còn ít nhất bấy nhiêu vàng
    win_streak_min: int = Field(3, ge=0)  # chuỗi thắng từ bấy nhiêu trận (giai đoạn 2–3) thì lên cấp sớm một cấp; 0 = tắt

    @model_validator(mode="after")
    def _profile_exists(self) -> "EconomyConfig":
        if self.profile not in self.profiles:
            raise ValueError(f"không có hồ sơ kinh tế '{self.profile}' (có: {', '.join(self.profiles)})")
        return self

    @property
    def plan(self) -> EconomyProfile:
        """Hồ sơ đang dùng."""
        return self.profiles[self.profile]


class GameConfig(_Strict):
    """Hành động trong trận (M3): mua bán tướng, nhặt đồ, đi chợ."""

    enabled: bool = True                  # false = chỉ điều hướng như M2
    champions_file: str = "data/champions.yaml"
    items_file: str = "data/items.yaml"
    wanted: list[str] = Field(default_factory=list)  # tên tướng luôn ưu tiên mua (cộng với tướng của bài đang theo)
    key_units: list[str] = Field(default_factory=list)   # chủ lực / tướng chính của bài: gặp là mua (chỉ cần đủ vàng)
    three_star: list[str] = Field(default_factory=list)  # tướng săn 3 sao (lấy từ bài đang theo): mua tới đủ 9 bản
    use_comps: bool = True                # M5: tự chọn đội hình meta trong comps_dir và mua theo bài
    comps_dir: str = "data/comps"
    traits_file: str = "data/traits.yaml"  # bảng hệ tộc: mốc kích, tướng thuộc hệ, hàng đứng trước/sau
    comp: str | None = None               # đội hình người chơi chọn (khóa file hoặc tên); None/"auto" = bot tự chọn theo trận
    augments_file: str = "data/augments.yaml"
    buy_pairs: bool = True                # mua thêm tướng đã có để lên sao
    pairs_any_until_stage: int = Field(3, ge=1, le=9)  # sau giai đoạn này chỉ gom sao tướng thuộc bài
    fill_board: bool = True               # đầu trận mua tướng rẻ cho đủ quân
    fill_until_stage: int = Field(3, ge=1, le=9)
    fill_max_cost: int = Field(2, ge=1, le=5)
    reserve_gold: int = Field(0, ge=0)    # luôn giữ lại bấy nhiêu vàng (M4 sẽ tự tính theo lãi)
    place_units: bool = True              # kéo tướng từ hàng chờ lên bàn cờ cho đủ số ô theo cấp
    sell_when_full: bool = True           # hàng chờ đầy thì bán bớt
    bench_cap: int = Field(6, ge=3, le=9)  # hàng chờ có từ bấy nhiêu tướng thì thôi mua tướng lấp/ngoài bài, bán bớt
    bench_free_for_holds: int = Field(4, ge=1, le=9)  # tướng giữ chỗ chỉ mua khi hàng chờ còn bấy nhiêu ô trống
    swap_upgrades: bool = True            # M5: tướng 2 sao ở hàng chờ đổi chỗ với tướng 1 sao trên bàn
    player_name: str | None = None        # tên mình trong trận (để đọc máu); null = tự học từ nhãn trên linh thú
    items_hold_max: int = Field(2, ge=0, le=10)  # bệ có từ bấy nhiêu món thì ghép tạm cho tướng đang trên bàn
    combine_items: bool = True            # M5: ghép đồ cho tướng của bài theo kế hoạch đồ
    pickup_orbs: bool = True
    carousel: bool = True
    orb_interval_s: float = Field(1.5, gt=0)   # thấy cầu mới thì bắt đầu lượt nhặt cách lượt trước ít nhất bấy nhiêu giây
    orb_tick_s: float = Field(0.3, gt=0)       # trong lượt nhặt cầu: nhịp chụp và dò cầu (không đọc chữ)
    open_shop_interval_s: float = Field(4.0, gt=0)
    look_around: bool = True              # mỗi vòng hạ shop một lần để nhìn cả sân (cầu rơi sau bảng shop, bảng máu)
    economy: EconomyConfig = Field(default_factory=EconomyConfig)


class HotkeyConfig(_Strict):
    """Phím tắt điều khiển."""

    pause: str = "F8"
    stop: str = "F9"


class BotConfig(_Strict):
    """Cấu hình chung `config/bot.yaml`."""

    emulator: Literal["ldplayer", "mumu"] = "ldplayer"
    ldplayer_dir: str = "C:/LDPlayer/LDPlayer9"
    mumu_dir: str = "C:/Program Files/Netease/MuMuPlayer"
    adb_path: str | None = None
    instances: list[int] = Field(default_factory=lambda: [0])
    layout: str = "auto"
    capture: CaptureConfig = Field(default_factory=CaptureConfig)
    input: InputConfig = Field(default_factory=InputConfig)
    adb: AdbConfig = Field(default_factory=AdbConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    human: HumanConfig = Field(default_factory=HumanConfig)
    session: SessionConfig = Field(default_factory=SessionConfig)
    flow: FlowConfig = Field(default_factory=FlowConfig)
    game: GameConfig = Field(default_factory=GameConfig)
    hotkeys: HotkeyConfig = Field(default_factory=HotkeyConfig)

    @property
    def ldconsole_exe(self) -> Path:
        """Đường dẫn ldconsole.exe."""
        return Path(self.ldplayer_dir) / "ldconsole.exe"

    @property
    def mumu_manager_exe(self) -> Path:
        """Đường dẫn MuMuManager.exe."""
        from tftbot.device.mumu import MANAGER_CANDIDATES, find_executable

        return find_executable(Path(self.mumu_dir), MANAGER_CANDIDATES)

    @property
    def adb_exe(self) -> Path:
        """Đường dẫn adb.exe (mặc định lấy trong thư mục của trình giả lập)."""
        if self.adb_path:
            return Path(self.adb_path)
        if self.emulator == "mumu":
            from tftbot.device.mumu import ADB_CANDIDATES, find_executable

            return find_executable(Path(self.mumu_dir), ADB_CANDIDATES)
        return Path(self.ldplayer_dir) / "adb.exe"


def resolve_path(path: str | Path) -> Path:
    """Đổi đường dẫn tương đối (tính từ gốc dự án) thành tuyệt đối."""
    p = Path(path)
    return p if p.is_absolute() else PROJECT_ROOT / p


def load_yaml(path: str | Path) -> dict:
    """Đọc một file YAML thành dict; file rỗng trả về dict rỗng."""
    p = resolve_path(path)
    if not p.exists():
        raise ConfigError(f"Không tìm thấy file cấu hình: {p}")
    try:
        with p.open(encoding="utf-8") as f:
            data = yaml.safe_load(f)
    except yaml.YAMLError as exc:
        raise ConfigError(f"File {p} sai cú pháp YAML: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"File {p} phải là một bảng khóa: giá trị (mapping).")
    return data


def load_bot_config(path: str | Path = "config/bot.yaml") -> BotConfig:
    """Nạp `bot.yaml` và kiểm tra kiểu dữ liệu."""
    data = load_yaml(path)
    try:
        return BotConfig.model_validate(data)
    except ValidationError as exc:
        lines = [f"Cấu hình {path} không hợp lệ:"]
        for err in exc.errors():
            loc = ".".join(str(x) for x in err["loc"])
            lines.append(f"  - {loc}: {err['msg']}")
        raise ConfigError("\n".join(lines)) from exc
