"""
Tests for jarvis/modules/dictation.py (BACKEND-BUG-6).
"""

from unittest.mock import MagicMock, patch

from jarvis.modules.dictation import _type_text, dictation_loop


class TestTypeText:
    def test_type_text_returns_true_on_empty(self):
        assert _type_text("") is True
        assert _type_text("   ") is True

    def _fake_which(self, available):
        def _which(name):
            return f"/usr/bin/{name}" if name in available else None

        return _which

    def test_type_text_ydotool_success(self, monkeypatch):
        monkeypatch.setattr(
            "jarvis.modules.dictation.shutil.which", self._fake_which({"ydotool"})
        )
        monkeypatch.setattr(
            "jarvis.modules.dictation._ensure_ydotoold", lambda *a, **k: True
        )
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stderr="")
            assert _type_text("hello") is True

    def test_type_text_falls_back_to_wtype(self, monkeypatch):
        monkeypatch.setattr(
            "jarvis.modules.dictation.shutil.which",
            self._fake_which({"ydotool", "wtype"}),
        )
        monkeypatch.setattr(
            "jarvis.modules.dictation._ensure_ydotoold", lambda *a, **k: False
        )

        def fake_run(args, *a, **k):
            return MagicMock(returncode=0 if args[0] == "wtype" else 1, stderr="")

        with patch("subprocess.run", side_effect=fake_run):
            assert _type_text("hello") is True

    def test_type_text_falls_back_to_xdotool(self, monkeypatch):
        monkeypatch.setattr(
            "jarvis.modules.dictation.shutil.which",
            self._fake_which({"ydotool", "wtype", "xdotool"}),
        )
        monkeypatch.setattr(
            "jarvis.modules.dictation._ensure_ydotoold", lambda *a, **k: False
        )

        def fake_run(args, *a, **k):
            return MagicMock(returncode=0 if args[0] == "xdotool" else 1, stderr="")

        with patch("subprocess.run", side_effect=fake_run):
            assert _type_text("hello") is True

    def test_type_text_all_backends_fail(self, monkeypatch):
        monkeypatch.setattr(
            "jarvis.modules.dictation.shutil.which",
            self._fake_which({"ydotool", "wtype", "xdotool"}),
        )
        monkeypatch.setattr(
            "jarvis.modules.dictation._ensure_ydotoold", lambda *a, **k: True
        )
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=1, stderr="err")
            assert _type_text("hello") is False

    def test_type_text_no_backends_available(self, monkeypatch):
        monkeypatch.setattr(
            "jarvis.modules.dictation.shutil.which", self._fake_which(set())
        )
        with patch("subprocess.run") as mock_run:
            assert _type_text("hello") is False
            mock_run.assert_not_called()


class TestDictationLoop:
    def test_dictation_loop_stops_on_stop_event(self):
        mock_stt = MagicMock()
        mock_stt.device_index = 0
        mock_stt.mic_sample_rate = 16000
        mock_stt.mic_channels = 1

        mock_stream = MagicMock()
        mock_stream.is_active.return_value = True

        mock_pa_inst = MagicMock()
        mock_pa_inst.open.return_value = mock_stream
        mock_stt.open_input_stream.return_value = mock_stream

        with (
            patch("pyaudio.PyAudio", return_value=mock_pa_inst),
            patch("jarvis.modules.vad.SileroVAD"),
            patch("jarvis.modules.vad.VADIteratorWrapper"),
        ):
            res = dictation_loop(mock_stt, stop_event=lambda: True)
            assert res == ""
            mock_stream.stop_stream.assert_called_once()
            mock_stream.close.assert_called_once()
            mock_pa_inst.terminate.assert_called_once()

    def test_dictation_loop_isolates_stop_stream_and_close(self):
        mock_stt = MagicMock()
        mock_stream = MagicMock()
        mock_stream.is_active.return_value = True
        mock_stream.stop_stream.side_effect = RuntimeError("stop stream failed")

        mock_pa_inst = MagicMock()
        mock_pa_inst.open.return_value = mock_stream
        mock_stt.open_input_stream.return_value = mock_stream

        with (
            patch("pyaudio.PyAudio", return_value=mock_pa_inst),
            patch("jarvis.modules.vad.SileroVAD"),
            patch("jarvis.modules.vad.VADIteratorWrapper"),
        ):
            res = dictation_loop(mock_stt, stop_event=lambda: True)
            assert res == ""
            mock_stream.close.assert_called_once()
            mock_pa_inst.terminate.assert_called_once()
