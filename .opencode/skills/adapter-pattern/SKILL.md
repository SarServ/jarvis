---
name: adapter-pattern
description: "Use when creating or editing platform adapters in jarvis/adapters/. JARVIS is KDE Plasma-only; only the KDE adapter and the BaseAdapter fallback exist."
---

# Adapter Pattern Skill

## Architecture

Platform adapters in `jarvis/adapters/` encapsulate DE/WM-specific behavior.
JARVIS supports **KDE Plasma (KWin) only**:

```
platform_adapter.get_adapter_class(de) → adapter class
    ├── kde.py    — KDE Plasma desktop (KWin, qdbus, Spectacle, ydotool)
    ├── base.py   — AdapterBase: platform-agnostic defaults + FallbackAdapter
    └── __init__.py
```

Anything that is not KDE falls back to a `BaseAdapter`-derived stub returned by
`get_adapter_class` (see `jarvis/modules/platform_adapter.py`). `detect_de()`
returns `"kde"` or `"unknown"` and nothing else.

## Conventions

- Adapters extend `AdapterBase` (`jarvis/adapters/base.py`)
- Commands are registered via `_add_platform_commands()` in
  `jarvis/modules/commands.py` at import time
- **No `shell=True`** — adapter command strings go through `shlex.split` and
  `subprocess.Popen(env=sanitized_env())`
- For time-sensitive commands (timestamps, Spectacle area selection), pass a
  **callable** as `cmd`, not the call result. `CommandExecutor._run` invokes
  callables at execute time.

## Screenshot Behavior

- `kde.py` — uses `spectacle -f/-r/-a -b -n`, which owns its own naming;
  leave it alone
- The `BaseAdapter`/`FallbackAdapter` CLI fallback in `commands.py` tries
  `spectacle`, then `scrot`, then `import`

## Input Text

`input_text` in `base.py` picks the tool by session: Wayland → `ydotool type`,
X11 → `xdotool type` (no `||` fallback chain — argv is `shlex.split`).
Live dictation goes through `jarvis/modules/dictation.py`. Adapter tests assert
`input_text` return type — watch them if touching `base.py`.

## Adding a New Adapter

JARVIS is KDE-only; do not add non-KDE adapters. If that ever changes:
1. Create `jarvis/adapters/<name>.py` extending `AdapterBase`
2. Register it in `jarvis/modules/platform_adapter.get_adapter_class`
3. Add tests in `tests/test_adapters.py`
4. All subprocess calls must use `env=sanitized_env()`
