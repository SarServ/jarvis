"""Interface tests for platform adapters (KDE Plasma only).

JARVIS supports KDE Plasma (KWin) exclusively; every other DE falls back to
the base adapter stubs. These tests pin the adapter contract.
"""

from __future__ import annotations

import importlib
import inspect

import pytest

ADAPTERS = ["kde"]

_CLASSES = {"kde": "KDEAdapter"}

MANDATORY_METHODS = [
    "workspace_switch",
    "workspace_next",
    "workspace_prev",
    "window_close",
    "window_fullscreen",
    "window_minimize",
    "window_maximize",
    "window_floating",
    "window_next",
    "window_prev",
    "screenshot_screen",
    "screenshot_area",
    "screenshot_window",
    "volume_up",
    "volume_down",
    "volume_mute",
    "volume_unmute",
    "lock_screen",
]

INHERITED_METHODS = [
    "system_reboot",
    "system_shutdown",
    "notify",
    "input_text",
    "get_terminal",
    "get_file_manager",
    "get_task_manager",
]


def _get_adapter(name: str):
    module = importlib.import_module(f"jarvis.adapters.{name}")
    return getattr(module, _CLASSES[name])()


def _call(adapter, method: str):
    """Вызывает метод, выводя аргументы из сигнатуры (int -> 1, иначе 'test')."""
    func = getattr(adapter, method)
    args = []
    for param in inspect.signature(func).parameters.values():
        if param.default is not inspect.Parameter.empty:
            continue
        args.append(1 if param.annotation is int else "test")
    return func(*args)


class TestAdapterInterface:
    @pytest.mark.parametrize("adapter_name", ADAPTERS)
    @pytest.mark.parametrize("method", MANDATORY_METHODS)
    def test_mandatory_method_exists(self, adapter_name, method):
        adapter = _get_adapter(adapter_name)
        assert hasattr(adapter, method)
        assert callable(getattr(adapter, method))

    @pytest.mark.parametrize("adapter_name", ADAPTERS)
    @pytest.mark.parametrize("method", MANDATORY_METHODS)
    def test_mandatory_method_returns_str(self, adapter_name, method):
        assert isinstance(_call(_get_adapter(adapter_name), method), str)

    @pytest.mark.parametrize("adapter_name", ADAPTERS)
    @pytest.mark.parametrize("method", INHERITED_METHODS)
    def test_inherited_method_exists(self, adapter_name, method):
        adapter = _get_adapter(adapter_name)
        assert hasattr(adapter, method)
        assert callable(getattr(adapter, method))

    @pytest.mark.parametrize("adapter_name", ADAPTERS)
    @pytest.mark.parametrize("method", INHERITED_METHODS)
    def test_inherited_method_returns_str(self, adapter_name, method):
        assert isinstance(_call(_get_adapter(adapter_name), method), str)

    @pytest.mark.parametrize("adapter_name", ADAPTERS)
    def test_adapter_has_name(self, adapter_name):
        assert _get_adapter(adapter_name).name == adapter_name


class TestKDECommands:
    def test_notify_uses_notify_send(self):
        assert "notify-send" in _get_adapter("kde").notify("Hello", "World")

    def test_input_text_uses_ydotool_or_xdotool(self):
        res = _get_adapter("kde").input_text("hello")
        assert ("ydotool" in res) or ("xdotool" in res)

    def test_system_reboot(self):
        assert _get_adapter("kde").system_reboot() in ("reboot", "restart")

    def test_system_shutdown(self):
        assert _get_adapter("kde").system_shutdown() in ("poweroff", "shutdown")

    def test_screenshot_path_is_resolved_per_call(self):
        import datetime
        import re

        res = _get_adapter("kde").screenshot_screen()
        # Никаких shell-подстановок и литеральных "~/" — путь решается на месте.
        assert "$(date" not in res
        assert not re.search(r"(^|\s)~/", res)
        if any(
            tool in res
            for tool in ("scrot", "grim ", "gnome-screenshot", "screencapture")
        ):
            assert datetime.datetime.now().strftime("%Y%m%d") in res


class TestKDERegression:
    @pytest.mark.parametrize(
        "which_map,expected_prefix",
        [
            ({"qdbus": "/usr/bin/qdbus"}, "qdbus "),
            ({"qdbus6": "/usr/bin/qdbus6"}, "qdbus6 "),
            ({"qdbus-qt6": "/usr/bin/qdbus-qt6"}, "qdbus-qt6 "),
            ({}, "qdbus "),
        ],
    )
    def test_kde_qdbus_fallback(self, monkeypatch, which_map, expected_prefix):
        monkeypatch.setattr(
            "jarvis.adapters.kde.shutil.which",
            lambda cmd: which_map.get(cmd),
        )
        res = _get_adapter("kde").workspace_switch(2)
        assert res.startswith(expected_prefix)

    def test_window_floating_kde_no_false_echo(self):
        res = _get_adapter("kde").window_floating()
        assert "echo" not in res
        assert res == "false"
