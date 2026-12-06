"""The limits and glossary values the runtime is built with (all from `Settings`)."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RuntimeConfig:
    max_steps: int  # model calls per question (control A3)
    deadline_s: float  # the whole question
    tool_timeout_s: float  # one tool call
    stop_alert_minutes: float  # glossary of the prompt
    offline_after_minutes: float
    max_tools_per_step: int  # tool calls run per model reply; the rest are refused
