"""What every tool shares: its description for the model, its result, and the error mapping."""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from fleet.agent.domain import DataUnavailable, InvalidToolArguments, OperatorSession, ToolName

# Control A1: a result never carries more than this many items (tokens and exposure).
MAX_TOOL_RESULTS = 50


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """What the model is told about a tool; `parameters` is a JSON Schema object."""

    name: ToolName
    description: str
    parameters: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class ToolResult:
    """What goes back to the model. `ok` is False for invalid arguments or unavailable data."""

    ok: bool
    payload: Mapping[str, Any]


class Tool(Protocol):
    @property
    def spec(self) -> ToolSpec: ...

    async def run(self, arguments: Mapping[str, object], session: OperatorSession) -> ToolResult:
        """Validate `arguments`, query the fleet and answer; never raises for expected failures."""
        ...


def failure(error: str, message: str) -> ToolResult:
    return ToolResult(False, {"error": error, "message": message})


async def guarded(action: Callable[[], Awaitable[ToolResult]]) -> ToolResult:
    """Turn the expected failures of a tool into a result the model can read and explain."""
    try:
        return await action()
    except InvalidToolArguments as exc:
        return failure("invalid_arguments", str(exc))
    except DataUnavailable:
        return failure(
            "data_unavailable",
            "Fleet data is not available right now (datos no disponibles). Tell the operator "
            "and do not guess.",
        )


def bounded[T](items: Sequence[T]) -> tuple[list[T], bool]:
    """The first `MAX_TOOL_RESULTS` items and whether some were left out."""
    return list(items[:MAX_TOOL_RESULTS]), len(items) > MAX_TOOL_RESULTS
