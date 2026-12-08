"""Nhận ra màn hình hiện tại (sảnh, tìm trận, chấp nhận...) từ ảnh chụp.

Mỗi màn hình khai báo trong layout, mục `screens`:

    screens:
      accept:
        template: buttons/accept.png       # hoặc danh sách nhiều ảnh mẫu
        roi: [0.35, 0.60, 0.30, 0.20]       # vùng tìm kiếm
        threshold: 0.85                     # tùy chọn, mặc định match_threshold
        priority: 10                        # tùy chọn, số lớn được ưu tiên khi trùng
      carousel:                             # nhiều template, mỗi cái một vùng riêng
        template:
          - {template: screens/a.png, roi: [0.88, 0.80, 0.12, 0.20]}
          - screens/b.png                   # không ghi roi thì dùng roi chung bên dưới
        roi: [0.0, 0.0, 0.15, 0.15]

Màn hình nào có ảnh mẫu khớp vượt ngưỡng với điểm cao nhất (xét `priority` trước) thắng.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum

import numpy as np

from tftbot.utils.config_loader import ConfigError
from tftbot.vision.layout import Layout, is_rect
from tftbot.vision.matcher import Match, TemplateMatcher

log = logging.getLogger(__name__)


class Screen(str, Enum):
    """Các màn hình bot cần phân biệt."""

    LOBBY = "lobby"            # sảnh chính, có nút Chơi
    MODE_PICK = "mode_pick"    # bảng thẻ chế độ (Normal/Ranked...) hiện sau khi bấm Chơi
    MODE_SELECT = "mode_select"  # chọn chế độ, có nút Tìm trận
    QUEUE = "queue"            # đang tìm trận
    ACCEPT = "accept"          # popup Chấp nhận
    LOADING = "loading"        # màn hình tải trận
    CAROUSEL = "carousel"      # vòng chọn tướng chung
    PLANNING = "planning"      # giai đoạn chuẩn bị (shop mở)
    COMBAT = "combat"          # đang giao tranh
    AUGMENT = "augment"        # chọn lõi
    ITEM_PICK = "item_pick"    # bảng "Choose One" chọn 1 trong 3 món đồ (từ lõi/đe đồ), trận vẫn chạy
    GAME_OVER = "game_over"    # hết trận (bảng xếp hạng, nút Thoát)
    POST_GAME = "post_game"    # sau trận (nút Chơi lại)
    POPUP = "popup"            # popup chặn (thông báo, sự kiện...) cần đóng
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ScreenRule:
    """Luật nhận ra một màn hình."""

    screen: Screen
    templates: tuple[tuple[str, list[float] | None], ...]  # (tên template, roi riêng hoặc None)
    roi: list[float]
    threshold: float
    priority: int = 0


@dataclass
class Detection:
    """Kết quả nhận diện."""

    screen: Screen
    score: float = 0.0
    match: Match | None = None
    scores: dict[str, float] = field(default_factory=dict)


def parse_rules(layout: Layout) -> list[ScreenRule]:
    """Đọc mục `screens` của layout thành danh sách luật. Bỏ qua tên không thuộc `Screen`."""
    default_thr = float(layout.data.get("match_threshold", 0.82))
    rules: list[ScreenRule] = []
    for name, spec in (layout.data.get("screens") or {}).items():
        try:
            screen = Screen(name)
        except ValueError:
            log.warning("Bỏ qua màn hình lạ '%s' trong layout", name)
            continue
        if not isinstance(spec, dict) or "template" not in spec or not is_rect(spec.get("roi")):
            raise ConfigError(f"screens.{name} cần có 'template' và 'roi' [x, y, w, h]")
        tpl = spec["template"]
        items = tpl if isinstance(tpl, list) else [tpl]
        templates: list[tuple[str, list[float] | None]] = []
        for item in items:
            # Mỗi template có thể có vùng riêng: {template: ..., roi: [...]}; mặc định dùng roi chung.
            if isinstance(item, dict):
                if "template" not in item or not is_rect(item.get("roi")):
                    raise ConfigError(f"screens.{name}: mục template dạng dict cần 'template' và 'roi'")
                templates.append((str(item["template"]), item["roi"]))
            else:
                templates.append((str(item), None))
        rules.append(
            ScreenRule(screen, tuple(templates), spec["roi"], float(spec.get("threshold", default_thr)), int(spec.get("priority", 0)))
        )
    return rules


class ScreenDetector:
    """Nhận diện màn hình bằng các luật trong layout."""

    def __init__(self, layout: Layout, matcher: TemplateMatcher | None = None) -> None:
        self.layout = layout
        self.matcher = matcher or TemplateMatcher()
        self.rules = parse_rules(layout)

    def detect(self, screen: np.ndarray) -> Detection:
        """Trả về màn hình khớp tốt nhất, hoặc UNKNOWN."""
        best: tuple[int, float, ScreenRule, Match] | None = None
        scores: dict[str, float] = {}
        for rule in self.rules:
            for tpl, own_roi in rule.templates:
                roi = self.layout.ratio_to_rect(own_roi or rule.roi)
                m = self.matcher.match(screen, tpl, roi, self.layout.scale)
                if m is None:
                    continue
                key = rule.screen.value
                scores[key] = max(scores.get(key, 0.0), m.score)
                if m.score < rule.threshold:
                    continue
                cand = (rule.priority, m.score, rule, m)
                if best is None or cand[:2] > best[:2]:
                    best = cand
        if best is None:
            return Detection(Screen.UNKNOWN, scores=scores)
        _, score, rule, m = best
        return Detection(rule.screen, score, m, scores)
