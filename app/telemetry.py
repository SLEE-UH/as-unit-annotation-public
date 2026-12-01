"""Privacy-preserving, opt-in Logfire setup for application and eval spans."""

from __future__ import annotations

import os

import logfire

_configured = False


def cloud_tracing_enabled() -> bool:
    """Require an explicit opt-in flag and configured Logfire token."""
    return (
        os.environ.get("LOGFIRE_SEND_TO_CLOUD", "").casefold() == "true"
        and bool(os.environ.get("LOGFIRE_TOKEN", "").strip())
    )


def configure_safe_telemetry(*, send_to_cloud: bool | None = None) -> None:
    """Configure content-free app spans; model and raw HTTP bodies are not instrumented."""
    global _configured
    if _configured:
        return
    enabled = cloud_tracing_enabled() if send_to_cloud is None else send_to_cloud
    if enabled and not os.environ.get("LOGFIRE_TOKEN", "").strip():
        enabled = False
    logfire.configure(
        send_to_logfire=enabled,
        service_name="as-unit-annotation",
        inspect_arguments=False,
        console=False,
    )
    _configured = True
