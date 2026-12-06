"""The versioned system prompt (`prompts/system.v1.md`) with the current date injected."""

from datetime import datetime
from importlib import resources

from fleet.agent.infrastructure.agent_runtime.runtime_config import RuntimeConfig

PROMPT_RESOURCE = "system.v1.md"
TIMEZONE = "UTC"
_MINUTE_FORMAT = "%Y-%m-%d %H:%M"


def load_prompt_template() -> str:
    return (
        resources.files("fleet.agent.infrastructure.agent_runtime")
        .joinpath("prompts", PROMPT_RESOURCE)
        .read_text(encoding="utf-8")
    )


def render_system_prompt(template: str, now: datetime, config: RuntimeConfig) -> str:
    return template.format(
        now=now.strftime(_MINUTE_FORMAT),
        timezone=TIMEZONE,
        stop_alert_minutes=f"{config.stop_alert_minutes:g}",
        offline_after_minutes=f"{config.offline_after_minutes:g}",
    )
