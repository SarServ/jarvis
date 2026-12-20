import pytest

from .conftest import skip_if_not_de


pytestmark = [
    pytest.mark.integration,
    pytest.mark.x11,
]


@skip_if_not_de("kde")
class TestKDEVolume:
    def test_volume_up(self, run_cmd):
        result = run_cmd("pactl set-sink-volume @DEFAULT_SINK@ +5%")
        assert result.returncode == 0

    def test_volume_down(self, run_cmd):
        result = run_cmd("pactl set-sink-volume @DEFAULT_SINK@ -5%")
        assert result.returncode == 0

    def test_volume_mute(self, run_cmd):
        result = run_cmd("pactl set-sink-mute @DEFAULT_SINK@ toggle")
        assert result.returncode == 0
