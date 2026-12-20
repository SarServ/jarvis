def test_is_newer():
    from jarvis.cli import _is_newer

    assert _is_newer("v2.8.0", "2.7.0") is True
    assert _is_newer("2.7.0", "2.7.0") is False
    assert _is_newer("v2.6.2", "2.7.0") is False
    assert _is_newer("v2.10.0", "2.9.0") is True  # числовое, не строковое
    assert _is_newer("мусор", "2.7.0") is False


class _Args:
    """Заглушка argparse.Namespace для cmd_dictation."""


def test_cmd_dictation_status_not_running(monkeypatch, capsys):
    from jarvis.cli import cmd_dictation
    from jarvis.modules import dictation as dmod

    monkeypatch.setattr(dmod, "read_dictation_pid", lambda: None)
    args = _Args()
    args.status = True
    cmd_dictation(args)
    assert "не запущена" in capsys.readouterr().out


def test_cmd_dictation_status_running(monkeypatch, capsys):
    from jarvis.cli import cmd_dictation
    from jarvis.modules import dictation as dmod

    monkeypatch.setattr(dmod, "read_dictation_pid", lambda: 4242)
    args = _Args()
    args.status = True
    cmd_dictation(args)
    assert "активна" in capsys.readouterr().out


def test_cmd_dictation_stop(monkeypatch, capsys):
    from jarvis.cli import cmd_dictation
    from jarvis.modules import dictation as dmod

    monkeypatch.setattr(dmod, "stop_dictation", lambda: True)
    args = _Args()
    args.stop = True
    cmd_dictation(args)
    assert "остановлена" in capsys.readouterr().out


def test_cmd_dictation_toggle_stops_when_running(monkeypatch, capsys):
    from jarvis.cli import cmd_dictation
    from jarvis.modules import dictation as dmod

    monkeypatch.setattr(dmod, "is_dictation_running", lambda: True)
    stopped = []

    def _stop():
        stopped.append(True)
        return True

    monkeypatch.setattr(dmod, "stop_dictation", _stop)
    args = _Args()
    args.toggle = True
    cmd_dictation(args)
    assert stopped
    assert "остановлена" in capsys.readouterr().out


def test_cmd_dictation_setup_shortcut(monkeypatch, capsys):
    from jarvis.cli import cmd_dictation
    from jarvis.modules import kde_shortcut as ksc

    called = {}

    def fake_install(combo):
        called["combo"] = combo
        return "/tmp/jarvis-dictation.desktop"

    monkeypatch.setattr(ksc, "install", fake_install)
    args = _Args()
    args.setup_shortcut = True
    args.shortcut = None
    cmd_dictation(args)
    out = capsys.readouterr().out
    assert called["combo"] == ksc.DEFAULT_SHORTCUT
    assert ksc.DEFAULT_SHORTCUT in out


def test_cmd_dictation_setup_shortcut_custom(monkeypatch, capsys):
    from jarvis.cli import cmd_dictation
    from jarvis.modules import kde_shortcut as ksc

    called = {}
    monkeypatch.setattr(
        ksc, "install", lambda combo: called.setdefault("combo", combo) or "/x"
    )
    args = _Args()
    args.setup_shortcut = True
    args.shortcut = "Ctrl+Alt+D"
    cmd_dictation(args)
    assert called["combo"] == "Ctrl+Alt+D"


def test_cmd_notes_add(monkeypatch, capsys):
    from jarvis.cli import cmd_notes
    from jarvis.modules import notes

    calls = []
    monkeypatch.setattr(notes, "add_note", lambda text, **k: calls.append(text) or 7)
    args = _Args()
    args.action = "add"
    args.text = "купить хлеб"
    cmd_notes(args)
    assert calls == ["купить хлеб"]
    assert "#7" in capsys.readouterr().out


def test_cmd_notes_add_requires_text(capsys):
    import pytest

    from jarvis.cli import cmd_notes

    args = _Args()
    args.action = "add"
    args.text = "  "
    with pytest.raises(SystemExit):
        cmd_notes(args)


def test_cmd_notes_list(monkeypatch, capsys):
    from jarvis.cli import cmd_notes
    from jarvis.modules import notes

    monkeypatch.setattr(notes, "list_notes", lambda **k: [{"id": 1, "body": "a"}])
    monkeypatch.setattr(notes, "format_list", lambda items: "СПИСОК")
    args = _Args()
    args.action = "list"
    args.text = ""
    cmd_notes(args)
    assert "СПИСОК" in capsys.readouterr().out


def test_cmd_notes_search(monkeypatch, capsys):
    from jarvis.cli import cmd_notes
    from jarvis.modules import notes

    seen = {}
    monkeypatch.setattr(notes, "search_notes", lambda q, **k: seen.update(q=q) or [])
    monkeypatch.setattr(notes, "format_search", lambda q, items: f"ПОИСК:{q}")
    args = _Args()
    args.action = "search"
    args.text = "хлеб"
    cmd_notes(args)
    assert seen["q"] == "хлеб"
    assert "ПОИСК:хлеб" in capsys.readouterr().out


def test_cmd_notes_search_requires_query(capsys):
    import pytest

    from jarvis.cli import cmd_notes

    args = _Args()
    args.action = "search"
    args.text = ""
    with pytest.raises(SystemExit):
        cmd_notes(args)


def test_cmd_notes_delete_ok(monkeypatch, capsys):
    from jarvis.cli import cmd_notes
    from jarvis.modules import notes

    monkeypatch.setattr(notes, "delete_note", lambda nid, **k: nid == 3)
    args = _Args()
    args.action = "delete"
    args.text = "3"
    cmd_notes(args)
    assert "удалена" in capsys.readouterr().out


def test_cmd_notes_delete_not_found(monkeypatch, capsys):
    from jarvis.cli import cmd_notes
    from jarvis.modules import notes

    monkeypatch.setattr(notes, "delete_note", lambda nid, **k: False)
    args = _Args()
    args.action = "delete"
    args.text = "9"
    cmd_notes(args)
    assert "не найдена" in capsys.readouterr().out


def test_cmd_notes_delete_bad_id(capsys):
    import pytest

    from jarvis.cli import cmd_notes

    args = _Args()
    args.action = "delete"
    args.text = "abc"
    with pytest.raises(SystemExit):
        cmd_notes(args)


def test_cmd_screen_read_ok(monkeypatch, capsys):
    from jarvis.cli import cmd_screen
    from jarvis.modules import screen_ocr

    monkeypatch.setattr(screen_ocr, "recognize_screen", lambda area=False: "Итого 42")
    args = _Args()
    args.action = "read"
    args.area = False
    cmd_screen(args)
    assert "Итого 42" in capsys.readouterr().out


def test_cmd_screen_read_empty(monkeypatch, capsys):
    from jarvis.cli import cmd_screen
    from jarvis.modules import screen_ocr

    monkeypatch.setattr(screen_ocr, "recognize_screen", lambda area=False: "")
    args = _Args()
    args.action = "read"
    args.area = False
    cmd_screen(args)
    assert "не распознан" in capsys.readouterr().out


def test_cmd_screen_read_capture_failure(monkeypatch):
    import pytest

    from jarvis.cli import cmd_screen
    from jarvis.modules import screen_ocr

    monkeypatch.setattr(screen_ocr, "recognize_screen", lambda area=False: None)
    args = _Args()
    args.action = "read"
    args.area = False
    with pytest.raises(SystemExit):
        cmd_screen(args)
