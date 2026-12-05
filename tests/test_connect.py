"""Test chọn instance theo cấu hình."""

import pytest

from tftbot.device.connect import pick_instances
from tftbot.device.ldplayer import Instance
from tftbot.device.runner import CommandError

ALL = [Instance(0, "a", True, 1), Instance(1, "b", False, -1), Instance(2, "c", True, 2)]


def test_empty_means_all_running():
    assert [i.index for i in pick_instances(ALL, [])] == [0, 2]


def test_explicit_indices():
    assert [i.index for i in pick_instances(ALL, [2, 1])] == [2, 1]


def test_unknown_index():
    with pytest.raises(CommandError):
        pick_instances(ALL, [5])
