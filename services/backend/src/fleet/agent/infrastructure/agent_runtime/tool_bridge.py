"""Between the framework-free tools and the model: their description and their delimited result."""

import json
from typing import Any

from fleet.agent.application.tools import ToolResult, ToolSpec

OPEN_DELIMITER = "<tool_data>"
CLOSE_DELIMITER = "</tool_data>"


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


def delimit(result: ToolResult) -> str:
    """The result as JSON between the data delimiters (control A2).

    Every `<` is escaped (`\\u003c`, still valid JSON), so no text inside the data, such as a
    plate that spells the closing delimiter, can close it early.
    """
    body = json.dumps(dict(result.payload), ensure_ascii=False).replace("<", "\\u003c")
    return f"{OPEN_DELIMITER}{body}{CLOSE_DELIMITER}"
