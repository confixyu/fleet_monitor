"""Errors of the agent's domain. `interfaces` and the use case translate them; nothing leaks out."""


class DataUnavailable(Exception):  # noqa: N818 - reads better as a state than as an error name
    """The fleet service cannot answer right now (down, slow, or its circuit breaker is open)."""


class AssistantUnavailable(Exception):  # noqa: N818
    """The language model cannot answer right now (not configured, down, or breaker open)."""


class LimitExceeded(Exception):  # noqa: N818
    """A question used up its steps or its total time (control A3)."""


class QuestionLimitReached(Exception):  # noqa: N818
    """The operator asked more questions in the window than allowed (control A3)."""

    def __init__(self, retry_after_s: int) -> None:
        super().__init__("question limit reached")
        self.retry_after_s = retry_after_s


class InvalidChatMessage(ValueError):
    """The message is empty or longer than allowed."""


class InvalidToolArguments(ValueError):
    """The arguments the model gave a tool are out of its contract (control A1)."""
