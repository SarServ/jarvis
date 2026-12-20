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
