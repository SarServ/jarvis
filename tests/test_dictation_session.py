"""Tests for the dictation session state helpers and hotkey wrapper (WS7)."""

import os
from unittest.mock import MagicMock, patch

import pytest

from jarvis.modules import dictation as dmod


@pytest.fixture
def runtime_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    return tmp_path


class TestPidState:
    def test_no_pid_file(self, runtime_dir):
        assert dmod.read_dictation_pid() is None
        assert dmod.is_dictation_running() is False

    def test_own_pid_is_alive(self, runtime_dir):
        dmod._pid_file().write_text(str(os.getpid()))
        assert dmod.read_dictation_pid() == os.getpid()
        assert dmod.is_dictation_running() is True

    def test_stale_pid_is_cleaned(self, runtime_dir):
        dmod._pid_file().write_text("999999999")  # заведомо мёртвый
        assert dmod.read_dictation_pid() is None
        assert not dmod._pid_file().exists()

    def test_garbage_pid_file(self, runtime_dir):
        dmod._pid_file().write_text("not-a-pid")
        assert dmod.read_dictation_pid() is None


class TestStopDictation:
    def test_stop_returns_false_when_not_running(self, runtime_dir):
        assert dmod.stop_dictation() is False

    def test_stop_sends_sigterm(self, runtime_dir, monkeypatch):
        monkeypatch.setattr(dmod, "read_dictation_pid", lambda: 12345)
        monkeypatch.setattr(dmod, "_pid_alive", lambda pid: False)
        sent = {}
        monkeypatch.setattr(
            dmod.os, "kill", lambda pid, sig: sent.update(pid=pid, sig=sig)
        )
        assert dmod.stop_dictation(wait=0.2) is True
        assert sent == {"pid": 12345, "sig": dmod.signal.SIGTERM}

    def test_stop_sigterm_error_returns_false(self, monkeypatch):
        monkeypatch.setattr(dmod, "read_dictation_pid", lambda: 12345)

        def boom(pid, sig):
            raise OSError

        monkeypatch.setattr(dmod.os, "kill", boom)
        assert dmod.stop_dictation(wait=0.1) is False


class TestNotify:
    def test_notify_runs_notify_send(self):
        with patch("subprocess.run") as mock_run:
            dmod._notify("Заголовок", "Текст")
            args, _ = mock_run.call_args
            assert args[0][0] == "notify-send"
            assert "Заголовок" in args[0]

    def test_notify_silent_on_error(self):
        with patch("subprocess.run", side_effect=FileNotFoundError):
            dmod._notify("T", "M")  # не должно бросить исключение


class TestRunDictationSession:
    def test_session_runs_loop_and_cleans_pid(self, runtime_dir, monkeypatch):
        monkeypatch.setattr(dmod, "dictation_loop", lambda stt, **kw: "привет")
        res = dmod.run_dictation_session(MagicMock(), use_notifications=False)
        assert res == "привет"
        assert not dmod._pid_file().exists()  # pid-файл убран в finally

    def test_session_sends_notifications(self, runtime_dir, monkeypatch):
        monkeypatch.setattr(dmod, "dictation_loop", lambda stt, **kw: "")
        notify = MagicMock()
        monkeypatch.setattr(dmod, "_notify", notify)
        dmod.run_dictation_session(MagicMock())
        assert notify.call_count == 2  # старт + стоп

    def test_session_sigterm_sets_stop_event(self, runtime_dir, monkeypatch):
        seen = {}

        def fake_loop(stt, on_text=None, stop_phrase_check=None, stop_event=None):
            os.kill(os.getpid(), dmod.signal.SIGTERM)
            seen["stop"] = stop_event()
            return "ok"

        monkeypatch.setattr(dmod, "dictation_loop", fake_loop)
        res = dmod.run_dictation_session(MagicMock(), use_notifications=False)
        assert seen["stop"] is True
        assert res == "ok"

    def test_session_restores_sigterm_handler(self, runtime_dir, monkeypatch):
        import signal

        before = signal.getsignal(signal.SIGTERM)
        monkeypatch.setattr(dmod, "dictation_loop", lambda stt, **kw: "")
        dmod.run_dictation_session(MagicMock(), use_notifications=False)
        assert signal.getsignal(signal.SIGTERM) is before
