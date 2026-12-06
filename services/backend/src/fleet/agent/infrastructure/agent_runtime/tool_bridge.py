"""Between the framework-free tools and the model: their description and their delimited result."""

import json
from typing import Any

from fleet.agent.application.tools import ToolResult, ToolSpec

OPEN_DELIMITER = "<tool_data>"
CLOSE_DELIMITER = "</tool_data>"
# Text that comes from outside (plate, zone name) is cut so one value cannot flood the context.
MAX_TEXT_CHARS = 80
ELLIPSIS = "…"
BOUNDED_KEYS = frozenset({"plate", "name"})


def model_tool(spec: ToolSpec) -> dict[str, Any]:
    """The tool in the function-calling format every provider adapter understands."""
    return {
        "type": "function",
        "function": {
            "name": spec.name.value,
            "description": spec.description,
            "parameters": dict(spec.parameters),
        },
    }


def _bound(value: Any, key: str = "") -> Any:
    """The payload with the externally sourced text fields cut to `MAX_TEXT_CHARS`."""
    if isinstance(value, dict):
        return {k: _bound(v, str(k)) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_bound(item, key) for item in value]
    if key in BOUNDED_KEYS and isinstance(value, str) and len(value) > MAX_TEXT_CHARS:
        return value[: MAX_TEXT_CHARS - len(ELLIPSIS)] + ELLIPSIS
    return value


def delimit(result: ToolResult) -> str:
    """The result as JSON between the data delimiters (control A2).

    Every `<` is escaped (`\\u003c`, still valid JSON), so no text inside the data, such as a
    plate that spells the closing delimiter, can close it early. `plate` and `name` are cut to
    80 characters first.
    """
    body = json.dumps(_bound(dict(result.payload)), ensure_ascii=False).replace("<", "\\u003c")
    return f"{OPEN_DELIMITER}{body}{CLOSE_DELIMITER}"
