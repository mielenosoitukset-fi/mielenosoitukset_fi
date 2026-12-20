"""One place that builds the Anthropic client from server config."""

from __future__ import annotations

from typing import Any


def build_client(setting, *, timeout: float):
    """Return an ``anthropic.Anthropic`` client.

    ``setting`` is the caller's config reader. A key that is not scoped to a
    workspace needs ``ANTHROPIC_WORKSPACE_ID``, sent as ``anthropic-workspace-id``.
    """
    import anthropic

    kwargs: dict[str, Any] = {"api_key": setting("ANTHROPIC_API_KEY", ""), "timeout": timeout, "max_retries": 2}
    workspace = str(setting("ANTHROPIC_WORKSPACE_ID", "") or "").strip()
    if workspace:
        kwargs["default_headers"] = {"anthropic-workspace-id": workspace}
    return anthropic.Anthropic(**kwargs)
