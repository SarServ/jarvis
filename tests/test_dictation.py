"""
Tests for jarvis/modules/dictation.py (BACKEND-BUG-6).
"""

from unittest.mock import MagicMock, patch

from jarvis.modules.dictation import (
    _is_ignored_phrase,
    _normalize_phrase,
    _paste_via_clipboard,
    _strip_ignored_prefix,
    _type_text,
    dictation_loop,
)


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


class TestClipboardPaste:
    """Вставка Unicode через буфер обмена (кириллица ломалась в ydotool type)."""

    def _fake_which(self, available):
        def _which(name):
            return f"/usr/bin/{name}" if name in available else None

        return _which

    def test_type_text_pastes_unicode_via_clipboard(self, monkeypatch):
        monkeypatch.setattr(
            "jarvis.modules.dictation.shutil.which",
            self._fake_which({"wl-copy", "wl-paste", "ydotool"}),
        )
        monkeypatch.setattr(
            "jarvis.modules.dictation._ensure_ydotoold", lambda *a, **k: True
        )
        monkeypatch.setattr("jarvis.modules.dictation.time.sleep", lambda *a: None)
        calls = []

        def fake_run(args, *a, **k):
            calls.append((args, k))
            return MagicMock(returncode=0, stderr="", stdout="")

        with patch("subprocess.run", side_effect=fake_run):
            assert _type_text("Привет, мир") is True

        # Текст положен в буфер обмена (wl-copy читает его из stdin).
        assert any(
            args[0] == "wl-copy" and kw.get("input") == "Привет, мир"
            for args, kw in calls
        )
        # И отправлен Ctrl+V через ydotool key (29=Ctrl, 47=V).
        assert any(
            args[0] == "ydotool"
            and args[1] == "key"
            and "29:1" in args
            and "47:1" in args
            for args, kw in calls
        )
        # wl-copy форкает ребёнка и держит PIPE — capture_output недопустим.
        assert all(
            not kw.get("capture_output") for args, kw in calls if args[0] == "wl-copy"
        )

    def test_paste_via_clipboard_false_without_wl_copy(self, monkeypatch):
        monkeypatch.setattr(
            "jarvis.modules.dictation.shutil.which", self._fake_which({"ydotool"})
        )
        assert _paste_via_clipboard("Привет", {}) is False

    def test_paste_via_clipboard_false_without_ydotoold(self, monkeypatch):
        monkeypatch.setattr(
            "jarvis.modules.dictation.shutil.which",
            self._fake_which({"wl-copy", "ydotool"}),
        )
        monkeypatch.setattr(
            "jarvis.modules.dictation._ensure_ydotoold", lambda *a, **k: False
        )
        assert _paste_via_clipboard("Привет", {}) is False


class TestIgnoredPhrases:
    """Фильтр эха собственной озвучки JARVIS в диктовке."""

    def test_normalize_phrase(self):
        assert _normalize_phrase("Привет, мир!") == "привет мир"
        assert _normalize_phrase("  Хорошо,   Хорошо. ") == "хорошо хорошо"
        assert _normalize_phrase("") == ""
        assert _normalize_phrase("...") == ""

    def test_is_ignored_phrase_matches_echo(self):
        phrases = ["Включаю режим диктовки. Говорите текст."]
        assert _is_ignored_phrase("Диктовки. Говорите текст.", phrases) is True
        assert (
            _is_ignored_phrase("Включаю режим диктовки, говорите текст", phrases)
            is True
        )

    def test_is_ignored_phrase_rejects_real_speech(self):
        phrases = ["Включаю режим диктовки. Говорите текст."]
        assert _is_ignored_phrase("найди расписание поездов", phrases) is False

    def test_is_ignored_phrase_no_phrases(self):
        assert _is_ignored_phrase("что угодно", None) is False
        assert _is_ignored_phrase("что угодно", []) is False

    def test_strip_ignored_prefix_keeps_real_speech(self):
        phrases = ["Включаю режим диктовки. Говорите текст."]
        merged = (
            "Диктовки. Говорите текст. Так. Надо будет создать себе "
            "напоминание на Расписание поездов Саратов — Иваново."
        )
        assert _strip_ignored_prefix(merged, phrases) == (
            "Так. Надо будет создать себе напоминание на Расписание "
            "поездов Саратов — Иваново."
        )

    def test_strip_ignored_prefix_whole_echo_returns_empty(self):
        phrases = ["Включаю режим диктовки. Говорите текст."]
        assert (
            _strip_ignored_prefix("Включаю режим диктовки. Говорите текст.", phrases)
            == ""
        )

    def test_strip_ignored_prefix_no_match_unchanged(self):
        phrases = ["Включаю режим диктовки. Говорите текст."]
        text = "найди расписание поездов"
        assert _strip_ignored_prefix(text, phrases) == text
        assert _strip_ignored_prefix(text, None) == text
        assert _strip_ignored_prefix(text, []) == text

    def test_strip_ignored_prefix_single_word_not_echo(self):
        """Одно совпавшее слово — не повод резать текст."""
        phrases = ["Включаю режим диктовки. Говорите текст."]
        text = "текст письма поменяй"
        assert _strip_ignored_prefix(text, phrases) == text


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
