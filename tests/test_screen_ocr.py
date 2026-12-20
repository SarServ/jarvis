"""Tests for jarvis/modules/screen_ocr.py (OCR via tesseract CLI)."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock, patch

from jarvis.modules.commands import CommandExecutor
from jarvis.modules import screen_ocr


class TestCaptureCommand:
    def test_spectacle_full(self):
        with patch.object(
            screen_ocr.shutil, "which", side_effect=lambda c: "/usr/bin/spectacle"
        ):
            cmd = screen_ocr._capture_command(False, "/tmp/x.png")
        assert cmd == ["spectacle", "-f", "-b", "-n", "-o", "/tmp/x.png"]

    def test_spectacle_area(self):
        with patch.object(
            screen_ocr.shutil, "which", side_effect=lambda c: "/usr/bin/spectacle"
        ):
            cmd = screen_ocr._capture_command(True, "/tmp/x.png")
        assert cmd == ["spectacle", "-r", "-b", "-n", "-o", "/tmp/x.png"]

    def test_scrot_fallback(self):
        with patch.object(
            screen_ocr.shutil,
            "which",
            side_effect=lambda c: "/usr/bin/scrot" if c == "scrot" else None,
        ):
            assert screen_ocr._capture_command(False, "/tmp/x.png") == [
                "scrot",
                "/tmp/x.png",
            ]

    def test_import_fallback(self):
        with patch.object(
            screen_ocr.shutil,
            "which",
            side_effect=lambda c: "/usr/bin/import" if c == "import" else None,
        ):
            assert screen_ocr._capture_command(False, "/tmp/x.png") == [
                "import",
                "-window",
                "root",
                "/tmp/x.png",
            ]

    def test_no_tool(self):
        with patch.object(screen_ocr.shutil, "which", return_value=None):
            assert screen_ocr._capture_command(False, "/tmp/x.png") is None


class TestCaptureScreenPng:
    def test_no_tool_returns_none(self):
        with patch.object(screen_ocr, "_capture_command", return_value=None):
            assert screen_ocr.capture_screen_png() is None

    def test_success_writes_file(self, tmp_path):
        out = tmp_path / "shot.png"

        class _FakeTmp:
            name = str(out)

        def fake_run(cmd, **kwargs):
            Path(cmd[-1]).write_bytes(b"\x89PNG")
            return MagicMock(returncode=0)

        with (
            patch.object(
                screen_ocr.tempfile, "NamedTemporaryFile", return_value=_FakeTmp()
            ),
            patch.object(screen_ocr.shutil, "which", return_value="/usr/bin/spectacle"),
            patch.object(screen_ocr.subprocess, "run", side_effect=fake_run),
        ):
            result = screen_ocr.capture_screen_png()
        assert result == str(out)
        os.unlink(result)

    def test_nonzero_returns_none(self, tmp_path):
        out = tmp_path / "shot.png"
        with (
            patch.object(
                screen_ocr, "_capture_command", return_value=["scrot", str(out)]
            ),
            patch.object(
                screen_ocr.subprocess, "run", return_value=MagicMock(returncode=1)
            ),
        ):
            assert screen_ocr.capture_screen_png() is None


class TestOcrImage:
    def test_missing_tesseract_returns_empty(self):
        with patch.object(screen_ocr.shutil, "which", return_value=None):
            assert screen_ocr.ocr_image("x.png") == ""

    def test_runs_tesseract_and_returns_stdout(self):
        mock = MagicMock(returncode=0, stdout="Привет мир\n".encode("utf-8"))
        with (
            patch.object(
                screen_ocr.shutil, "which", side_effect=lambda c: "/usr/bin/tesseract"
            ),
            patch.object(screen_ocr.subprocess, "run", return_value=mock) as run,
        ):
            text = screen_ocr.ocr_image("x.png", lang="rus")
        assert text == "Привет мир"
        assert run.call_args[0][0] == ["tesseract", "x.png", "stdout", "-l", "rus"]

    def test_uses_default_lang(self):
        mock = MagicMock(returncode=0, stdout=b"")
        with (
            patch.object(screen_ocr.shutil, "which", return_value="/usr/bin/tesseract"),
            patch.object(screen_ocr.subprocess, "run", return_value=mock) as run,
        ):
            screen_ocr.ocr_image("x.png")
        assert run.call_args[0][0][-1] == screen_ocr.DEFAULT_LANG

    def test_nonzero_returns_empty(self):
        mock = MagicMock(returncode=2, stdout=b"")
        with (
            patch.object(screen_ocr.shutil, "which", return_value="/usr/bin/tesseract"),
            patch.object(screen_ocr.subprocess, "run", return_value=mock),
        ):
            assert screen_ocr.ocr_image("x.png") == ""


class TestRecognizeScreen:
    def test_capture_failure_returns_none(self):
        with patch.object(screen_ocr, "capture_screen_png", return_value=None):
            assert screen_ocr.recognize_screen() is None

    def test_capture_then_ocr_and_cleanup(self, tmp_path):
        shot = tmp_path / "shot.png"
        shot.write_bytes(b"x")
        with (
            patch.object(screen_ocr, "capture_screen_png", return_value=str(shot)),
            patch.object(screen_ocr, "ocr_image", return_value="текст"),
        ):
            assert screen_ocr.recognize_screen() == "текст"
        assert not shot.exists()


class TestLimitForSpeech:
    def test_collapses_whitespace(self):
        assert screen_ocr.limit_for_speech("a\n  b\tc") == "a b c"

    def test_truncates_long_text(self):
        out = screen_ocr.limit_for_speech("x" * 100, limit=10)
        assert out == "x" * 10 + "…"


class TestScreenOcrDispatch:
    def _executor(self):
        return CommandExecutor("data/commands.json", "data/apps.json")

    def test_direct_method_formats_text(self):
        ex = self._executor()
        with patch.object(
            screen_ocr, "recognize_screen", return_value="Итого 42 рубля"
        ):
            assert ex._screen_ocr() == "На экране: Итого 42 рубля"

    def test_direct_method_no_text(self):
        ex = self._executor()
        with patch.object(screen_ocr, "recognize_screen", return_value=""):
            assert "не распознан текст" in ex._screen_ocr()

    def test_direct_method_capture_failure(self):
        ex = self._executor()
        with patch.object(screen_ocr, "recognize_screen", return_value=None):
            assert "Не удалось сделать снимок" in ex._screen_ocr()

    def test_dispatch_phrase(self):
        ex = self._executor()
        with patch.object(
            screen_ocr, "recognize_screen", return_value="код 1234"
        ) as mock:
            resp = ex.execute("прочитай текст на экране")
        assert resp == "На экране: код 1234"
        mock.assert_called_once_with(area=False)

    def test_dispatch_area_variant(self):
        ex = self._executor()
        with patch.object(screen_ocr, "recognize_screen", return_value="ок") as mock:
            resp = ex.execute("прочитай текст в области")
        assert "ок" in resp
        mock.assert_called_once_with(area=True)
