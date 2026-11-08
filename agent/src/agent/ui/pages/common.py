"""Auth decorator shared by all pages."""

from __future__ import annotations

import functools
import time
from collections.abc import Callable
from typing import Any

from fastapi.responses import RedirectResponse
from nicegui import app

from agent.ui.auth import session_expired


def require_auth(page_func: Callable[..., Any]) -> Callable[..., Any]:
    """Redirect unauthenticated or expired sessions to /login; refresh idle ts."""

    @functools.wraps(page_func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        storage = app.storage.user
        if not storage.get("authenticated") or session_expired(storage):
            storage.clear()
            return RedirectResponse("/login")
        storage["touched"] = time.time()
        return page_func(*args, **kwargs)

    return wrapper
