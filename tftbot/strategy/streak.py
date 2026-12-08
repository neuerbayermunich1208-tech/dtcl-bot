"""Theo dõi chuỗi thắng/thua từ số máu (M5).

Người chơi giỏi đổi nhịp lên cấp theo chuỗi: đang chuỗi thắng thì lên cấp sớm (cấp 6 ở 3-1) để giữ
chuỗi; đang chuỗi thua thì giữ vàng, không roll phí trước cửa sổ roll (trừ khi máu thấp).

Bot không đọc được ô kết quả từng vòng, nên suy ra từ máu: máu đọc được ở vòng sau thấp hơn vòng
trước thì vòng trước là thua, bằng thì thắng. Chỉ tính vòng đánh người (giai đoạn 2 trở đi, trừ vòng
đi chợ x-4 và vòng quái x-7); thiếu số máu của vòng liền trước thì đếm chuỗi lại từ 0.
"""

from __future__ import annotations

from dataclasses import dataclass, field

Round = tuple[int, int]


def is_pvp(rnd: Round) -> bool:
    """Vòng đánh với người chơi khác."""
    return rnd[0] >= 2 and rnd[1] not in (4, 7)


def next_round(rnd: Round) -> Round:
    stage, n = rnd
    last = 4 if stage == 1 else 7
    return (stage + 1, 1) if n >= last else (stage, n + 1)


@dataclass
class StreakTracker:
    streak: int = 0  # > 0: số trận thắng liên tiếp, < 0: số trận thua liên tiếp
    hp_at: dict[Round, int] = field(default_factory=dict)  # máu đầu tiên đọc được trong mỗi vòng

    def reset(self) -> None:
        self.streak = 0
        self.hp_at.clear()

    def observe(self, rnd: Round | None, hp: int | None) -> str | None:
        """Ghi máu đã xác nhận của vòng `rnd`. Trả về 'win'/'loss' khi vừa biết kết quả vòng trước."""
        if rnd is None or hp is None or rnd in self.hp_at:
            return None
        self.hp_at[rnd] = hp
        prev = next((r for r in self.hp_at if next_round(r) == rnd), None)
        if prev is None:
            # Thiếu số máu vòng liền trước: các vòng bị sót có thể đã đảo chuỗi, nên bắt đầu đếm lại.
            self.streak = 0
            return None
        if not is_pvp(prev):
            return None
        result = "loss" if hp < self.hp_at[prev] else "win"
        if result == "win":
            self.streak = self.streak + 1 if self.streak > 0 else 1
        else:
            self.streak = self.streak - 1 if self.streak < 0 else -1
        return result

    @property
    def text(self) -> str:
        if self.streak > 0:
            return f"chuỗi thắng {self.streak}"
        if self.streak < 0:
            return f"chuỗi thua {-self.streak}"
        return "chưa có chuỗi"
