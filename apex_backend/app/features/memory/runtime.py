"""Holds the running MemoryManager so other code does not import main.py.

``main._lifespan`` calls ``set_memory_manager`` once the manager has started
(or a disabled one, if it could not start). Chat code reads it with
``get_memory_manager``; it is ``None`` before the app starts.
"""

from __future__ import annotations

from typing import Any, Optional

_manager: Optional[Any] = None


def set_memory_manager(manager: Optional[Any]) -> None:
    global _manager
    _manager = manager


def get_memory_manager() -> Optional[Any]:
    return _manager
