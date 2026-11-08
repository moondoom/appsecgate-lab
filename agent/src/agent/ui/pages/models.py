"""Models page: LiteLLM models + per-chat/per-job model selection.

The list is fetched server-side from LiteLLM ``/v1/models``; the browser never
talks to LiteLLM. Selecting a model affects only new chats / manual jobs from
this session. «Set as agent default» is not implemented in the MVP: changing
``AGENT_MODEL`` requires a redeploy, not a browser action (spec §5.5).
"""

from __future__ import annotations

from nicegui import app, run, ui

from agent.config import settings
from agent.ui.components import shell
from agent.ui.pages.common import require_auth
from agent.ui.queries import list_models


@ui.page("/models")
@require_auth
async def models_page() -> None:
    shell("/models")

    ui.label(
        f"Agent default model (AGENT_MODEL): {settings.agent_model}. "
        "Changing the global default requires a redeploy and is not available "
        "from the browser."
    ).classes("text-sm text-grey px-4")

    current = app.storage.user.get("chat_model", "")

    columns = [
        {"name": "id", "label": "Model", "field": "id", "align": "left"},
        {"name": "owned_by", "label": "Provider", "field": "owned_by", "align": "left"},
        {"name": "use", "label": "", "field": "id", "align": "right"},
    ]
    table = ui.table(columns=columns, rows=[], row_key="id").classes("w-full px-4")

    async def refresh() -> None:
        try:
            models = await run.io_bound(
                list_models, settings.litellm_base_url, settings.litellm_api_key
            )
        except Exception as exc:  # noqa: BLE001
            ui.notify(f"LiteLLM /v1/models failed: {exc}", color="negative")
            table.rows = []
            return
        table.rows = models
        table.update()

    def use_model(model_id: str) -> None:
        app.storage.user["chat_model"] = model_id
        ui.notify(f"Model for new chats/jobs: {model_id}", color="positive")

    table.add_slot(
        "body-cell-use",
        """
        <q-td :props="props">
          <q-btn dense flat label="Use for chat" @click="$parent.$emit('use', props.row)" />
        </q-td>
        """,
    )
    table.on("use", lambda e: use_model(str(e.args.get("id", ""))))

    if current:
        ui.label(f"Selected for this session: {current}").classes("text-sm px-4 text-positive")
    await refresh()
