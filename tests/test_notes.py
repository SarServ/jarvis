"""Tests for jarvis/modules/notes.py — storage, search and intent matching."""

from __future__ import annotations

from jarvis.modules import notes


class TestStorage:
    def test_add_and_count(self, tmp_path):
        db = tmp_path / "notes.db"
        nid = notes.add_note("купить хлеб", db_path=db)
        assert isinstance(nid, int)
        assert notes.count_notes(db_path=db) == 1

    def test_empty_note_rejected(self, tmp_path):
        import pytest

        with pytest.raises(ValueError):
            notes.add_note("   ", db_path=tmp_path / "notes.db")

    def test_list_is_newest_first(self, tmp_path):
        db = tmp_path / "notes.db"
        notes.add_note("первая", db_path=db)
        notes.add_note("вторая", db_path=db)
        items = notes.list_notes(db_path=db)
        assert [n["body"] for n in items] == ["вторая", "первая"]

    def test_search_case_insensitive_cyrillic(self, tmp_path):
        db = tmp_path / "notes.db"
        notes.add_note("Купить Хлеб", db_path=db)
        notes.add_note("позвонить маме", db_path=db)
        found = notes.search_notes("хлеб", db_path=db)
        assert len(found) == 1
        assert found[0]["body"] == "Купить Хлеб"

    def test_search_empty_query_returns_nothing(self, tmp_path):
        db = tmp_path / "notes.db"
        notes.add_note("что-то", db_path=db)
        assert notes.search_notes("", db_path=db) == []

    def test_search_no_match(self, tmp_path):
        db = tmp_path / "notes.db"
        notes.add_note("молоко", db_path=db)
        assert notes.search_notes("хлеб", db_path=db) == []

    def test_delete(self, tmp_path):
        db = tmp_path / "notes.db"
        nid = notes.add_note("удалить меня", db_path=db)
        assert notes.delete_note(nid, db_path=db) is True
        assert notes.delete_note(nid, db_path=db) is False
        assert notes.count_notes(db_path=db) == 0


class TestFormatters:
    def test_format_list_empty(self):
        assert notes.format_list([]) == "Заметок пока нет."

    def test_format_list_numbered(self):
        res = notes.format_list([{"id": 1, "body": "a"}, {"id": 2, "body": "b"}])
        assert "1. a" in res
        assert "2. b" in res

    def test_format_search_empty(self):
        assert "ничего не найдено" in notes.format_search("x", [])

    def test_format_search_hits(self):
        res = notes.format_search("хлеб", [{"id": 1, "body": "купить хлеб"}])
        assert "купить хлеб" in res
        assert "хлеб" in res


class TestIntentMatcher:
    def test_create_variants(self):
        assert notes.match_note_intent("создай заметку купить хлеб") == (
            "create",
            "купить хлеб",
        )
        assert notes.match_note_intent("запиши заметку: позвонить маме") == (
            "create",
            "позвонить маме",
        )
        assert notes.match_note_intent("запомни купить молоко") == (
            "create",
            "купить молоко",
        )
        assert notes.match_note_intent("заметка полить цветы") == (
            "create",
            "полить цветы",
        )

    def test_create_without_body_is_none(self):
        assert notes.match_note_intent("создай заметку") is None
        assert notes.match_note_intent("запомни") is None

    def test_list(self):
        assert notes.match_note_intent("мои заметки") == ("list", "")
        assert notes.match_note_intent("покажи заметки") == ("list", "")

    def test_search(self):
        assert notes.match_note_intent("найди заметку про хлеб") == (
            "search",
            "хлеб",
        )
        assert notes.match_note_intent("что я записал про машину") == (
            "search",
            "машину",
        )
        assert notes.match_note_intent("поищи в заметках: молоко") == (
            "search",
            "молоко",
        )

    def test_search_without_query_is_none(self):
        assert notes.match_note_intent("найди заметку про") is None

    def test_unrelated_is_none(self):
        assert notes.match_note_intent("как дела") is None
        assert notes.match_note_intent("") is None
