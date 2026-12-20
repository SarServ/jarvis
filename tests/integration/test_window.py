import pytest

from .conftest import skip_if_not_de


pytestmark = [
    pytest.mark.integration,
]


@skip_if_not_de("kde")
class TestKDEWindow:
    def test_window_close(self, run_cmd):
        result = run_cmd("qdbus org.kde.KWin /KWin killWindow")
        assert result.returncode == 0

    def test_window_fullscreen(self, run_cmd):
        result = run_cmd(
            "qdbus org.kde.kglobalaccel /component/kwin invokeShortcut 'Window Fullscreen'"
        )
        assert result.returncode == 0

    def test_window_minimize(self, run_cmd):
        result = run_cmd(
            "qdbus org.kde.kglobalaccel /component/kwin invokeShortcut 'Window Minimize'"
        )
        assert result.returncode == 0
