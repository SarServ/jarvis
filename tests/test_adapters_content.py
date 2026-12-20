"""Content tests: exact command strings for the KDE adapter and base fallbacks.

JARVIS is KDE Plasma-only, so only the KDE adapter and the BaseAdapter
defaults are pinned here.
"""

from __future__ import annotations

import shutil

import pytest

from jarvis.adapters.base import BaseAdapter
from jarvis.adapters.kde import KDEAdapter


def _qdbus() -> str:
    for cmd in ("qdbus", "qdbus6", "qdbus-qt6"):
        if shutil.which(cmd):
            return cmd
    return "qdbus"


QDBUS = _qdbus()


def _normalize(cmd: str) -> str:
    return " ".join(cmd.split())


KDE_CASES = [
    (
        "workspace_switch",
        {"number": 3},
        f"{QDBUS} org.kde.KWin /KWin setCurrentDesktop 3",
    ),
    ("workspace_next", {}, f"{QDBUS} org.kde.KWin /KWin nextDesktop"),
    ("workspace_prev", {}, f"{QDBUS} org.kde.KWin /KWin previousDesktop"),
    ("window_close", {}, f"{QDBUS} org.kde.KWin /KWin killWindow"),
    (
        "window_fullscreen",
        {},
        f"{QDBUS} org.kde.kglobalaccel /component/kwin invokeShortcut 'Window Fullscreen'",
    ),
    (
        "window_minimize",
        {},
        f"{QDBUS} org.kde.kglobalaccel /component/kwin invokeShortcut 'Window Minimize'",
    ),
    (
        "window_maximize",
        {},
        f"{QDBUS} org.kde.kglobalaccel /component/kwin invokeShortcut 'Window Maximize'",
    ),
    ("window_floating", {}, "false"),
    (
        "window_next",
        {},
        f"{QDBUS} org.kde.kglobalaccel /component/kwin invokeShortcut 'Walk Through Windows'",
    ),
    (
        "window_prev",
        {},
        f"{QDBUS} org.kde.kglobalaccel /component/kwin invokeShortcut 'Walk Through Windows (Reverse)'",
    ),
    ("screenshot_screen", {}, "spectacle -f -b -n"),
    ("screenshot_area", {}, "spectacle -r -b -n"),
    ("screenshot_window", {}, "spectacle -a -b -n"),
    ("volume_up", {}, "pactl set-sink-volume @DEFAULT_SINK@ +5%"),
    ("volume_down", {}, "pactl set-sink-volume @DEFAULT_SINK@ -5%"),
    ("volume_mute", {}, "pactl set-sink-mute @DEFAULT_SINK@ toggle"),
    ("volume_unmute", {}, "pactl set-sink-mute @DEFAULT_SINK@ 0"),
    ("lock_screen", {}, "loginctl lock-session"),
    ("system_reboot", {}, "reboot"),
    ("system_shutdown", {}, "poweroff"),
    (
        "notify",
        {"title": "Hello", "message": "World"},
        "notify-send -u normal 'Hello' 'World'",
    ),
    ("get_terminal", {}, "konsole"),
    ("get_file_manager", {}, "dolphin"),
    ("get_task_manager", {}, "plasma-systemmonitor"),
]


@pytest.mark.parametrize("method,kwargs,expected", KDE_CASES)
def test_kde_command(method, kwargs, expected):
    result = getattr(KDEAdapter(), method)(**kwargs)
    assert result
    assert _normalize(result) == _normalize(expected)


def test_kde_input_text_wayland_uses_ydotool(monkeypatch):
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    assert KDEAdapter().input_text("hello") == "ydotool type 'hello'"


def test_kde_input_text_x11_uses_xdotool(monkeypatch):
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert KDEAdapter().input_text("hello") == "xdotool type 'hello'"


class _MinimalAdapter(BaseAdapter):
    """Минимальная конкретная реализация BaseAdapter для проверки дефолтов."""

    def __init__(self):
        super().__init__()
        self.name = "minimal"

    def workspace_switch(self, number: int) -> str:
        return ""

    def workspace_next(self) -> str:
        return ""

    def workspace_prev(self) -> str:
        return ""

    def window_close(self) -> str:
        return ""

    def window_fullscreen(self) -> str:
        return ""

    def window_minimize(self) -> str:
        return ""

    def window_maximize(self) -> str:
        return ""

    def window_floating(self) -> str:
        return ""

    def window_next(self) -> str:
        return ""

    def window_prev(self) -> str:
        return ""

    def screenshot_screen(self) -> str:
        return ""

    def screenshot_area(self) -> str:
        return ""

    def screenshot_window(self) -> str:
        return ""

    def volume_up(self, amount: int = 5) -> str:
        return ""

    def volume_down(self, amount: int = 5) -> str:
        return ""

    def volume_mute(self) -> str:
        return ""

    def volume_unmute(self) -> str:
        return ""

    def lock_screen(self) -> str:
        return ""


class TestBaseAdapterFallback:
    def test_notify_default(self):
        assert _MinimalAdapter().notify("Test", "Message") == (
            "notify-send 'Test' 'Message'"
        )

    def test_notify_escapes_quotes(self):
        assert _MinimalAdapter().notify("it's", "test's") == (
            "notify-send 'it'\\''s' 'test'\\''s'"
        )

    def test_input_text_x11(self, monkeypatch):
        monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
        assert _MinimalAdapter().input_text("hello") == "xdotool type 'hello'"

    def test_input_text_wayland_ydotool(self, monkeypatch):
        monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
        assert _MinimalAdapter().input_text("hello") == "ydotool type 'hello'"

    def test_system_reboot(self):
        assert _MinimalAdapter().system_reboot() == "reboot"

    def test_system_shutdown(self):
        assert _MinimalAdapter().system_shutdown() == "poweroff"

    def test_get_terminal(self):
        assert _MinimalAdapter().get_terminal() == "xterm"

    def test_get_file_manager(self):
        assert _MinimalAdapter().get_file_manager() == "xdg-open ~"

    def test_get_task_manager(self):
        assert _MinimalAdapter().get_task_manager() == "xterm -e htop"
