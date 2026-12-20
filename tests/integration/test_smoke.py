import subprocess

import pytest

from .conftest import skip_if_not_de


pytestmark = [
    pytest.mark.integration,
]


@skip_if_not_de("kde")
class TestKDESmoke:
    def test_de_process_running(self):
        result = subprocess.run(
            ["pgrep", "plasmashell"], capture_output=True, text=True
        )
        assert result.returncode == 0, "plasmashell process not found"
        assert result.stdout.strip(), "plasmashell PID is empty"

    def test_ipc_connection(self, run_cmd):
        result = run_cmd("qdbus org.kde.KWin /KWin currentDesktop")
        assert result.returncode == 0
        assert result.stdout.strip(), "empty response from qdbus"

    def test_workspace_switch(self, run_cmd):
        result = run_cmd("qdbus org.kde.KWin /KWin setCurrentDesktop 3")
        assert result.returncode == 0

    def test_notify(self, run_cmd):
        result = run_cmd("notify-send 'test' 'message'")
        assert result.returncode == 0

    def test_terminal_launch(self, run_cmd):
        result = run_cmd("konsole -e true", timeout=10)
        assert result.returncode == 0
