#!/usr/bin/env python3
"""
Модуль заметок: создание, список и поиск.

Хранит заметки в отдельной SQLite-базе (~/.local/share/jarvis/notes.db).
Поиск — регистронезависимая подстрока (с учётом кириллицы, поэтому
фильтрация выполняется в Python, а не через SQL LIKE).
Также содержит сопоставление голосовых интентов:
"создай заметку ...", "мои заметки", "найди заметку про ...".
"""

from __future__ import annotations

import logging
import os
import sqlite3
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

DEFAULT_DB_PATH = Path(
    os.environ.get("JARVIS_NOTES_DB")
    or os.path.expanduser("~/.local/share/jarvis/notes.db")
)

MAX_BODY = 4000


def get_db_path() -> Path:
    env_path = os.environ.get("JARVIS_NOTES_DB")
    if env_path:
        return Path(env_path)
    return DEFAULT_DB_PATH


def _connect(db_path: Optional[Path] = None) -> sqlite3.Connection:
    path = db_path or get_db_path()
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(path.parent, 0o700)
        except OSError:
            pass
    conn = sqlite3.connect(str(path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    _init_schema(conn)
    return conn


def _init_schema(conn: sqlite3.Connection) -> None:
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                body TEXT NOT NULL,
                created REAL NOT NULL,
                updated REAL NOT NULL
            )
            """
        )


def _row_to_dict(row: sqlite3.Row) -> Dict:
    return {
        "id": int(row["id"]),
        "body": row["body"],
        "created": float(row["created"]),
    }


def add_note(text: str, db_path: Optional[Path] = None) -> int:
    """Сохраняет заметку и возвращает её id."""
    body = (text or "").strip()
    if not body:
        raise ValueError("Пустая заметка")
    if len(body) > MAX_BODY:
        body = body[:MAX_BODY]
    now = time.time()
    conn = _connect(db_path)
    try:
        with conn:
            cur = conn.execute(
                "INSERT INTO notes (body, created, updated) VALUES (?, ?, ?)",
                (body, now, now),
            )
            return int(cur.lastrowid or 0)
    finally:
        conn.close()


def list_notes(limit: int = 20, db_path: Optional[Path] = None) -> List[Dict]:
    """Возвращает последние заметки (сначала новые)."""
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            "SELECT id, body, created FROM notes ORDER BY id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
        return [_row_to_dict(r) for r in rows]
    finally:
        conn.close()


def search_notes(
    query: str, limit: int = 20, db_path: Optional[Path] = None
) -> List[Dict]:
    """Регистронезависимый поиск подстроки по телу заметок (кириллица тоже)."""
    q = (query or "").strip().lower()
    if not q:
        return []
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            "SELECT id, body, created FROM notes ORDER BY id DESC"
        ).fetchall()
        matched = [r for r in rows if q in r["body"].lower()]
        return [_row_to_dict(r) for r in matched[: int(limit)]]
    finally:
        conn.close()


def delete_note(note_id: int, db_path: Optional[Path] = None) -> bool:
    conn = _connect(db_path)
    try:
        with conn:
            cur = conn.execute("DELETE FROM notes WHERE id = ?", (int(note_id),))
            return cur.rowcount > 0
    finally:
        conn.close()


def count_notes(db_path: Optional[Path] = None) -> int:
    conn = _connect(db_path)
    try:
        cur = conn.execute("SELECT COUNT(*) FROM notes")
        return int(cur.fetchone()[0])
    finally:
        conn.close()


def _short(text: str, limit: int = 200) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def format_list(notes: List[Dict]) -> str:
    """Голосовой ответ для списка заметок."""
    if not notes:
        return "Заметок пока нет."
    lines = [f"  {i + 1}. {_short(n['body'])}" for i, n in enumerate(notes)]
    return "Заметки:\n" + "\n".join(lines)


def format_search(query: str, notes: List[Dict]) -> str:
    """Голосовой ответ для результатов поиска."""
    if not notes:
        return f"По запросу «{query}» ничего не найдено."
    lines = [f"  • {_short(n['body'])}" for n in notes]
    return f"Нашёл по запросу «{query}»:\n" + "\n".join(lines)


# ── Сопоставление голосовых интентов ──────────────────────────

_CREATE_PREFIXES: Tuple[str, ...] = (
    "создай заметку",
    "создать заметку",
    "сделай заметку",
    "добавь заметку",
    "запиши заметку",
    "сохрани заметку",
    "новая заметка",
    "новую заметку",
    "запиши в заметки",
    "запиши в заметку",
    "запомни",
)

_SEARCH_PREFIXES: Tuple[str, ...] = (
    "найди заметку про",
    "найди заметки про",
    "найди заметку",
    "найди заметки",
    "поиск заметок",
    "поищи в заметках",
    "найди в заметках",
    "что я записал про",
    "что в заметках про",
)

_LIST_PHRASES: Tuple[str, ...] = (
    "список заметок",
    "мои заметки",
    "покажи заметки",
    "покажи мои заметки",
    "какие заметки",
    "все заметки",
)


def _strip(text: str) -> str:
    return text.strip().strip(" :—-.").strip()


def match_note_intent(text: str) -> Optional[Tuple[str, str]]:
    """
    Разбирает голосовую фразу в интент заметок.

    Возвращает ("create", body) | ("list", "") | ("search", query) | None.
    """
    q = (text or "").lower().strip()
    if not q:
        return None

    # Поиск — раньше создания: "найди заметку про X" содержит "заметку".
    for prefix in _SEARCH_PREFIXES:
        if q.startswith(prefix):
            query = _strip(q[len(prefix) :])
            return ("search", query) if query else None

    for prefix in _CREATE_PREFIXES:
        if q.startswith(prefix):
            body = _strip(q[len(prefix) :])
            return ("create", body) if body else None

    # Короткая форма: "заметка купить хлеб"
    if q.startswith("заметка "):
        body = _strip(q[len("заметка") :])
        return ("create", body) if body else None

    if q in _LIST_PHRASES:
        return ("list", "")

    return None
