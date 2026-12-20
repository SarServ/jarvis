"""Tests for jarvis.modules.platform_adapter (KDE Plasma only)."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from jarvis.adapters.base import BaseAdapter
from jarvis.adapters.kde import KDEAdapter
from jarvis.modules import platform_adapter as pa


class TestDetectOS:
    def test_linux(self):
        with patch(
            "jarvis.modules.platform_adapter.platform.system", return_value="Linux"
        ):
            assert pa.detect_os() == "linux"

    def test_macos(self):
        with patch(
            "jarvis.modules.platform_adapter.platform.system", return_value="Darwin"
        ):
            assert pa.detect_os() == "macos"

    def test_windows(self):
        with patch(
            "jarvis.modules.platform_adapter.platform.system", return_value="Windows"
        ):
            assert pa.detect_os() == "windows"

    def test_unknown(self):
        with patch(
            "jarvis.modules.platform_adapter.platform.system", return_value="Plan9"
        ):
            assert pa.detect_os() == "unknown"


class TestGetAdapterClass:
    def test_kde(self):
        assert pa.get_adapter_class("kde") is KDEAdapter

    def test_unknown_de_returns_base_subclass(self):
        cls = pa.get_adapter_class("openbox")
        assert issubclass(cls, BaseAdapter)


class TestDetectDeProcessList:
    @pytest.mark.parametrize(
        "processes,expected",
        [
            (["plasmashell", "kwin_x11"], "kde"),
            (["kwin_wayland"], "kde"),
            (["startplasma-x11"], "kde"),
            (["bash", "vim", "tmux"], "unknown"),
            ([], "unknown"),
        ],
    )
    def test_process_list(self, processes, expected):
        assert pa.detect_de(actual_processes=processes) == expected


class TestDetectDeFallbackChain:
    def test_env_xdg_current_desktop_kde(self, monkeypatch):
        with patch.object(pa, "detect_os", return_value="linux"):
            monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
            monkeypatch.setenv("DESKTOP_SESSION", "plasma")
            assert pa.detect_de() == "kde"

    def test_env_ignores_non_kde(self, monkeypatch):
        with patch.object(pa, "detect_os", return_value="linux"):
            monkeypatch.setenv("XDG_CURRENT_DESKTOP", "sway")
            monkeypatch.delenv("DESKTOP_SESSION", raising=False)
            with patch.object(pa, "_detect_de_from_session", return_value=None):
                with patch.object(
                    pa, "_detect_de_from_process_list", return_value=None
                ):
                    assert pa.detect_de() == "unknown"

    def test_falls_through_to_ps_when_env_empty(self, monkeypatch):
        with patch.object(pa, "detect_os", return_value="linux"):
            for var in ("XDG_CURRENT_DESKTOP", "DESKTOP_SESSION"):
                monkeypatch.delenv(var, raising=False)
            with patch.object(pa, "_detect_de_from_session", return_value=None):
                with patch.object(
                    pa, "_detect_de_from_process_list", return_value="kde"
                ):
                    assert pa.detect_de() == "kde"

    def test_non_linux_is_unknown(self):
        with patch.object(pa, "detect_os", return_value="macos"):
            assert pa.detect_de() == "unknown"
