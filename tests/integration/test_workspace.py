import pytest

from .conftest import skip_if_not_de


pytestmark = [
    pytest.mark.integration,
]


@skip_if_not_de("kde")
class TestKDEWorkspace:
    def test_switch_to_1_then_2(self, run_cmd):
        assert run_cmd("qdbus org.kde.KWin /KWin setCurrentDesktop 1").returncode == 0
        assert run_cmd("qdbus org.kde.KWin /KWin setCurrentDesktop 2").returncode == 0

    def test_next_and_prev(self, run_cmd):
        assert run_cmd("qdbus org.kde.KWin /KWin nextDesktop").returncode == 0
        assert run_cmd("qdbus org.kde.KWin /KWin previousDesktop").returncode == 0

    def test_cycle_through_workspaces(self, run_cmd):
        for w in range(1, 6):
            result = run_cmd(f"qdbus org.kde.KWin /KWin setCurrentDesktop {w}")
            assert result.returncode == 0, f"failed to switch to workspace {w}"
