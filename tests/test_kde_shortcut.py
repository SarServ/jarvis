"""Tests for the KDE Plasma global-hotkey helper (WS7)."""

from unittest.mock import MagicMock

from jarvis.modules import kde_shortcut as ksc


def test_desktop_file_has_command_shortcut_keys():
    content = ksc.desktop_file_content("/usr/bin/x -m jarvis.cli dictation --toggle")
    assert "X-KDE-GlobalAccel-CommandShortcut=true" in content
    assert "Actions=Dictation;" in content
    assert "NoDisplay=true" in content
    assert "[Desktop Action Dictation]" in content
    assert "--toggle" in content


def test_dictation_exec_uses_module_invocation():
    cmd = ksc.dictation_exec()
    assert "-m jarvis.cli dictation --toggle" in cmd


def test_install_writes_desktop(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(ksc, "_run", MagicMock())
    set_sc = MagicMock(return_value=True)
    monkeypatch.setattr(ksc, "set_shortcut", set_sc)

    path = ksc.install("Meta+Alt+D")

    assert path.exists()
    assert path.name == ksc.DESKTOP_ID
    assert "X-KDE-GlobalAccel-CommandShortcut=true" in path.read_text()
    set_sc.assert_called_once_with("Meta+Alt+D")


def test_install_without_combo_skips_shortcut(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(ksc, "_run", MagicMock())
    set_sc = MagicMock()
    monkeypatch.setattr(ksc, "set_shortcut", set_sc)

    ksc.install(None)

    set_sc.assert_not_called()


def test_set_shortcut_invokes_kwriteconfig(monkeypatch):
    monkeypatch.setattr(
        ksc.shutil,
        "which",
        lambda c: "/usr/bin/kwriteconfig6" if c == "kwriteconfig6" else None,
    )
    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return MagicMock(returncode=0)

    monkeypatch.setattr(ksc.subprocess, "run", fake_run)

    assert ksc.set_shortcut("Meta+Alt+D") is True
    cmd = captured["cmd"]
    assert cmd[0] == "/usr/bin/kwriteconfig6"
    assert "kglobalshortcutsrc" in cmd
    assert "services" in cmd
    assert ksc.DESKTOP_ID in cmd
    assert cmd[-1] == f"{ksc.APP_NAME}\tMeta+Alt+D"


def test_set_shortcut_without_kwriteconfig(monkeypatch):
    monkeypatch.setattr(ksc.shutil, "which", lambda c: None)
    assert ksc.set_shortcut("Meta+Alt+D") is False


def test_run_returns_none_on_missing_binary(monkeypatch):
    def boom(cmd, **kwargs):
        raise FileNotFoundError

    monkeypatch.setattr(ksc.subprocess, "run", boom)
    assert ksc._run(["nonexistent"]) is None
