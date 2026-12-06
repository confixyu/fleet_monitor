"""What the model is built from. Every value comes from `LLM_*` settings, never from the code."""

from dataclasses import dataclass, field


class UnsupportedProvider(Exception):  # noqa: N818 - names the situation, not an error class
    """`LLM_PROVIDER` names a provider this build has no adapter for."""


@dataclass(frozen=True, slots=True)
class LlmConfig:
    provider: str
    model: str
    api_key: str = field(repr=False)
    timeout_s: float
    max_output_tokens: int
