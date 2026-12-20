"""
Тесты подавления акустического эха («система говорит сама с собой»).

JARVIS в continuous-режиме слышит собственную озвучку через микрофон и
принимает её за новую команду. Здесь проверяются помощники распознавания
эха и остановка multi-turn цикла по флагу running.
"""

import time
from unittest.mock import MagicMock


def test_normalize_for_echo_strips_punctuation_and_case(jarvis_instance):
    j = jarvis_instance
    assert j._normalize_for_echo("Привет, мир!") == "привет мир"
    assert j._normalize_for_echo("  Хорошо,   Хорошо. ") == "хорошо хорошо"
    assert j._normalize_for_echo("") == ""
    assert j._normalize_for_echo("...") == ""


def test_is_echo_matches_recent_reply(jarvis_instance):
    j = jarvis_instance
    j._recent_replies.append(
        j._normalize_for_echo("Принято. Я жду ваших дальнейших указаний.")
    )
    j.last_speech_time = time.time()
    assert j._is_echo("Принято. Я жду ваших дальнейших указаний.") is True
    assert j._is_echo("Принято я жду ваших дальнейших указаний") is True


def test_is_echo_rejects_unrelated(jarvis_instance):
    j = jarvis_instance
    j._recent_replies.append(j._normalize_for_echo("Подтверждаю."))
    j.last_speech_time = time.time()
    assert j._is_echo("какая сегодня погода в москве") is False


def test_is_echo_false_without_history(jarvis_instance):
    j = jarvis_instance
    j.last_speech_time = time.time()
    assert j._is_echo("привет") is False


def test_is_echo_false_outside_window(jarvis_instance):
    j = jarvis_instance
    j._recent_replies.append("подтверждаю")
    j.last_speech_time = time.time() - (j._echo_window + 5)
    assert j._is_echo("подтверждаю") is False


def test_speak_records_reply(jarvis_instance, monkeypatch):
    j = jarvis_instance
    monkeypatch.setattr(j.response, "speak", MagicMock())
    j._speak("Готово, сэр.")
    assert list(j._recent_replies) == ["готово сэр"]
    assert j.last_speech_time > 0


def test_multi_turn_loop_exits_when_not_running(jarvis_instance):
    j = jarvis_instance
    j.running = False
    j._recognize = MagicMock(return_value="что-то")
    j.process_query = MagicMock(return_value="ответ")
    # Не должно зависнуть и не должно обрабатывать запрос.
    j._multi_turn_loop(timeout=1, phrase_limit=1)
    j.process_query.assert_not_called()


def test_settle_after_speech_no_sleep_without_history(jarvis_instance, monkeypatch):
    j = jarvis_instance
    j.last_speech_time = 0.0
    calls: list[float] = []
    monkeypatch.setattr(time, "sleep", lambda s: calls.append(s))
    j._settle_after_speech()
    assert calls == []


def test_settle_after_speech_sleeps_after_reply(jarvis_instance, monkeypatch):
    j = jarvis_instance
    j.last_speech_time = time.time()
    calls: list[float] = []
    monkeypatch.setattr(time, "sleep", lambda s: calls.append(s))
    j._settle_after_speech()
    assert calls == [j._post_speech_guard]


def test_player_commands_disable_mpv_config():
    from jarvis.modules.tts import _player_commands

    for path in ("/tmp/x.wav", "/tmp/x.mp3"):
        mpv = _player_commands(path)[0]
        assert mpv[0] == "mpv"
        assert "--no-config" in mpv
        assert "--no-video" in mpv
