"""Tiện ích dùng chung cho test: runner giả thay cho adb/ldconsole thật."""

from __future__ import annotations

from typing import Callable, Sequence

import pytest


class FakeRunner:
    """Runner giả: ghi lại mọi lệnh, trả output theo hàm `responder`."""

    def __init__(self, responder: Callable[[list[str]], bytes] | None = None) -> None:
        self.calls: list[list[str]] = []
        self.responder = responder or (lambda args: b"")

    def __call__(self, args: Sequence[str], timeout: float) -> bytes:
        self.calls.append(list(args))
        return self.responder(list(args))


@pytest.fixture
def fake_runner() -> FakeRunner:
    """Runner giả trả output rỗng."""
    return FakeRunner()
