"""NiceGUI app entrypoint: login, session policy, page registration.

Run locally against the remote lab infrastructure only:

    make ui          # binds 127.0.0.1:8080, requires UI_SESSION_SECRET in .env

Browser talks only to this backend; ClickHouse and LiteLLM stay server-side.
"""

from __future__ import annotations

import logging
import secrets
import time

from nicegui import app, context, ui

from agent.config import settings
from agent.ui.auth import LoginRateLimiter, verify_master_key

logger = logging.getLogger(__name__)

rate_limiter = LoginRateLimiter()

# Import side effect: registers all pages.
from agent.ui.pages import (  # noqa: E402, F401
    assets,
    chat_page,
    explorer,
    funnel,
    jobs_page,
    models,
    rules,
    trace,
)


@ui.page("/login")
def login_page() -> None:
    """Master-key login. The key is never logged or stored."""
    storage = app.storage.user
    if storage.get("authenticated"):
        ui.navigate.to("/")
        return

    with ui.card().classes("absolute-center w-96"):
        ui.label("AppSecGate Lab").classes("text-h5")
        ui.label("Sign in with the LiteLLM master key").classes("text-sm text-grey")
        error = ui.label("").classes("text-red text-xs")

        def submit() -> None:
            request = context.client.request
            ip = request.client.host if request and request.client else "unknown"
            if rate_limiter.locked(ip):
                error.text = "Too many attempts — temporarily locked out"
                return
            if verify_master_key(key.value or "", settings.litellm_api_key):
                rate_limiter.record_success(ip)
                now = time.time()
                storage.update({"authenticated": True, "created": now, "touched": now})
                ui.navigate.to("/")
            else:
                rate_limiter.record_failure(ip)
                error.text = "Invalid key"
                key.value = ""

        key = ui.input("Master key", password=True, on_change=submit).classes("w-full")
        ui.button("Sign in", on_click=submit, color="primary").classes("w-full")


def run_ui(host: str = "127.0.0.1", port: int = 8080, reload: bool = False) -> None:
    """Start the UI server. Local dev binds loopback only."""
    storage_secret = settings.ui_session_secret or secrets.token_hex(32)
    if not settings.ui_session_secret:
        logger.warning("UI_SESSION_SECRET is not set — sessions are invalidated on restart")
    ui.run(
        host=host,
        port=port,
        title="AppSecGate Lab",
        storage_secret=storage_secret,
        session_middleware_kwargs={"same_site": "strict", "https_only": False},
        reload=reload,
        show=False,
        dark=True,
        favicon="🛡️",
    )
