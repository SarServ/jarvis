import os
import shlex
import subprocess

import pytest


def detect_de() -> str:
    """KDE Plasma is the only supported DE; anything else is 'unknown'."""
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
    session = os.environ.get("DESKTOP_SESSION", "").lower()
    if "kde" in desktop or "plasma" in desktop or "plasma" in session:
        return "kde"
    try:
        result = subprocess.run(
            ["ps", "aux"], capture_output=True, text=True, timeout=2
        )
        procs = result.stdout.lower()
        if "plasmashell" in procs or "startplasma" in procs or "kwin" in procs:
            return "kde"
    except Exception:
        pass
    return "unknown"


@pytest.fixture
def de_name() -> str:
    return os.environ.get("JARVIS_TEST_DE") or detect_de()


def get_adapter(de: str):
    from jarvis.modules.platform_adapter import get_adapter_class

    return get_adapter_class(de)()


@pytest.fixture
def adapter(de_name: str):
    return get_adapter(de_name)


@pytest.fixture
def run_cmd():
    def _run(cmd: str, timeout: int = 15) -> subprocess.CompletedProcess:
        # Keep the string-in API for caller ergonomics, but execute via argv
        # — no shell=True. Integration tests pass simple commands like
        # "qdbus org.kde.KWin /KWin nextDesktop"; shlex.split is correct here.
        return subprocess.run(
            shlex.split(cmd), capture_output=True, text=True, timeout=timeout
        )

    return _run


def pytest_configure(config):
    config.addinivalue_line("markers", "kde: tests specific to KDE Plasma")
    config.addinivalue_line("markers", "x11: tests that need X11 display")
    config.addinivalue_line("markers", "wayland: tests that need Wayland display")
    config.addinivalue_line(
        "markers", "integration: integration tests that need a real DE/WM"
    )


def skip_if_not_de(de_names):
    if isinstance(de_names, str):
        de_names = [de_names]
    return pytest.mark.skipif(
        not any(
            os.environ.get("JARVIS_TEST_DE") == de or detect_de() == de
            for de in de_names
        ),
        reason=f"requires one of: {', '.join(de_names)}",
    )
